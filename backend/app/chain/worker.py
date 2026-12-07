"""Ledger outbox worker (Stage 8): anchors committed ``ledger_events`` on the blockchain.

One cycle:

1. **Lease** – only one worker (process / thread) at a time may submit: a Firestore
   lease ``system/ledger_worker`` (renewed every cycle, expires after 45 s).
2. **Health + identity** – the node must answer and report the expected chain ID and
   contract code; otherwise nothing is submitted and events simply stay *pending*.
3. **Recovery** – if a transaction was signed and stored (``system/ledger_inflight``)
   before a crash, its receipt is looked up and the original transaction is confirmed
   (or the raw transaction re-broadcast). Evidence is never submitted twice: before
   any submission the contract is asked whether the event already exists.
4. **Submit** – the oldest anchorable events (bounded query, ``createdAt`` order,
   at most ``batch_size``) get consecutive sequence numbers and are signed into ONE
   ``anchorEvents`` transaction. Its hash + raw bytes are written to Firestore
   *before* broadcasting.
5. **Confirm** – the receipt must exist, have status 1, and contain one
   ``LifecycleEventAnchored`` log per event whose event ID, sequence and payload hash
   equal the stored values. Only then is the event ``confirmed`` with the real
   transaction hash, block number / hash, log index, gas used and fee.

Ordering: events that share a carton / batch / shipment with an earlier event that is
not confirmed yet wait (``blockedBy``); unrelated events continue. Wake-ups come from
committed business transactions (``events.notify_new_events``); otherwise the worker
idles with a growing interval (5 s → 60 s) so an idle system makes few Firestore reads.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from google.cloud.firestore_v1.base_query import FieldFilter

from . import events as E
from .config import LedgerConfigError, LedgerSettings, load_ledger_settings
from .ledger import BlockchainLedger, LedgerIdentityError, LedgerUnavailable, to_unix

log = logging.getLogger("pharmasentinel.ledger")

LEASE_DOC = ("system", "ledger_worker")
INFLIGHT_DOC = ("system", "ledger_inflight")
STATUS_DOC = ("system", "ledger_status")
LEASE_S = 45
MAX_ATTEMPTS_BEFORE_FAILED = 6


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LedgerWorker:
    def __init__(self, client, settings: LedgerSettings | None = None, ledger: BlockchainLedger | None = None,
                 worker_id: str | None = None, clock=utcnow, use_lease: bool = True) -> None:
        self.client = client
        self.settings = settings or load_ledger_settings()
        # Stage 11: one worker for BOTH contracts on the same chain – the deployed PharmaSentinelLedger ("ledger")
        # and the companion PharmaSentinelReconciliation ("reconciliation"). Only one transaction is ever in
        # flight, so the shared writer key never races for a nonce. Each step selects its target contract.
        self._ledgers: dict[str, BlockchainLedger] = {"ledger": ledger} if ledger is not None else {}
        self._target = "ledger"
        self.worker_id = worker_id or f"worker-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.clock = clock
        self.use_lease = use_lease
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._draining = threading.Event()
        self._thread: threading.Thread | None = None
        self._busy = threading.Lock()
        self.cycles = 0
        self.last_error: str | None = None
        self.unavailable_since: float | None = None
        self.metrics: list[dict] = []   # per-transaction timings (also returned by the API)
        self._normal_batch = self.settings.batch_size

    # ------------------------------------------------------------------ plumbing
    @property
    def ledger(self) -> BlockchainLedger:
        led = self._ledgers.get(self._target)
        if led is None:
            led = BlockchainLedger(self.settings, contract=self._target)
            self._ledgers[self._target] = led
        return led

    def use(self, contract: str | None) -> BlockchainLedger:
        """Selects the contract for the following calls (missing = the original ledger)."""
        self._target = contract or E.LEDGER
        return self.ledger

    def doc(self, path: tuple[str, str]):
        return self.client.collection(path[0]).document(path[1])

    def wake(self) -> None:
        self._wake.set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        from ..firebase import settings as app_settings
        from .exclusive_writer import authorize_operational_writer

        # Stage 13: fail-closed authority + ONE canonical process lock (also enforced again when signing).
        authorize_operational_writer(app_settings(), self.settings)
        self._stop.clear()
        self._draining.clear()
        E.on_new_events(self.wake)
        self._thread = threading.Thread(target=self._run, name=f"ledger-{self.worker_id}", daemon=True)
        self._thread.start()

    def stop(self, drain_s: float = 10.0) -> dict:
        """Stops taking new work, finishes (or safely leaves) the transaction in flight, releases the lease.
        Pending events stay pending in Firestore – nothing is lost."""
        self._draining.set()
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=drain_s + 35)
        with self._busy:
            self._release_lease()
        return {"stopped": True, "inflight": self._inflight() is not None}

    def _run(self) -> None:
        from ..quota import set_thread_priority

        set_thread_priority("normal", "ledger")   # pending events stay in the outbox if refused (never lost)
        idle = 5.0
        while not self._stop.is_set():
            try:
                worked = self.run_cycle()
                idle = 1.0 if worked else min(300.0, max(5.0, idle * 1.6))
            except Exception as exc:  # noqa: BLE001 – the loop must survive anything
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("ledger worker cycle failed: %s", self.last_error)
                idle = min(300.0, max(5.0, idle * 1.6))
            self._wake.wait(timeout=idle)
            self._wake.clear()

    # ------------------------------------------------------------------ lease
    def _acquire_lease(self) -> bool:
        if not self.use_lease:
            return True
        from google.cloud import firestore

        ref = self.doc(LEASE_DOC)
        now = self.clock()

        @firestore.transactional
        def txn(t):
            snap = ref.get(transaction=t)
            cur = snap.to_dict() if snap.exists else None
            if cur and cur.get("owner") != self.worker_id and cur.get("expiresAt") and cur["expiresAt"] > now:
                return False
            t.set(ref, {"owner": self.worker_id, "acquiredAt": (cur or {}).get("acquiredAt") if cur and
                        cur.get("owner") == self.worker_id else now, "renewedAt": now,
                        "expiresAt": now + timedelta(seconds=LEASE_S)})
            return True

        try:
            return bool(txn(self.client.transaction()))
        except Exception:  # noqa: BLE001 – contention: another worker won
            return False

    def _release_lease(self) -> None:
        if not self.use_lease:
            return
        try:
            snap = self.doc(LEASE_DOC).get()
            if snap.exists and snap.to_dict().get("owner") == self.worker_id:
                self.doc(LEASE_DOC).delete()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ status bookkeeping (writes only on change)
    def _set_status(self, state: str, detail: str | None = None) -> None:
        try:
            ref = self.doc(STATUS_DOC)
            snap = ref.get()
            cur = snap.to_dict() if snap.exists else {}
            if cur.get("state") == state and cur.get("detail") == detail:
                return
            ref.set({"state": state, "detail": detail, "since": self.clock(), "network": self.settings.network,
                     "workerId": self.worker_id})
        except Exception:  # noqa: BLE001
            pass

    def _outage_alert(self, reason: str) -> None:
        """Prolonged blockchain unavailability = an infrastructure alert (never a fraud alert)."""
        from ..store import run_transaction
        from ..operations import Ctx
        from ..clock import SystemClock

        def op(data):
            ctx = Ctx(data, SystemClock())
            from ..documents import raise_alert

            day = self.clock().strftime("%Y-%m-%d")
            raise_alert(ctx, dedupe_key=f"ledger_unavailable:{self.settings.network}:{day}",
                        title="Blockchain network unavailable (infrastructure)",
                        description=(f"The local {self.settings.consensus} network has not answered for more than "
                                     f"{int(self.settings.unavailable_alert_after_s // 60)} minutes ({reason}). Business "
                                     "operations continue; their blockchain evidence stays pending and is anchored "
                                     "automatically when the network is back. This is not a sign of tampering."),
                        severity="medium", entity_type="system", entity_id="blockchain", org_ids=[], driver_ids=[],
                        state_code="NA", category="blockchain_infrastructure", extra={"network": self.settings.network})
            ctx.notify_regulators("Blockchain network unavailable – evidence is pending (infrastructure issue).",
                                  "/regulator/ledger")

        try:
            run_transaction(self.client, op)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ the cycle
    def run_cycle(self) -> bool:
        """One bounded unit of work. Returns True when something was anchored / changed."""
        from ..quota import quota

        if quota.is_exhausted():
            return False
        with self._busy:
            self.cycles += 1
            if self._inflight() is None and not self._open_events(1):
                return False
            if not self._acquire_lease():
                return False
            self._target = E.LEDGER
            try:
                self.ledger.check_identity()
            except LedgerUnavailable as exc:
                self._unavailable(str(exc))
                return False
            except LedgerIdentityError as exc:
                self.last_error = str(exc)
                self._set_status("identity_mismatch", str(exc))
                return False
            if self.unavailable_since is not None:
                self.unavailable_since = None
            self._set_status("ok")
            try:
                worked = self._recover_inflight()
                if self._draining.is_set():
                    return worked
                return self._submit_next() or worked
            except LedgerUnavailable as exc:
                self._unavailable(str(exc))
                return False

    def _unavailable(self, reason: str) -> None:
        self.last_error = reason
        now = time.monotonic()
        if self.unavailable_since is None:
            self.unavailable_since = now
        self._set_status("unavailable", reason)
        if now - self.unavailable_since >= self.settings.unavailable_alert_after_s:
            self._outage_alert(reason)

    # ------------------------------------------------------------------ queue reads (bounded)
    def _open_events(self, limit: int) -> list[dict]:
        q = (self.client.collection(E.COLLECTION)
             .where(filter=FieldFilter("status", "in", [E.PENDING, E.RETRY]))
             .order_by("createdAt").limit(limit))
        out = [s.to_dict() for s in q.stream()]
        # Same timestamp -> lifecycle order (the type codes follow the lifecycle).
        out.sort(key=lambda d: (d["createdAt"], d.get("eventTypeCode", 99), d["id"]))
        return out

    def _blocking_keys(self) -> set[str]:
        """Entities of events that must be resolved first (submitted / failed / mismatched)."""
        keys: set[str] = set()
        q = (self.client.collection(E.COLLECTION)
             .where(filter=FieldFilter("status", "in", [E.SUBMITTED, E.FAILED, E.MISMATCH])).limit(200))
        for s in q.stream():
            d = s.to_dict()
            keys.update(_keys_of(d))
        return keys

    def _inflight(self) -> dict | None:
        snap = self.doc(INFLIGHT_DOC).get()
        return snap.to_dict() if snap.exists else None

    # ------------------------------------------------------------------ submit
    def _submit_next(self) -> bool:
        candidates = self._open_events(self.settings.batch_size * 3)
        if not candidates:
            return False
        blocked = self._blocking_keys()
        now = self.clock()
        chosen: list[dict] = []
        target = None
        for ev in candidates:
            keys = _keys_of(ev)
            waiting = ev.get("nextAttemptAt") and ev["nextAttemptAt"] > now
            if waiting or keys & blocked:
                blocked |= keys       # later events of the same entities wait (ordering)
                continue
            contract = ev.get("contract") or E.LEDGER
            if target is None:
                target = contract
            if contract != target:    # one transaction = one contract; the other contract goes next cycle
                blocked |= keys
                continue
            chosen.append(ev)
            if len(chosen) >= self.settings.batch_size:
                break
        if not chosen:
            return False
        try:
            self.use(target).check_identity()
        except LedgerConfigError as exc:
            # e.g. the companion contract is not deployed yet: the evidence stays pending (visible), never lost
            for ev in chosen:
                self.client.collection(E.COLLECTION).document(ev["id"]).update(
                    {"lastError": str(exc)[:300], "nextAttemptAt": now + timedelta(seconds=60)})
            return False
        # Already on chain (e.g. confirmation write was lost)? Recover instead of resubmitting.
        fresh = []
        for ev in chosen:
            on_chain = self.ledger.get_event(ev["id"])
            if on_chain is None:
                fresh.append(ev)
                continue
            self._recover_existing(ev, on_chain)
        if not fresh:
            return True
        return self._send(fresh)

    def _send(self, evs: list[dict]) -> bool:
        led = self.ledger
        t0 = time.monotonic()
        base = led.event_count()
        items = []
        for i, ev in enumerate(evs):
            items.append({"eventId": ev["id"], "sequence": base + 1 + i, "eventType": ev["eventTypeCode"],
                          "schemaVersion": ev["schemaVersion"], "origin": ev["originCode"],
                          "payloadHash": ev["payloadHash"], "entityRef": ev["entityRef"],
                          "operationTime": to_unix(ev["operationTime"])})
        try:
            tx = led.build_anchor_tx(items, led.nonce())
        except LedgerUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 – estimate_gas reverted: find out why
            reason = led.explain_revert(items) if len(items) else str(exc)
            return self._handle_rejection(evs, items, reason)
        submitted_at = self.clock()
        # Durable BEFORE broadcast: hash + raw bytes + the exact items.
        self.doc(INFLIGHT_DOC).set({"txHash": tx.tx_hash, "rawTx": tx.raw_tx, "nonce": tx.nonce, "sender": tx.sender,
                                    "items": items, "submittedAt": submitted_at, "workerId": self.worker_id,
                                    "network": self.settings.network, "contract": self._target})
        batch = self.client.batch()
        for ev, it in zip(evs, items):
            batch.update(self.client.collection(E.COLLECTION).document(ev["id"]), {
                "status": E.SUBMITTED, "sequence": it["sequence"], "attempts": int(ev.get("attempts") or 0) + 1,
                "tx": {"hash": tx.tx_hash, "nonce": tx.nonce, "submittedAt": submitted_at, "sender": tx.sender,
                       "network": self.settings.network, "chainId": int(led.manifest["chainId"]),
                       "contractAddress": led.address, "contract": led.kind, "contractName": led.contract_name}})
        batch.commit()
        sent = led.broadcast(tx.raw_tx)
        t_sent = time.monotonic()
        if sent is None and led.transaction(tx.tx_hash) is None and led.receipt(tx.tx_hash) is None:
            # The node refused THIS signed transaction (e.g. another writer used the same nonce – only
            # possible without the lease). Nothing of ours is on chain: retry at once with a new nonce.
            for ev in evs:
                self.client.collection(E.COLLECTION).document(ev["id"]).update(
                    {"status": E.RETRY, "lastError": "nonce already used by another submission",
                     "nextAttemptAt": self.clock(), "tx": None})
            cur = self._inflight()
            if cur and cur.get("txHash") == tx.tx_hash:
                self.doc(INFLIGHT_DOC).delete()
            return True
        receipt = led.wait_receipt(tx.tx_hash)
        if receipt is None:
            return True   # stays submitted; recovered next cycle (re-broadcast / receipt lookup)
        self.metrics.append({"txHash": tx.tx_hash, "events": len(items), "submitS": round(t_sent - t0, 3),
                             "confirmS": round(time.monotonic() - t_sent, 3), "gasUsed": receipt["gasUsed"],
                             "feeWei": receipt["feeWei"], "at": submitted_at.isoformat()})
        self.metrics = self.metrics[-200:]
        return self._finish(items, receipt)

    def _finish(self, items: list[dict], receipt: dict) -> bool:
        if receipt["status"] != 1:
            reason = self.ledger.explain_revert(items)
            evs = [self._get(it["eventId"]) for it in items]
            self.doc(INFLIGHT_DOC).delete()
            return self._handle_rejection([e for e in evs if e], items, f"reverted on-chain: {reason}",
                                          receipt=receipt)
        by_id = {lg["eventId"]: lg for lg in receipt["logs"]
                 if lg["address"].lower() == self.ledger.address.lower()}
        now = self.clock()
        batch = self.client.batch()
        problems = []
        for it in items:
            lg = by_id.get(it["eventId"])
            ref = self.client.collection(E.COLLECTION).document(it["eventId"])
            if lg is None or lg["payloadHash"] != it["payloadHash"] or lg["sequence"] != it["sequence"]:
                problems.append(it["eventId"])
                batch.update(ref, {"status": E.RETRY, "lastError": "receipt log missing or different",
                                   "nextAttemptAt": now + timedelta(seconds=10)})
                continue
            batch.update(ref, {"status": E.CONFIRMED, "sequence": lg["sequence"], "lastError": None,
                               "tx": self._tx_meta(lg, receipt, now)})
        batch.commit()
        self.doc(INFLIGHT_DOC).delete()
        if not problems and self.settings.batch_size != self._normal_batch:
            self.settings = _with_batch(self.settings, self._normal_batch)   # isolation done: normal batches again
        return True

    def _tx_meta(self, lg: dict, receipt: dict | None, now: datetime) -> dict:
        led = self.ledger
        return {"hash": lg["txHash"], "blockNumber": lg["blockNumber"], "blockHash": lg["blockHash"],
                "logIndex": lg["logIndex"], "contractAddress": led.address, "contract": led.kind,
                "contractName": led.contract_name, "chainId": int(led.manifest["chainId"]),
                "network": self.settings.network, "sequence": lg["sequence"],
                "gasUsed": (receipt or {}).get("gasUsed"), "effectiveGasPrice": (receipt or {}).get("effectiveGasPrice"),
                "feeWei": (receipt or {}).get("feeWei"), "eventsInTx": len((receipt or {}).get("logs") or []) or None,
                "confirmedAt": now, "anchoredAtBlockTime": None, "writer": lg["writer"]}

    def _get(self, eid: str) -> dict | None:
        snap = self.client.collection(E.COLLECTION).document(eid).get()
        return snap.to_dict() if snap.exists else None

    def _handle_rejection(self, evs: list[dict], items: list[dict], reason: str, receipt: dict | None = None) -> bool:
        """Contract refused the batch. Sequence/duplicate races are retried; invalid events fail visibly."""
        now = self.clock()
        transient = any(k in reason for k in ("OutOfOrder", "DuplicateEvent", "no revert"))
        if transient or len(evs) > 1:
            # Retry soon – a multi-event batch is split into single events to isolate a bad one.
            for ev in evs:
                on_chain = self.ledger.get_event(ev["id"])
                if on_chain is not None:
                    self._recover_existing(ev, on_chain)
                    continue
                # Retry at once: either a race (sequence / duplicate) or the batch is split into single
                # events to isolate the one the contract refuses.
                self.client.collection(E.COLLECTION).document(ev["id"]).update({
                    "status": E.RETRY, "lastError": reason[:300], "nextAttemptAt": now,
                    "attempts": int(ev.get("attempts") or 0) + (0 if transient else 1)})
            if not transient:
                self.settings = _with_batch(self.settings, 1)
            return True
        ev = evs[0]
        attempts = int(ev.get("attempts") or 0) + 1
        status = E.FAILED if attempts >= MAX_ATTEMPTS_BEFORE_FAILED or "InvalidInput" in reason else E.RETRY
        self.client.collection(E.COLLECTION).document(ev["id"]).update({
            "status": status, "lastError": f"contract rejected: {reason}"[:300], "attempts": attempts,
            "nextAttemptAt": now + timedelta(seconds=min(300, 5 * 2 ** attempts))})
        if status == E.FAILED:
            self._failed_alert(ev, reason)
        return True

    def _failed_alert(self, ev: dict, reason: str) -> None:
        from ..clock import SystemClock
        from ..operations import Ctx
        from ..documents import raise_alert
        from ..store import run_transaction

        def op(data):
            ctx = Ctx(data, SystemClock())
            raise_alert(ctx, dedupe_key=f"ledger_failed:{ev['id']}",
                        title=f"Blockchain evidence could not be anchored: {E.EVENT_LABELS[ev['eventType']]}",
                        description=(f"The contract refused event {ev['eventKey']} ({reason}). The business record "
                                     "is unchanged; dependent evidence waits. Needs technical review."),
                        severity="high", entity_type=ev["entityType"].lower(), entity_id=ev["entityId"],
                        org_ids=[], driver_ids=[], state_code="NA", category="blockchain_integrity",
                        extra={"ledgerEventId": ev["id"], "kind": "anchor_failed"})

        try:
            run_transaction(self.client, op)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ recovery
    def _recover_existing(self, ev: dict, on_chain: dict) -> None:
        """The event is already on chain (earlier run): verify and record the ORIGINAL transaction."""
        ref = self.client.collection(E.COLLECTION).document(ev["id"])
        if on_chain["payloadHash"] != ev["payloadHash"]:
            ref.update({"status": E.MISMATCH, "lastError": "on-chain payload hash differs from the stored snapshot",
                        "sequence": on_chain["sequence"]})
            return
        lg = self.ledger.find_anchor_log(ev["id"])
        if lg is None:
            ref.update({"status": E.RETRY, "lastError": "event exists on chain but its log was not found",
                        "nextAttemptAt": self.clock() + timedelta(seconds=15)})
            return
        rc = self.ledger.receipt(lg["txHash"])
        ref.update({"status": E.CONFIRMED, "sequence": lg["sequence"], "lastError": None, "recovered": True,
                    "tx": self._tx_meta(lg, rc, self.clock())})

    def _recover_inflight(self) -> bool:
        inf = self._inflight()
        if inf is None:
            # Events left 'submitted' without an inflight record (very old crash): check the chain.
            q = (self.client.collection(E.COLLECTION).where(filter=FieldFilter("status", "==", E.SUBMITTED)).limit(50))
            stale = [s.to_dict() for s in q.stream()]
            for ev in stale:
                on_chain = self.use(ev.get("contract")).get_event(ev["id"])
                if on_chain is not None:
                    self._recover_existing(ev, on_chain)
                else:
                    self.client.collection(E.COLLECTION).document(ev["id"]).update(
                        {"status": E.RETRY, "lastError": "submission was not found on chain",
                         "nextAttemptAt": self.clock()})
            return bool(stale)
        self.use(inf.get("contract"))
        receipt = self.ledger.receipt(inf["txHash"])
        if receipt is None:
            # Not mined: re-broadcast the SAME signed transaction (same hash – never a duplicate).
            self.ledger.broadcast(inf["rawTx"])
            receipt = self.ledger.wait_receipt(inf["txHash"], min(12.0, self.settings.receipt_timeout_s))
            if receipt is None:
                tx = self.ledger.transaction(inf["txHash"])
                if tx is None and self.ledger.nonce() > int(inf["nonce"]):
                    # The nonce was used by something else: re-check every event on chain, then retry.
                    for it in inf["items"]:
                        ev = self._get(it["eventId"])
                        if not ev:
                            continue
                        on_chain = self.ledger.get_event(it["eventId"])
                        if on_chain is not None:
                            self._recover_existing(ev, on_chain)
                        else:
                            self.client.collection(E.COLLECTION).document(it["eventId"]).update(
                                {"status": E.RETRY, "lastError": "replaced transaction", "nextAttemptAt": self.clock()})
                    self.doc(INFLIGHT_DOC).delete()
                return False
        return self._finish(inf["items"], receipt)


def _with_batch(s: LedgerSettings, n: int) -> LedgerSettings:
    from dataclasses import replace

    return replace(s, batch_size=n)


def _keys_of(ev: dict) -> set[str]:
    keys = {f"E:{ev['entityType']}:{ev['entityId']}"}
    keys.update(f"C:{c}" for c in ev.get("cartonIds") or [])
    return keys


# ---------------------------------------------------------------- process-wide worker
_worker: LedgerWorker | None = None
_worker_lock = threading.Lock()


def get_worker(client=None) -> LedgerWorker | None:
    global _worker
    with _worker_lock:
        if _worker is None:
            s = load_ledger_settings()
            if not s.enabled:
                return None
            if client is None:
                from ..firebase import db

                client = db()
            _worker = LedgerWorker(client, s)
        return _worker


def reset_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is not None:
            _worker.stop(1.0)
        _worker = None
