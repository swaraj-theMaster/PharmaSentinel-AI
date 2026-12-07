"""Stage 6 – the ONE authoritative simulation engine (backend only).

Design (docs/SIMULATION_ARCHITECTURE.md):

* One engine object per backend process (``get_engine``) and, across
  processes, a Firestore lease ``system/sim_engine`` – only the lease holder
  moves trucks, so repeated start-ups or a second backend never create a second
  simulation loop.
* A background thread calls :meth:`SimulationEngine.tick` about once per real
  second. Every journey has its own lock: a tick and a driver command for the
  same journey never run at the same time; different journeys are independent
  (an exception in one journey is logged and does not stop the others).
* Browsers never compute positions: drivers send commands, the engine computes,
  observers read.
* Live state → Realtime Database ``/journeys/{id}/live`` every tick (with an
  increasing ``sequence``). Durable milestones (route assignment, play, pause,
  resume, turns, deviation, arrival, recovery) and a checkpoint every
  ``checkpoint_s`` → Firestore. If the live write fails the step is not
  applied (the truck does not move unconfirmed) and the fault is reported.
* Restart: a journey found ``moving`` without a running engine is recovered at
  its newest saved position (highest sequence of Firestore checkpoint and RTDB
  snapshot) and put in ``paused`` with a recorded recovery event – it never
  jumps forward through downtime.
* Controller policy: a moving truck keeps moving while its driver's screen is
  connected; after ``controller_timeout_s`` without any request from the
  assigned driver it is paused automatically (recorded).
"""

from __future__ import annotations

import copy
import logging
import threading
import time
import uuid
from datetime import timedelta
from typing import Callable

from google.cloud.firestore_v1.base_query import FieldFilter

from .. import domain as D
from ..clock import Clock, SystemClock
from ..documents import raise_alert
from ..errors import ApiError
from ..operations import Actor, Ctx, _fingerprint, idempotency_doc_id, once
from ..records import to_wire
from . import motion as Mo
from . import network as N
from . import sensors as Se

log = logging.getLogger("pharmasentinel.sim")
SYSTEM_LABEL = "Simulation engine (rule-based)"
# Stage 7: a journey completed by a confirmed delivery is final. The engine never moves,
# checkpoints or re-projects it with an older state.
TERMINAL = ("completed",)
LEASE_S = 30.0
SIGNIFICANT = {"play", "pause", "resume", "turn_left", "turn_right", "go_straight", "set_time_multiplier"}
SIM_FIELDS = ("segmentFrom", "segmentTo", "segmentPosKm", "x", "y", "headingDeg", "distanceKm", "plannedDistanceKm",
              "targetSpeedKph", "simElapsedSec", "routeIndex", "pendingTurn", "travelledNodes", "deviationEpisode")


class Entry:
    def __init__(self, journey: dict, route: dict, state: dict, now_mono: float):
        self.journey_id = journey["id"]
        self.journey = journey
        self.route = route
        self.state = state
        self.lock = threading.RLock()
        self.last_tick = now_mono
        self.last_checkpoint = now_mono
        self.last_controller = now_mono
        self.fault: str | None = None


class SimulationEngine:
    def __init__(self, clock: Clock | None = None, *, monotonic: Callable[[], float] = time.monotonic,
                 tick_s: float = 1.0, checkpoint_s: float = 30.0, controller_timeout_s: float = 60.0,
                 run_db=None, client=None, rtdb_root=None):
        self.clock = clock or SystemClock()
        self.mono = monotonic
        self.tick_s = tick_s
        self.checkpoint_s = checkpoint_s
        self.controller_timeout_s = controller_timeout_s
        self.owner_id = f"engine-{uuid.uuid4().hex[:10]}"
        self.entries: dict[str, Entry] = {}
        self.devices: dict[str, dict] = {}
        self._devices_loaded = False
        self._last_sensor = -1e18
        self._global = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._client = client
        self._rtdb_root = rtdb_root
        self.ticks = 0
        self.lease_held = False
        self._last_lease_at = -1e18
        self._lease_failures = 0
        self._lease_backoff_until = -1e18

    # ------------------------------------------------------------------ infrastructure
    def db(self):
        if self._client is None:
            from ..firebase import db

            self._client = db()
        return self._client

    def rtdb(self, path: str):
        from firebase_admin import db as rtdb

        from ..firebase import admin_app

        return rtdb.reference(path, app=admin_app())

    def txn(self, fn):
        from ..firebase import settings
        from ..store import run_transaction

        return run_transaction(self.db(), lambda data: fn(Ctx(data, self.clock, None)),
                               settings().max_transaction_attempts)

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        """Idempotent: a second call does not create a second loop."""
        with self._global:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="pharmasentinel-sim", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Stops the loop and writes a final checkpoint of every loaded journey."""
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout=10)
        self._thread = None
        for e in list(self.entries.values()):
            with e.lock:
                try:
                    self._checkpoint(e)
                except Exception as exc:  # noqa: BLE001
                    log.warning("final checkpoint of %s failed: %s", e.journey_id, exc)
        self.release_lease()

    def _run(self) -> None:
        from ..quota import set_thread_priority

        set_thread_priority("normal", "sim")
        try:
            self.recover()
        except Exception:  # noqa: BLE001
            log.exception("simulation recovery failed")
        while not self._stop.wait(self.tick_s):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 – keep the loop alive
                log.exception("simulation tick failed")

    def acquire_lease(self) -> bool:
        now = self.clock.peek()

        def op(ctx: Ctx):
            cur = ctx.data.get("system", "sim_engine")
            if cur and cur.get("ownerId") != self.owner_id and cur.get("expiresAt") and cur["expiresAt"] > now:
                return False
            ctx.data.put("system", "sim_engine", {"id": "sim_engine", "ownerId": self.owner_id,
                                                   "expiresAt": now + timedelta(seconds=LEASE_S), "renewedAt": now})
            return True

        try:
            self.lease_held = bool(self.txn(op))
        except Exception as exc:  # noqa: BLE001
            log.warning("lease renewal failed: %s", exc)
            if "429" in str(exc) or "Quota" in str(exc) or "ResourceExhausted" in type(exc).__name__:
                from ..quota import quota
                quota.mark_exhausted(str(exc))
            self.lease_held = False
        return self.lease_held

    def release_lease(self) -> None:
        try:
            ref = self.db().collection("system").document("sim_engine")
            snap = ref.get()
            if snap.exists and snap.to_dict().get("ownerId") == self.owner_id:
                ref.delete()
        except Exception:  # noqa: BLE001
            pass
        self.lease_held = False

    # ------------------------------------------------------------------ loading / route assignment
    def _journey_doc(self, jid: str) -> dict | None:
        snap = self.db().collection("journeys").document(jid).get()
        return snap.to_dict() if snap.exists else None

    def entry(self, jid: str, *, recover_moving: bool = True) -> Entry | None:
        """The engine entry of a simulated journey (loads it / assigns its route). None for
        legacy Stage 1–3 static journeys."""
        jid = jid.strip().upper()
        with self._global:
            e = self.entries.get(jid)
            if e is not None:
                return e
            j = self._journey_doc(jid)
            if j is None or not j.get("simulated"):
                return None
            if not j.get("route"):
                j = self._assign_route(j)
            state = self._state_from(j)
            terminal = j.get("status") in TERMINAL
            try:
                live = None if terminal else self.rtdb(f"/journeys/{jid}/live").get()
            except Exception:  # noqa: BLE001
                live = None
            # Firestore is authoritative for a completed journey: a stale RTDB copy never reopens it.
            if isinstance(live, dict) and int(live.get("sequence") or 0) > int(state.get("sequence") or 0):
                for k in (*SIM_FIELDS, "status", "progressPct", "speedKph", "clockMultiplier", "offRoute",
                          "sequence"):
                    if k in live:
                        state[k] = live[k]
            e = Entry(j, j["route"], state, self.mono())
            self.entries[jid] = e
        if state["status"] in TERMINAL:
            return e
        if recover_moving and state["status"] == "moving":
            self._recover_entry(e)
        self._ensure_truck_device(e)
        return e

    def _state_from(self, j: dict) -> dict:
        state = Mo.initial_state(j["route"])
        state.update(copy.deepcopy(j.get("sim") or {}))
        for k in ("status", "progressPct", "speedKph", "clockMultiplier", "offRoute", "trackingActive"):
            if k in j:
                state[k] = j[k]
        state["clockMultiplier"] = int(state.get("clockMultiplier") or 1)
        state["sequence"] = int(j.get("sequence") or 0)
        return state

    def _assign_route(self, j: dict) -> dict:
        route = Mo.plan_route(j["sourceFacilityId"], j["destinationFacilityId"])
        state = Mo.initial_state(route)

        def op(ctx: Ctx):
            cur = ctx.data.get("journeys", j["id"])
            if cur.get("route"):
                return cur  # someone else assigned it first – keep theirs
            now = ctx.now()
            upd = {**cur, "routeId": f"RTE-{cur['id']}", "route": route, "simulatorVersion": Mo.SIMULATOR_VERSION,
                   "sim": {k: state[k] for k in SIM_FIELDS}, "sequence": int(cur.get("sequence") or 0) + 1,
                   "updatedAt": now}
            ctx.put("journeys", upd)
            self._event(ctx, upd, "route_assigned",
                        f"Planned fictional route {upd['routeId']}: {len(route['nodes']) - 1} roads, "
                        f"{route['totalKm']} km ({N.NETWORK_VERSION})")
            return upd

        return self.txn(op)

    # ------------------------------------------------------------------ helpers (inside transactions)
    def _event(self, ctx: Ctx, j: dict, kind: str, message: str, extra: dict | None = None) -> str:
        eid = ctx.data.next_id("JEV", 4)
        ctx.put("journey_events", {"id": eid, "journeyId": j["id"], "shipmentId": j["shipmentId"], "kind": kind,
                                   "message": message, "at": ctx.now(), "sequence": j.get("sequence"),
                                   "simElapsedSec": (j.get("sim") or {}).get("simElapsedSec"), **(extra or {})})
        return eid

    def _audit(self, ctx: Ctx, j: dict, action: str, actor_label: str = SYSTEM_LABEL, actor_uid: str = "system") -> str:
        s = ctx.shipment(j["shipmentId"]) or {}
        orgs = [ (ctx.facility(s.get("sourceFacilityId")) or {}).get("organizationId"),
                 (ctx.facility(s.get("destinationFacilityId")) or {}).get("organizationId")]
        eid = ctx.data.next_id("EVT", 2)
        ctx.put("audit_logs", {"id": eid, "actorLabel": actor_label, "actorUid": actor_uid, "action": action,
                               "entityType": "journey", "entityId": j["id"], "occurredAt": ctx.now(),
                               "organizationIds": [o for o in orgs if o], "driverIds": [j["driverId"]]})
        return eid

    def _stakeholders(self, ctx: Ctx, j: dict) -> tuple[list[str], list[str], str]:
        s = ctx.shipment(j["shipmentId"]) or {}
        src, dst = ctx.facility(s.get("sourceFacilityId")) or {}, ctx.facility(s.get("destinationFacilityId")) or {}
        mfr = sorted({(ctx.batch((ctx.package(p) or {}).get("batchId")) or {}).get("manufacturerId")
                      for p in s.get("packageIds", [])} - {None})
        orgs = [o for o in dict.fromkeys([src.get("organizationId"), dst.get("organizationId"), *mfr]) if o]
        state = (ctx.org(src.get("organizationId")) or {}).get("stateCode", "NA")
        return orgs, [j["driverId"]], state

    def _persist_doc(self, ctx: Ctx, e: Entry, extra: dict | None = None) -> dict:
        cur = ctx.data.get("journeys", e.journey_id)
        if cur.get("status") in TERMINAL:
            # Delivery was confirmed meanwhile: keep the final record, align the memory copy.
            e.state.update({"status": cur["status"], "speedKph": 0.0, "trackingActive": False,
                            "sequence": max(int(cur.get("sequence") or 0), e.state["sequence"])})
            return cur
        st = e.state
        upd = {**cur, "status": st["status"], "progressPct": st["progressPct"], "speedKph": st["speedKph"],
               "clockMultiplier": st["clockMultiplier"], "trackingActive": st.get("trackingActive", True),
               "offRoute": st["offRoute"], "sequence": max(int(cur.get("sequence") or 0), st["sequence"]),
               "sim": {k: st.get(k) for k in SIM_FIELDS}, "updatedAt": ctx.now(), "lastSimAt": ctx.now(),
               **(extra or {})}
        ctx.put("journeys", upd)
        return upd

    # ------------------------------------------------------------------ persistence
    def _write_live(self, e: Entry) -> None:
        self.rtdb(f"/journeys/{e.journey_id}/live").set(to_wire(self.live_json(e)))

    def _checkpoint(self, e: Entry) -> None:
        def op(ctx: Ctx):
            cur = ctx.data.get("journeys", e.journey_id)
            if int(cur.get("sequence") or 0) > e.state["sequence"] or cur.get("status") in TERMINAL:
                return  # never roll back a newer (or completed) state
            self._persist_doc(ctx, e)

        self.txn(op)
        e.last_checkpoint = self.mono()

    # ------------------------------------------------------------------ live view
    def live_json(self, e: Entry) -> dict:
        st, j = e.state, e.journey
        return {"journeyId": e.journey_id, "shipmentId": j["shipmentId"], "driverId": j["driverId"],
                "truckId": j["truckId"], "routeId": j.get("routeId") or f"RTE-{e.journey_id}",
                "status": st["status"], "sequence": st["sequence"], "x": st["x"], "y": st["y"],
                "headingDeg": st["headingDeg"], "segmentFrom": st["segmentFrom"], "segmentTo": st["segmentTo"],
                "segmentPosKm": st["segmentPosKm"], "distanceKm": round(st["distanceKm"], 4),
                "plannedDistanceKm": st["plannedDistanceKm"], "progressPct": st["progressPct"],
                "speedKph": st["speedKph"], "targetSpeedKph": st["targetSpeedKph"],
                "clockMultiplier": st["clockMultiplier"], "simElapsedSec": round(st["simElapsedSec"], 1),
                "offRoute": st["offRoute"], "pendingTurn": st.get("pendingTurn"),
                "junctionOptions": Mo.junction_options(st, e.route), "nextJunction": st["segmentTo"],
                "travelledNodes": list(st["travelledNodes"]), "trackingActive": st.get("trackingActive", True),
                "updatedAt": self.clock.peek(), "simulated": True, "fault": e.fault,
                "controllerConnected": (self.mono() - e.last_controller) < self.controller_timeout_s}

    # ------------------------------------------------------------------ tick
    def tick(self, now_mono: float | None = None) -> None:
        """One scheduler step: moves every MOVING journey, samples sensors. Deterministic for a
        given sequence of ``now_mono`` values (tests pass them explicitly)."""
        now = self.mono() if now_mono is None else now_mono
        has_moving = any(e.state.get("status") == "moving" for e in self.entries.values())
        if not has_moving:
            if self.lease_held:
                self.release_lease()
            try:
                self._sensor_step(now)
            except Exception:  # noqa: BLE001
                log.exception("sensor step failed")
            return
        if now < self._lease_backoff_until:
            return
        lease_interval = LEASE_S / 3.0
        elapsed = now - self._last_lease_at
        # Always re-verify before any step if lease may have expired (e.g. sleep/delay)
        if not self.lease_held or elapsed >= LEASE_S or elapsed >= lease_interval:
            if not self.acquire_lease():
                self.lease_held = False
                self._lease_failures += 1
                backoff = min(300.0, 15.0 * (2 ** min(self._lease_failures - 1, 4)))
                self._lease_backoff_until = now + backoff
                return
            self._lease_failures = 0
            self._lease_backoff_until = -1e18
            self._last_lease_at = now
        self.ticks += 1
        for e in list(self.entries.values()):
            try:
                with e.lock:
                    self._step(e, now)
            except Exception as exc:  # noqa: BLE001 – one journey never stops the others
                e.fault = f"{type(exc).__name__}: {exc}"[:200]
                log.exception("journey %s step failed", e.journey_id)
        try:
            self._sensor_step(now)
        except Exception:  # noqa: BLE001
            log.exception("sensor step failed")

    def _step(self, e: Entry, now: float) -> None:
        st = e.state
        if st["status"] != "moving":
            e.last_tick = now
            return
        if now - e.last_controller > self.controller_timeout_s:
            self._pause_with_event(e, "controller_timeout",
                                   "Paused automatically: the driver's screen has not been connected for "
                                   f"{int(self.controller_timeout_s)} s (conservative policy).")
            e.last_tick = now
            return
        dt = max(0.0, min(5.0, now - e.last_tick))  # never jump through long gaps
        new = copy.deepcopy(st)
        events = Mo.advance(new, e.route, dt * new["clockMultiplier"])
        new["sequence"] = st["sequence"] + 1
        if self._delayed(new, e):
            events.append({"type": "delayed"})
        old = e.state
        e.state = new
        try:
            self._write_live(e)  # live first: if this fails, the step is not applied
        except Exception as exc:
            e.state = old
            e.fault = f"Live state could not be saved ({type(exc).__name__}); the truck is held until it can."
            raise
        e.fault = None
        e.last_tick = now
        if events:
            self._apply_events(e, events)
        elif now - e.last_checkpoint >= self.checkpoint_s:
            self._checkpoint(e)

    def _delayed(self, st: dict, e: Entry) -> bool:
        expected = st["plannedDistanceKm"] / Mo.DEFAULT_SPEED * 3600.0 * 1.5 + 300.0
        return st["status"] == "moving" and st["simElapsedSec"] > expected and not e.journey.get("delayAlerted")

    def _pause_with_event(self, e: Entry, kind: str, message: str) -> None:
        st = e.state
        st.update({"status": "paused", "speedKph": 0.0, "sequence": st["sequence"] + 1})

        def op(ctx: Ctx):
            j = self._persist_doc(ctx, e)
            self._event(ctx, j, kind, message)
            self._audit(ctx, j, f"Journey {j['id']}: {message}")

        self.txn(op)
        self._write_live(e)
        e.last_checkpoint = self.mono()

    def _recover_entry(self, e: Entry) -> None:
        with e.lock:
            if e.state["status"] == "moving":
                self._pause_with_event(e, "recovered_after_restart",
                                       "The simulation was restarted; the truck was recovered at its last saved "
                                       "position and paused. Press Resume to continue.")

    def recover(self) -> int:
        """At start-up: every journey left 'moving' is recovered (paused, recorded)."""
        n = 0
        q = self.db().collection("journeys").where(filter=FieldFilter("status", "==", "moving"))
        for snap in q.stream():
            j = snap.to_dict()
            if j.get("simulated") and j.get("route"):
                if self.entry(j["id"]) is not None:
                    n += 1
        return n

    # ------------------------------------------------------------------ events → Firestore
    def _apply_events(self, e: Entry, events: list[dict]) -> None:
        def op(ctx: Ctx):
            j = self._persist_doc(ctx, e)
            orgs, drivers, state_code = self._stakeholders(ctx, j)
            s = ctx.shipment(j["shipmentId"]) or {}
            truck = ctx.truck(j["truckId"]) or {}
            drv = ctx.driver(j["driverId"]) or {}
            who = f"{drv.get('displayName', j['driverId'])}, truck {truck.get('registrationNo', j['truckId'])}"
            sim_min = int(e.state["simElapsedSec"] // 60)
            for ev in events:
                if ev["type"] == "deviation_started":
                    msg = (f"Route deviation (rule-based): {j['id']} / {j['shipmentId']} left the planned route at "
                           f"{ev['at']} towards {ev['to']} ({who}), simulated minute {sim_min}.")
                    self._event(ctx, j, "deviation_started", msg, {"episode": ev["episode"]})
                    self._audit(ctx, j, msg)
                    aid = raise_alert(ctx, dedupe_key=f"route_deviation:{j['id']}:{ev['episode']}",
                                      title="Route deviation (simulated, rule-based)", description=msg,
                                      severity="medium", entity_type="journey", entity_id=j["id"], org_ids=orgs,
                                      driver_ids=drivers, state_code=state_code, category="route_deviation",
                                      extra={"journeyId": j["id"], "shipmentId": j["shipmentId"],
                                             "truckId": j["truckId"], "simElapsedSec": e.state["simElapsedSec"],
                                             "ruleBased": True})
                    if aid:
                        for o in orgs:
                            ctx.notify_org(o, msg, _alerts_route(ctx, o))
                        ctx.notify_regulators(msg, "/regulator/alerts")
                        ctx.notify_driver(j["driverId"], "You left the planned route. The route is recalculated "
                                                         "to the destination.", f"/driver/journeys")
                elif ev["type"] == "deviation_ended":
                    msg = f"{j['id']} is back on the planned route at {ev['at']} (deviation episode {ev['episode']})."
                    self._event(ctx, j, "deviation_ended", msg, {"episode": ev["episode"]})
                    self._audit(ctx, j, msg)
                    self._mark_condition_ended(ctx, f"route_deviation:{j['id']}:{ev['episode']}")
                elif ev["type"] == "delayed":
                    msg = (f"{j['id']} / {j['shipmentId']} is running late: {sim_min} simulated minutes for a "
                           f"{e.state['plannedDistanceKm']} km route.")
                    raise_alert(ctx, dedupe_key=f"delay:{j['id']}", title="Delivery delay (simulated)",
                                description=msg, severity="low", entity_type="journey", entity_id=j["id"],
                                org_ids=orgs, driver_ids=drivers, state_code=state_code, category="delay",
                                extra={"journeyId": j["id"], "shipmentId": j["shipmentId"], "ruleBased": True})
                    j = {**j, "delayAlerted": True}
                    ctx.put("journeys", j)
                    e.journey["delayAlerted"] = True
                    self._event(ctx, j, "delayed", msg)
                elif ev["type"] == "arrived":
                    if ctx.data.get("unique_keys", f"arrival__{j['id']}") is not None:
                        continue
                    now = ctx.now()
                    j = {**j, "arrivedAt": now}
                    ctx.put("journeys", j)
                    ctx.put("unique_keys", {"id": f"arrival__{j['id']}", "kind": "arrival", "journeyId": j["id"],
                                            "createdAt": now}, f"arrival__{j['id']}")
                    if s and s.get("status") == "in_transit":
                        ctx.put("shipments", {**s, "status": "awaiting_receipt", "arrivedAt": now})
                    msg = (f"Truck arrived: {j['id']} / {j['shipmentId']} reached the destination ({who}). "
                           "Waiting for the receiver to scan and confirm the delivery.")
                    self._event(ctx, j, "arrived", msg)
                    self._audit(ctx, j, msg)
                    dst = ctx.facility(s.get("destinationFacilityId")) or {}
                    src = ctx.facility(s.get("sourceFacilityId")) or {}
                    if s:
                        from ..chain import events as L

                        L.record_arrival(ctx, j, s, [dst.get("organizationId"), src.get("organizationId")])
                    ctx.notify_org(dst.get("organizationId"), msg + " Open it to scan and receive the cartons.",
                                   f"/{(ctx.org(dst.get('organizationId')) or {}).get('type', 'distributor')}"
                                   f"/incoming/{s.get('id')}/receive")
                    ctx.notify_org(src.get("organizationId"), msg,
                                   f"/{(ctx.org(src.get('organizationId')) or {}).get('type', 'warehouse')}/shipments")
                    ctx.notify_driver(j["driverId"], "You arrived. The receiver will scan and confirm the "
                                                     "delivery.", "/driver/journeys")

        self.txn(op)
        e.last_checkpoint = self.mono()

    def _mark_condition_ended(self, ctx: Ctx, dedupe_key: str) -> None:
        key = ctx.data.get("unique_keys", "alert__" + dedupe_key.replace("/", "_"))
        if key:
            a = ctx.get("alerts", key["alertId"])
            if a and not a.get("conditionEndedAt"):
                # The condition ended; the review status is NOT changed (no auto-dismissal).
                ctx.put("alerts", {**a, "conditionEndedAt": ctx.now()})

    # ------------------------------------------------------------------ driver commands
    def command(self, actor: Actor, jid: str, command: str, value, client_request_id: str) -> dict:
        e = self.entry(jid)
        if e is None:
            raise ApiError("not_found", "Journey not found or not a simulated journey.")
        if actor.role != "driver" or e.journey.get("driverId") != actor.driverId:
            raise ApiError("forbidden", "Only the assigned driver can drive this truck. Others can watch it.")
        crid = str(client_request_id or "").strip()
        if not 1 <= len(crid) <= 100:
            raise ApiError("validation_failed", "The command is missing its request ID.",
                           {"clientRequestId": "Required."})
        payload = {"journeyId": e.journey_id, "command": command, "value": value, "clientRequestId": crid}
        with e.lock:
            e.last_controller = self.mono()
            hit = self.db().collection("idempotency_keys").document(
                idempotency_doc_id("sim_command", actor.uid, crid)).get()
            if hit.exists:
                h = hit.to_dict()
                if h.get("fingerprint") != _fingerprint(payload):
                    raise ApiError("idempotency_conflict", "This request ID was already used for another command.")
                return {**h["response"], "replayed": True}
            self._step(e, self.mono())  # bring the position up to date first
            new = copy.deepcopy(e.state)
            try:
                description = Mo.apply_command(new, e.route, command, value)
            except Mo.CommandError as exc:
                raise ApiError(exc.code, exc.message) from None
            new["sequence"] = e.state["sequence"] + 1
            old = e.state
            e.state = new

            def op(ctx: Ctx):
                ctx.actor = actor

                def body():
                    extra = {"lastCommandId": crid}
                    if command == "play" and not e.journey.get("startedAt"):
                        extra["startedAt"] = ctx.now()
                    j = self._persist_doc(ctx, e, extra)
                    eid = self._event(ctx, j, f"command_{command}", description,
                                      {"command": command, "value": value, "by": actor.uid})
                    if command in SIGNIFICANT:
                        label = ctx.actor_label(actor)
                        self._audit(ctx, j, f"{j['id']}: {description}", label, actor.uid)
                    return {"description": description, "eventId": eid, "sequence": new["sequence"]}

                return once(ctx, "sim_command", payload, body)

            try:
                res = self.txn(op)
            except BaseException:
                e.state = old
                raise
            if command == "play":
                e.journey["startedAt"] = e.journey.get("startedAt") or self.clock.peek()
            e.last_tick = self.mono()
            self._write_live(e)
            e.last_checkpoint = self.mono()
            return {**res, "live": self.live_json(e), "replayed": False}

    def lock_for(self, jid: str):
        """The per-journey lock (Stage 7 delivery confirmation holds it while it commits, so no
        tick or command of that journey runs in between)."""
        e = self.entry(jid)
        return e.lock if e is not None else threading.RLock()

    def complete_journey(self, jid: str, journey: dict) -> bool:
        """Called AFTER the delivery transaction committed the completed journey. Aligns the memory
        copy, archives the truck sensor and projects the final state to RTDB (sequence-aware).
        Returns False if the RTDB projection failed – repair later with ``sync_final`` (it never
        repeats the custody transfer)."""
        e = self.entries.get(jid)
        if e is not None:
            with e.lock:
                e.journey = {**e.journey, **journey}
                e.state.update({"status": journey["status"], "speedKph": 0.0, "trackingActive": False,
                                "sequence": max(int(journey.get("sequence") or 0), e.state["sequence"])})
        dev = self.devices.pop(f"DEV-{jid}", None)
        if dev is not None:
            dev["archived"] = True
        return self.sync_final(jid)

    def sync_final(self, jid: str) -> bool:
        """Writes the Firestore (authoritative) final state of a completed journey to RTDB, unless
        RTDB already has the same or a newer sequence. Safe to repeat."""
        try:
            j = self._journey_doc(jid)
            if j is None or j.get("status") not in TERMINAL:
                return False
            e = self.entries.get(jid)
            if e is None:
                e = self.entry(jid)
            ref = self.rtdb(f"/journeys/{jid}/live")
            cur = ref.get()
            if isinstance(cur, dict) and int(cur.get("sequence") or 0) >= int(j.get("sequence") or 0) \
                    and cur.get("status") in TERMINAL:
                return True
            live = self.live_json(e) if e is not None else {}
            live.update({"status": j["status"], "sequence": int(j.get("sequence") or 0), "speedKph": 0.0,
                         "trackingActive": False, "completedAt": j.get("completedAt"), "pendingTurn": None})
            ref.set(to_wire(live))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("final RTDB projection of %s failed: %s", jid, exc)
            return False

    def controller_seen(self, jid: str) -> None:
        e = self.entries.get(jid)
        if e is not None:
            e.last_controller = self.mono()

    # ------------------------------------------------------------------ sensors
    def _load_devices(self) -> None:
        profiles = {s.id: s.to_dict() for s in self.db().collection("storage_profiles").stream()}
        for snap in self.db().collection("iot_devices").stream():
            d = snap.to_dict()
            if d["deviceId"] in self.devices or d.get("archived"):
                continue  # Stage 7: archived after delivery – history kept, no new readings
            if d.get("facilityId"):
                lim = d.get("limits") or Se.limits_for([profiles[d["storageProfileId"]]])
                dev = Se.new_device(d["deviceId"], d.get("label", d["deviceId"]), lim, facility_id=d["facilityId"],
                                    profile_id=d.get("storageProfileId"), scenario=d.get("scenario", "normal"))
            elif d.get("journeyId"):
                dev = Se.new_device(d["deviceId"], d.get("label", d["deviceId"]), d["limits"],
                                    shipment_id=d.get("shipmentId"), journey_id=d["journeyId"],
                                    profile_id=d.get("storageProfileId"), scenario=d.get("scenario", "normal"))
            else:
                continue  # legacy Stage 1 truck sensor (static snapshot) – not simulated
            try:
                hist = self.rtdb(f"/telemetry/{d['deviceId']}/history").get() or []
                dev["history"] = [h for h in hist if h][-Se.HISTORY_SAMPLES:]
                if dev["history"]:
                    last = dev["history"][-1]
                    dev.update({"temperatureC": last["temperatureC"], "humidityPct": last["humidityPct"],
                                "samples": int(last["seq"])})
            except Exception:  # noqa: BLE001
                pass
            dev["lastSampleMono"] = self.mono()
            # Stage 9: compact running sensor summary (continues across restarts; older devices start empty)
            from ml import sensor_summary as SSum

            dev["sensorSummary"] = d.get("sensorSummary") or SSum.empty(dev["limits"], Se.SAMPLE_EVERY_S)
            self.devices[d["deviceId"]] = dev
        self._devices_loaded = True

    def _ensure_truck_device(self, e: Entry) -> None:
        did = f"DEV-{e.journey_id}"
        ref = self.db().collection("iot_devices").document(did)
        if ref.get().exists:
            return
        s = (self.db().collection("shipments").document(e.journey["shipmentId"]).get().to_dict()) or {}
        profiles = {x.id: x.to_dict() for x in self.db().collection("storage_profiles").stream()}
        used = []
        for pid in s.get("packageIds", []):
            p = self.db().collection("packages").document(pid).get().to_dict() or {}
            b = self.db().collection("batches").document(p.get("batchId", "-")).get().to_dict() or {}
            prod = self.db().collection("products").document(b.get("productId", "-")).get().to_dict() or {}
            spid = (b.get("productSpec") or {}).get("storageProfileId") or prod.get("storageProfileId")  # Stage 11
            if spid in profiles and spid not in used:
                used.append(spid)
        used = used or ["SP-AMB"]
        lim = Se.limits_for([profiles[u] for u in used])
        t, h = Se.targets(lim, "normal")
        ref.set({"deviceId": did, "label": f"Truck {e.journey['truckId']} cargo box (virtual)",
                 "temperatureC": round(t, 2), "humidityPct": round(h, 1), "heartbeatAt": self.clock.peek(),
                 "storageProfileId": used[0], "storageProfileIds": used, "limits": lim, "facilityId": None,
                 "shipmentId": e.journey["shipmentId"], "journeyId": e.journey_id, "scenario": "normal",
                 "simulated": True, "virtual": True})
        self._devices_loaded = False

    def _sensor_step(self, now: float) -> None:
        # Stage 13: stationary sensors raise excursion / quality-hold alerts -> CRITICAL quota priority, so quota
        # pressure that stops ordinary work never silently disables safety monitoring.
        from ..quota import priority

        with priority("critical", "sim:sensors"):
            self._sensor_step_inner(now)

    def _sensor_step_inner(self, now: float) -> None:
        if not self._devices_loaded:
            self._load_devices()
        if now - self._last_sensor < Se.SAMPLE_EVERY_S:
            return
        self._last_sensor = now
        for dev in list(self.devices.values()):
            jid = dev.get("journeyId")
            if dev.get("archived") or (jid and jid in self.entries and self.entries[jid].state["status"] in TERMINAL):
                continue
            try:
                self._sample(dev, now)
            except Exception:  # noqa: BLE001
                log.exception("sensor %s failed", dev["deviceId"])

    def _sample(self, dev: dict, now: float) -> None:
        reading = Se.next_sample(dev)
        events = []
        from ml import sensor_summary as SSum

        summ = dev.setdefault("sensorSummary", SSum.empty(dev["limits"], Se.SAMPLE_EVERY_S))
        if reading is None:
            if not dev["stale"] and now - dev.get("lastSampleMono", now) > Se.STALE_AFTER_S:
                dev["stale"] = True
                dev["staleEpisode"] += 1
                events.append({"type": "device_offline", "episode": dev["staleEpisode"]})
        else:
            ts = self.clock.peek()
            entry = {**reading, "at": to_wire(ts), "scenario": dev["scenario"]}
            dev["history"] = (dev["history"] + [entry])[-Se.HISTORY_SAMPLES:]
            previous_sample = dev.get("lastSampleMono", now)
            dev["lastSampleMono"] = now
            dev["lastSampleAt"] = ts
            SSum.add_reading(summ, reading["temperatureC"], reading["humidityPct"], to_wire(ts), Se.EXCURSION_SAMPLES)
            if dev["stale"]:
                dev["stale"] = False
                events.append({"type": "device_online", "episode": dev["staleEpisode"]})
                # offline duration in server seconds (the sensor clock is not multiplied by the sim speed)
                SSum.add_offline(summ, max(0.0, now - previous_sample - Se.SAMPLE_EVERY_S))
            events += Se.evaluate(dev)
            self.rtdb(f"/telemetry/{dev['deviceId']}").update(
                {"latest": {**entry, "deviceId": dev["deviceId"], "simulated": True}, "history": dev["history"]})
            # Firestore summary: throttled (quota), but never delayed when something happened
            if events or now - dev.get("lastFirestoreMono", -1e18) >= Se.FIRESTORE_EVERY_S:
                dev["lastFirestoreMono"] = now
                self.db().collection("iot_devices").document(dev["deviceId"]).set(
                    {"temperatureC": reading["temperatureC"], "humidityPct": reading["humidityPct"], "heartbeatAt": ts,
                     "scenario": dev["scenario"], "simulated": True, "sensorSummary": summ}, merge=True)
        if events:
            self._sensor_events(dev, events)

    def _sensor_events(self, dev: dict, events: list[dict]) -> None:
        def op(ctx: Ctx):
            if dev.get("facilityId"):
                f = ctx.facility(dev["facilityId"]) or {}
                orgs, drivers = [f.get("organizationId")], []
                state = (ctx.org(f.get("organizationId")) or {}).get("stateCode", "NA")
                where = f.get("name", dev["facilityId"])
            else:
                j = ctx.get("journeys", dev["journeyId"]) or {"id": dev["journeyId"], "shipmentId": dev["shipmentId"],
                                                              "driverId": None}
                orgs, drivers, state = self._stakeholders(ctx, j)
                where = f"truck on {dev['shipmentId']}"
            lim = dev["limits"]
            for ev in events:
                sid = ctx.data.next_id("SEV", 4)
                rec = {"id": sid, "deviceId": dev["deviceId"], "kind": ev["type"], "at": ctx.now(),
                       "facilityId": dev.get("facilityId"), "shipmentId": dev.get("shipmentId"),
                       "journeyId": dev.get("journeyId"), "scenario": dev["scenario"], "simulated": True, **ev}
                ctx.put("sensor_events", {**rec, "type": ev["type"]})
                if ev["type"] == "excursion_started":
                    unit = "°C" if ev["kind"] == "temperature" else "% RH"
                    msg = (f"{'Temperature' if ev['kind'] == 'temperature' else 'Humidity'} excursion (simulated "
                           f"sensor {dev['deviceId']}, {where}): {ev['value']}{unit} outside "
                           f"{ev['min']}–{ev['max']}{unit} for {Se.EXCURSION_SAMPLES} readings.")
                    aid = raise_alert(ctx, dedupe_key=f"sensor:{dev['deviceId']}:{ev['kind']}:{ev['episode']}",
                                      title=f"{ev['kind'].capitalize()} excursion (simulated sensor)",
                                      description=msg, severity="high", entity_type="device",
                                      entity_id=dev["deviceId"], org_ids=[o for o in orgs if o], driver_ids=drivers,
                                      state_code=state, category="storage",
                                      extra={"journeyId": dev.get("journeyId"), "shipmentId": dev.get("shipmentId"),
                                             "ruleBased": True, "limits": lim})
                    if aid:
                        for o in orgs:
                            ctx.notify_org(o, msg, _alerts_route(ctx, o))
                        ctx.notify_regulators(msg, "/regulator/alerts")
                        for d in drivers:
                            ctx.notify_driver(d, msg, "/driver/journeys")
                elif ev["type"] == "excursion_ended":
                    self._mark_condition_ended(ctx, f"sensor:{dev['deviceId']}:{ev['kind']}:{ev['episode']}")
                elif ev["type"] == "device_offline":
                    msg = f"Simulated sensor {dev['deviceId']} ({where}) stopped reporting for {int(Se.STALE_AFTER_S)} s."
                    raise_alert(ctx, dedupe_key=f"device:{dev['deviceId']}:offline:{ev['episode']}",
                                title="Sensor not reporting (simulated)", description=msg, severity="medium",
                                entity_type="device", entity_id=dev["deviceId"], org_ids=[o for o in orgs if o],
                                driver_ids=drivers, state_code=state, category="device")
                    ctx.notify_regulators(msg, "/regulator/sensors")
                elif ev["type"] == "device_online":
                    self._mark_condition_ended(ctx, f"device:{dev['deviceId']}:offline:{ev['episode']}")

        self.txn(op)

    def set_scenario(self, device_id: str, scenario: str) -> dict:
        if not self._devices_loaded:
            self._load_devices()
        dev = self.devices.get(device_id)
        if dev is None:
            raise ApiError("not_found", "Simulated device not found.")
        dev["scenario"] = scenario
        self.db().collection("iot_devices").document(device_id).set({"scenario": scenario}, merge=True)
        return dev

    def device_json(self, dev: dict, history: bool = True) -> dict:
        lim = dev["limits"]
        last_at = dev.get("lastSampleAt")
        age = None if dev.get("lastSampleMono") is None else round(self.mono() - dev["lastSampleMono"], 1)
        outside = not (lim["minTempC"] <= dev["temperatureC"] <= lim["maxTempC"]
                       and lim["minHumidityPct"] <= dev["humidityPct"] <= lim["maxHumidityPct"])
        health = "stale" if dev["stale"] or (age is not None and age > Se.STALE_AFTER_S) else \
            ("excursion" if outside else "normal")
        out = {"deviceId": dev["deviceId"], "label": dev["label"], "facilityId": dev.get("facilityId"),
               "shipmentId": dev.get("shipmentId"), "journeyId": dev.get("journeyId"),
               "storageProfileId": dev.get("storageProfileId"), "limits": lim, "scenario": dev["scenario"],
               "temperatureC": dev["temperatureC"] if dev["samples"] else None,
               "humidityPct": dev["humidityPct"] if dev["samples"] else None, "readingAt": last_at,
               "sequence": dev["samples"], "ageSeconds": age, "health": health, "simulated": True}
        if history:
            out["history"] = list(dev["history"])
        return out


def _alerts_route(ctx: Ctx, org_id: str | None) -> str:
    org = ctx.org(org_id) or {}
    return f"/{org.get('type', 'regulator')}/alerts"


_engine: SimulationEngine | None = None
_engine_lock = threading.Lock()


def get_engine(clock: Clock | None = None) -> SimulationEngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = SimulationEngine(clock)
        return _engine
