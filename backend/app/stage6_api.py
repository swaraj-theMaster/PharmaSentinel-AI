"""Stage 6 routes: live truck simulation, observers, virtual sensors, synthetic scenarios.

Live data is delivered by short-interval POLLING of scoped endpoints (about once
per second on tracking screens): the simplest reliable option for the existing
Dio + FastAPI stack. Firebase rules stay deny-all; browsers never read the
Realtime Database directly and no token is ever put in a URL.

Who may do what:
* control a truck (commands, issue report): only the ACTIVE driver assigned to
  the journey;
* watch a journey: the driver, the source and destination organisations, the
  manufacturers of the cartons and the regulator (same rule as Stage 5);
* sensors: facility devices → that facility's organisation + regulator; truck
  devices → whoever may watch the journey;
* synthetic sensor scenarios (test controls): the regulator for any device, an
  organisation for its own facility devices, a driver for its own truck device.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from . import pickup as P
from .auth import active_actor
from .errors import ApiError
from .operations import Actor, Ctx, once
from .records import project
from .schemas import ClientRequestId, Rec, Req
from .sim import motion as Mo
from .sim import network as N
from .sim import sensors as Se

ACTIVE = ("ready", "moving", "paused", "arrived")
ISSUE_KINDS = {"breakdown": ("Vehicle breakdown", "delay"), "traffic": ("Traffic / road closed", "delay"),
               "weather": ("Bad weather", "delay"), "cargo": ("Cargo problem", "storage"),
               "other": ("Other problem", "delay")}


class CommandRequest(Req):
    command: Literal["play", "pause", "resume", "turn_left", "turn_right", "go_straight", "speed_up", "slow_down",
                     "set_speed", "set_time_multiplier"]
    value: Optional[int] = None
    clientRequestId: str = ClientRequestId


class IssueRequest(Req):
    kind: Literal["breakdown", "traffic", "weather", "cargo", "other"]
    note: str = Field(max_length=500)
    clientRequestId: str = ClientRequestId


class ScenarioRequest(Req):
    scenario: Literal["normal", "temperature_excursion", "humidity_excursion", "disconnect"]
    clientRequestId: str = ClientRequestId


class LiveOut(Rec):
    journeyId: str
    shipmentId: str
    driverId: str
    truckId: str
    routeId: str
    status: str
    sequence: int
    x: float
    y: float
    headingDeg: float
    segmentFrom: str
    segmentTo: str
    segmentPosKm: float
    distanceKm: float
    plannedDistanceKm: float
    progressPct: float
    speedKph: float
    targetSpeedKph: float
    clockMultiplier: int
    simElapsedSec: float
    offRoute: bool
    pendingTurn: Optional[dict] = None
    junctionOptions: dict = {}
    nextJunction: str
    travelledNodes: list[str]
    trackingActive: bool
    updatedAt: str | object
    simulated: bool = True
    fault: Optional[str] = None
    controllerConnected: bool


def build_router(service, get_engine) -> APIRouter:
    r = APIRouter()
    A = Depends(active_actor)

    def read(actor, fn, *args):
        return service.read(actor, fn, *args)

    def journey_access(actor: Actor, jid: str) -> tuple[dict, dict]:
        def lookup(ctx: Ctx):
            j = ctx.get("journeys", jid.strip().upper())
            if j is None:
                return None
            s = ctx.shipment(j["shipmentId"])
            if s is None or not P.can_view(ctx, s):
                return None
            return j, s

        found = read(actor, lookup)
        if found is None:
            raise ApiError("not_found", "Journey not found.")
        return found

    def summary(ctx: Ctx, j: dict, e) -> dict:
        s = ctx.shipment(j["shipmentId"]) or {}
        return {"journey": project("journeys", j), "shipment": project("shipments", s),
                "source": project("facilities", ctx.facility(s.get("sourceFacilityId"))),
                "destination": project("facilities", ctx.facility(s.get("destinationFacilityId"))),
                "driver": project("drivers", ctx.driver(j.get("driverId"))),
                "truck": project("trucks", ctx.truck(j.get("truckId"))),
                "cartonCount": len(s.get("packageIds", [])),
                "legacy": e is None,
                "live": get_engine().live_json(e) if e is not None else None}

    # ------------------------------------------------------------------ network / journeys
    @r.get("/simulation/network", tags=["M. simulation"])
    def network():
        """The fictional road network (synthetic coordinates in km – not real geography)."""
        return N.public_network()

    @r.get("/simulation/journeys", tags=["M. simulation"])
    def journeys(include_finished: bool = Query(False, alias="includeFinished"), actor: Actor = A):
        """Journeys the user may watch (role-scoped), each with its current live state."""
        eng = get_engine()

        def op(ctx: Ctx):
            out = []
            for j in sorted(ctx.data.all("journeys"), key=lambda x: x["id"]):
                if j.get("status") not in ACTIVE and not include_finished:
                    continue
                s = ctx.shipment(j["shipmentId"])
                if s is None or not P.can_view(ctx, s):
                    continue
                e = eng.entry(j["id"]) if j.get("simulated") else None
                out.append(summary(ctx, j, e))
            return out

        return read(actor, op)

    @r.get("/simulation/journeys/{journey_id}", tags=["M. simulation"])
    def journey(journey_id: str, actor: Actor = A):
        """Journey detail: record, planned route, live state, devices, last events, can-control flag."""
        j, s = journey_access(actor, journey_id)
        eng = get_engine()
        e = eng.entry(j["id"]) if j.get("simulated") else None

        def op(ctx: Ctx):
            out = summary(ctx, ctx.get("journeys", j["id"]), e)
            route = (e.route if e else None)
            out["route"] = route
            out["canControl"] = (e is not None and actor.role == "driver" and actor.driverId == j.get("driverId")
                                 and e.state.get("status") not in ("completed",))  # Stage 7: delivered = final
            evs = sorted(ctx.data.where("journey_events", "journeyId", "==", j["id"]), key=lambda x: x["id"])
            out["events"] = [{k: x.get(k) for k in ("id", "kind", "message", "at", "simElapsedSec")} for x in evs[-25:]]
            out["note"] = ("Simulated journey on a fictional road network. No real GPS, no real roads."
                           if e else "Illustrative Stage 1 snapshot – this older journey is not simulated live.")
            out["limits"] = {"speedMinKph": Mo.SPEED_MIN, "speedMaxKph": Mo.SPEED_MAX, "speedStepKph": Mo.SPEED_STEP,
                             "timeMultipliers": list(Mo.MULTIPLIERS)}
            return out

        detail = read(actor, op)
        devs = [d for d in eng.devices.values() if d.get("journeyId") == j["id"]]
        # same permission rule as /simulation/sensors: the assigned driver (own truck) and the
        # regulator may run the synthetic test scenarios from the journey screen
        can = read(actor, lambda ctx: {d["deviceId"]: may_set_scenario(ctx, actor, d) for d in devs})
        detail["devices"] = [{**eng.device_json(d, history=True), "canSetScenario": can.get(d["deviceId"], False)}
                             for d in devs]
        return detail

    @r.get("/simulation/journeys/{journey_id}/live", response_model=LiveOut, tags=["M. simulation"])
    def live(journey_id: str, actor: Actor = A):
        """Current authoritative state (poll about once per second). The ``sequence`` only grows:
        clients must ignore an answer with a lower sequence than one they already showed."""
        j, _ = journey_access(actor, journey_id)
        eng = get_engine()
        e = eng.entry(j["id"]) if j.get("simulated") else None
        if e is None:
            raise ApiError("not_simulated", "This older journey is an illustrative snapshot, not a live simulation.")
        if actor.role == "driver" and actor.driverId == j.get("driverId"):
            eng.controller_seen(j["id"])  # the driver's open screen is the controller heartbeat
        return eng.live_json(e)

    @r.post("/simulation/journeys/{journey_id}/commands", tags=["M. simulation"])
    def command(journey_id: str, body: CommandRequest, actor: Actor = A):
        """Driver controls. Validated against the current state; idempotent per clientRequestId."""
        journey_access(actor, journey_id)
        return get_engine().command(actor, journey_id, body.command, body.value, body.clientRequestId)

    @r.post("/simulation/journeys/{journey_id}/issues", status_code=201, tags=["M. simulation"])
    def issue(journey_id: str, body: IssueRequest, actor: Actor = A):
        """Assigned driver reports a (simulated) journey problem → alert + notifications."""
        j, s = journey_access(actor, journey_id)
        if actor.role != "driver" or actor.driverId != j.get("driverId"):
            raise ApiError("forbidden", "Only the assigned driver can report a journey problem.")
        note = " ".join(body.note.split())
        if len(note) < 5:
            raise ApiError("validation_failed", "Describe the problem (at least 5 characters).", {"note": "Required."})
        label, category = ISSUE_KINDS[body.kind]
        eng = get_engine()

        def op(ctx: Ctx):
            from .documents import raise_alert

            def body_fn():
                orgs, drivers, state = eng._stakeholders(ctx, j)
                n = len(ctx.data.where("journey_events", "journeyId", "==", j["id"])) + 1
                msg = f"Driver reported: {label} on {j['id']} / {j['shipmentId']} – {note}"
                aid = raise_alert(ctx, dedupe_key=f"journey_issue:{j['id']}:{body.clientRequestId}",
                                  title=f"Journey problem: {label}", description=msg, severity="medium",
                                  entity_type="journey", entity_id=j["id"], org_ids=orgs, driver_ids=drivers,
                                  state_code=state, category=category)
                eid = eng._event(ctx, j, "issue_reported", msg, {"issueKind": body.kind, "number": n})
                eng._audit(ctx, j, msg, ctx.actor_label(actor), actor.uid)
                for o in orgs:
                    ctx.notify_org(o, msg, f"/{(ctx.org(o) or {}).get('type', 'regulator')}/alerts")
                ctx.notify_regulators(msg, "/regulator/alerts")
                return {"alertId": aid, "eventId": eid}

            return once(ctx, "journey_issue", {**body.model_dump(), "journeyId": j["id"]}, body_fn)

        return service.write(actor, op)

    # ------------------------------------------------------------------ sensors
    def device_visible(ctx: Ctx, actor: Actor, dev: dict) -> bool:
        if actor.is_regulator:
            return True
        if dev.get("facilityId"):
            return dev["facilityId"] in {f["id"] for f in ctx.facilities_of(actor.organizationId)}
        s = ctx.shipment(dev.get("shipmentId"))
        return s is not None and P.can_view(ctx, s)

    def may_set_scenario(ctx: Ctx, actor: Actor, dev: dict) -> bool:
        if actor.is_regulator:
            return True
        if dev.get("facilityId"):
            return dev["facilityId"] in {f["id"] for f in ctx.facilities_of(actor.organizationId)}
        j = ctx.get("journeys", dev.get("journeyId"))
        return bool(j) and actor.role == "driver" and actor.driverId == j.get("driverId")

    @r.get("/simulation/sensors", tags=["M. simulation"])
    def sensors(history: bool = False, actor: Actor = A):
        """Virtual sensors the user may see: latest reading, limits, health and (optionally) the
        bounded history window (last 120 samples ≈ 10 minutes)."""
        eng = get_engine()
        if not eng._devices_loaded:
            eng._load_devices()
        devs = list(eng.devices.values())

        def op(ctx: Ctx):
            return [d["deviceId"] for d in devs if device_visible(ctx, actor, d)]

        ok = set(read(actor, op))

        def allowed(ctx: Ctx):
            return {d["deviceId"]: may_set_scenario(ctx, actor, d) for d in devs if d["deviceId"] in ok}

        can = read(actor, allowed)
        return [{**eng.device_json(d, history=history), "canSetScenario": can.get(d["deviceId"], False)}
                for d in sorted(devs, key=lambda x: x["deviceId"]) if d["deviceId"] in ok]

    @r.post("/simulation/sensors/{device_id}/scenario", tags=["M. simulation"])
    def scenario(device_id: str, body: ScenarioRequest, actor: Actor = A):
        """SYNTHETIC TEST CONTROL: steer a virtual sensor (normal / excursion / disconnect).
        Readings then drift towards the scenario; alerts follow the documented rules."""
        eng = get_engine()
        if not eng._devices_loaded:
            eng._load_devices()
        dev = eng.devices.get(device_id.strip().upper())
        if dev is None:
            raise ApiError("not_found", "Simulated device not found.")
        if not read(actor, lambda ctx: may_set_scenario(ctx, actor, dev)):
            raise ApiError("forbidden", "You may not change this simulated sensor.")

        def op(ctx: Ctx):
            def body_fn():
                sid = ctx.data.next_id("SEV", 4)
                ctx.put("sensor_events", {"id": sid, "deviceId": dev["deviceId"], "kind": "scenario_set",
                                          "type": "scenario_set", "scenario": body.scenario, "at": ctx.now(),
                                          "by": actor.uid, "synthetic": True, "simulated": True,
                                          "facilityId": dev.get("facilityId"), "shipmentId": dev.get("shipmentId"),
                                          "journeyId": dev.get("journeyId")})
                ctx.event(actor, f"Synthetic test control: sensor {dev['deviceId']} set to '{body.scenario}'",
                          "device", dev["deviceId"], org_ids=[], driver_ids=[])
                return {"deviceId": dev["deviceId"], "scenario": body.scenario, "eventId": sid}

            return once(ctx, "sensor_scenario", {**body.model_dump(), "deviceId": dev["deviceId"]}, body_fn)

        res = service.write(actor, op)
        eng.set_scenario(dev["deviceId"], body.scenario)
        return {**res, "note": "Synthetic test scenario – not a real measurement. Readings change gradually; an "
                               f"alert needs {Se.EXCURSION_SAMPLES} consecutive readings outside the limits."}

    return r
