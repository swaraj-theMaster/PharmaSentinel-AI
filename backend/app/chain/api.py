"""Stage 8 endpoints – blockchain status, evidence, explorer and integrity verification.

Role scope (existing permissions):
* regulator – everything (explorer, transactions, blocks, verification, metrics);
* other roles – only ledger events of their own organisation (``organizationIds``) or,
  for drivers, their own journeys (``driverIds``); no raw explorer / verification.
Ledger events never contain patient, prescription, referral, identity or account data.
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from fastapi import APIRouter, Depends, Query
from google.cloud.firestore_v1.base_query import FieldFilter
from google.cloud import firestore
from pydantic import BaseModel, Field

from ..auth import active_actor
from ..errors import ApiError
from ..operations import Actor
from . import events as E
from . import verify as V
from .config import LedgerConfigError, load_ledger_settings
from .ledger import BlockchainLedger, LedgerIdentityError, LedgerUnavailable

_ledger_lock = threading.Lock()
_ledger: BlockchainLedger | None = None
_ledger_error: str | None = None


def get_ledger() -> BlockchainLedger | None:
    global _ledger, _ledger_error
    with _ledger_lock:
        if _ledger is None:
            try:
                s = load_ledger_settings()
                if not s.enabled:
                    _ledger_error = "The blockchain ledger is disabled (PHARMA_LEDGER_MODE=disabled)."
                    return None
                _ledger = BlockchainLedger(s)
                _ledger_error = None
            except (LedgerConfigError, FileNotFoundError) as exc:
                _ledger_error = str(exc)
                return None
        return _ledger


_recon: BlockchainLedger | None = None


def get_recon_ledger() -> BlockchainLedger | None:
    """Stage 11: the companion PharmaSentinelReconciliation contract (None until it is deployed)."""
    global _recon
    with _ledger_lock:
        if _recon is None:
            try:
                s = load_ledger_settings()
                if s.enabled and s.recon_manifest() is not None:
                    _recon = BlockchainLedger(s, contract="reconciliation")
            except (LedgerConfigError, FileNotFoundError):
                return None
        return _recon


def ledger_for_event(ev: dict) -> BlockchainLedger | None:
    return get_recon_ledger() if ev.get("contract") == E.RECONCILIATION else get_ledger()


def reset_ledger() -> None:
    global _ledger, _recon
    with _ledger_lock:
        _ledger = None
        _recon = None


class VerifyRequest(BaseModel):
    scope: str = Field(pattern="^(carton|batch|shipment|all)$")
    id: Optional[str] = Field(default=None, max_length=60)
    raiseAlerts: bool = True


STATUS_TEXT = {
    E.PENDING: "Waiting to be written to the blockchain",
    E.SUBMITTED: "Sent to the blockchain – waiting for the block",
    E.CONFIRMED: "Protected on the blockchain",
    E.RETRY: "Will be retried automatically",
    E.FAILED: "Could not be written – needs technical review",
    E.MISMATCH: "Integrity mismatch – the blockchain shows different data",
}


def public_event(ev: dict, *, full: bool) -> dict:
    tx = ev.get("tx") or {}
    out = {"id": ev["id"], "eventKey": ev["eventKey"], "eventType": ev["eventType"],
           "label": E.EVENT_LABELS[ev["eventType"]], "origin": ev["origin"], "entityType": ev["entityType"],
           "entityId": ev["entityId"], "refs": ev.get("refs") or [], "cartonIds": ev.get("cartonIds") or [],
           "operationTime": ev.get("operationTime"), "createdAt": ev.get("createdAt"), "status": ev["status"],
           "statusText": STATUS_TEXT.get(ev["status"], ev["status"]), "payloadHash": ev["payloadHash"],
           "sequence": ev.get("sequence"), "attempts": ev.get("attempts", 0), "lastError": ev.get("lastError"),
           "recovered": bool(ev.get("recovered")),
           "tx": None if not tx else {k: tx.get(k) for k in ("hash", "blockNumber", "blockHash", "logIndex",
                                                             "contractAddress", "chainId", "network", "gasUsed",
                                                             "effectiveGasPrice", "feeWei", "confirmedAt",
                                                             "submittedAt", "sequence")}}
    if full:
        out["snapshot"] = ev["snapshot"]
        out["canonical"] = ev["canonical"]
        out["entityRef"] = ev["entityRef"]
        out["schemaVersion"] = ev["schemaVersion"]
        out["scheme"] = ev.get("scheme")
    return out


def build_router(db_fn, worker_fn) -> APIRouter:
    r = APIRouter(tags=["Q. blockchain ledger"])
    A = Depends(active_actor)

    def col():
        return db_fn().collection(E.COLLECTION)

    def visible(v: Actor, ev: dict) -> bool:
        if v.is_regulator:
            return True
        if v.role == "driver":
            return v.driverId in (ev.get("driverIds") or [])
        return bool(v.organizationId) and v.organizationId in (ev.get("organizationIds") or [])

    def regulator_only(v: Actor):
        if not v.is_regulator:
            raise ApiError("forbidden", "Only the regulator can use the blockchain explorer.")

    def ledger_or_reason():
        led = get_ledger()
        return led, (None if led else _ledger_error)

    # ------------------------------------------------------------------ status
    @r.get("/ledger/status")
    def status(v: Actor = A):
        s = load_ledger_settings()
        led, reason = ledger_or_reason()
        out = {"enabled": s.enabled, "mode": s.mode, "network": s.network, "consensus": s.consensus,
               "expectedChainId": s.chain_id, "contractAddress": led.address if led else None,
               "deployBlock": (led.manifest or {}).get("deployBlock") if led else None,
               "deployTxHash": (led.manifest or {}).get("deployTxHash") if led else None,
               "available": False, "identityOk": False, "problem": reason, "node": None, "counts": None,
               "worker": None, "gasPriceWei": None, "configuredValidators": None}
        if led:
            try:
                led.check_identity(force=True)
                out["identityOk"] = True
                node = led.status()
                out["node"] = node
                out["available"] = True
                out["gasPriceWei"] = node["gasPrice"]
                out["configuredValidators"] = len(node["validators"]) if node.get("validators") else None
            except LedgerIdentityError as exc:
                out["problem"] = str(exc)
                out["available"] = True
            except LedgerUnavailable as exc:
                out["problem"] = str(exc)
        rec = get_recon_ledger() if led else None
        out["reconciliation"] = None
        if rec is not None:
            info = {"contract": "PharmaSentinelReconciliation", "contractAddress": rec.address,
                    "deployBlock": rec.manifest.get("deployBlock"), "deployTxHash": rec.manifest.get("deployTxHash"),
                    "eventCount": None, "identityOk": False}
            try:
                rec.check_identity(force=True)
                info["identityOk"] = True
                info["eventCount"] = rec.event_count()
            except (LedgerIdentityError, LedgerUnavailable) as exc:
                info["problem"] = str(exc)
            out["reconciliation"] = info
        if v.is_regulator:
            counts = {}
            for st in (E.PENDING, E.SUBMITTED, E.CONFIRMED, E.RETRY, E.FAILED, E.MISMATCH):
                agg = col().where(filter=FieldFilter("status", "==", st)).count().get()
                counts[st] = int(agg[0][0].value)
            alerts = (db_fn().collection("alerts").where(filter=FieldFilter("category", "==", "blockchain_integrity"))
                      .where(filter=FieldFilter("status", "in", ["open", "acknowledged"])).count().get())
            counts["integrityDiscrepancies"] = int(alerts[0][0].value)
            out["counts"] = counts
            w = worker_fn()
            snap = db_fn().collection("system").document("ledger_status").get()
            mig = db_fn().collection("system").document("ledger_migration").get()
            out["worker"] = {"running": bool(w and w._thread and w._thread.is_alive()),
                             "lastError": w.last_error if w else None, "cycles": w.cycles if w else 0,
                             "state": (snap.to_dict() or {}) if snap.exists else None}
            out["migration"] = mig.to_dict() if mig.exists else None
        return out

    # ------------------------------------------------------------------ events (paginated)
    @r.get("/ledger/events")
    def list_events(q: Optional[str] = Query(None, max_length=80), type: Optional[str] = Query(None, max_length=40),
                    status: Optional[str] = Query(None, max_length=30), origin: Optional[str] = Query(None, max_length=20),
                    limit: int = Query(25, ge=1, le=100), after: Optional[str] = Query(None, max_length=80),
                    v: Actor = A):
        query = col()
        term = (q or "").strip()
        if term:
            if term.lower().startswith("0x") and len(term) == 66:
                ev_snap = col().document(term.lower()).get()
                if ev_snap.exists:
                    rows = [ev_snap.to_dict()]
                    return {"items": [public_event(e, full=False) for e in rows if visible(v, e)], "next": None}
                query = query.where(filter=FieldFilter("tx.hash", "==", term.lower()))
            else:
                query = query.where(filter=FieldFilter("refs", "array_contains", term.upper()))
        elif not v.is_regulator:
            if v.role == "driver":
                query = query.where(filter=FieldFilter("driverIds", "array_contains", v.driverId or "-"))
            else:
                query = query.where(filter=FieldFilter("organizationIds", "array_contains", v.organizationId or "-"))
        if type:
            query = query.where(filter=FieldFilter("eventType", "==", type))
        if status:
            query = query.where(filter=FieldFilter("status", "==", status))
        if origin:
            query = query.where(filter=FieldFilter("origin", "==", origin))
        query = query.order_by("createdAt", direction=firestore.Query.DESCENDING)
        if after:
            cur = col().document(after).get()
            if cur.exists:
                query = query.start_after(cur)
        rows = [s.to_dict() for s in query.limit(limit + 1).stream()]
        nxt = rows[limit]["id"] if len(rows) > limit else None
        rows = [e for e in rows[:limit] if visible(v, e)]
        if not rows and nxt is None and term and not v.is_regulator:
            rows = []
        return {"items": [public_event(e, full=False) for e in rows], "next": nxt}

    @r.get("/ledger/events/{event_id}")
    def event_detail(event_id: str, v: Actor = A):
        snap = col().document(event_id.lower()).get()
        if not snap.exists:
            raise ApiError("not_found", "Ledger event not found.")
        ev = snap.to_dict()
        if not visible(v, ev):
            raise ApiError("forbidden", "This blockchain record belongs to another organisation.")
        led, reason = ledger_or_reason()
        check = V.check_event(ev, ledger_for_event(ev) if led else None, {})
        return {"event": public_event(ev, full=True), "check": check, "problem": reason}

    @r.get("/ledger/evidence")
    def evidence(ref: str = Query(..., max_length=60), v: Actor = A):
        """Evidence summary for one batch / carton / shipment / journey / dispensing reference (role scoped)."""
        key = ref.strip().upper()
        rows = [s.to_dict() for s in col().where(filter=FieldFilter("refs", "array_contains", key)).limit(200).stream()]
        rows = [e for e in rows if visible(v, e)]
        rows.sort(key=lambda e: (e.get("createdAt"), e["id"]))
        counts: dict[str, int] = {}
        for e in rows:
            counts[e["status"]] = counts.get(e["status"], 0) + 1
        overall = ("none" if not rows else "confirmed" if counts.get(E.CONFIRMED, 0) == len(rows) else
                   "problem" if counts.get(E.FAILED) or counts.get(E.MISMATCH) else "pending")
        return {"ref": key, "overall": overall, "counts": counts,
                "items": [public_event(e, full=False) for e in rows]}

    # ------------------------------------------------------------------ explorer (regulator)
    @r.get("/ledger/tx/{tx_hash}")
    def tx_detail(tx_hash: str, v: Actor = A):
        regulator_only(v)
        led, reason = ledger_or_reason()
        if not led:
            raise ApiError("service_unavailable", reason or "Ledger not configured.")
        try:
            rc = led.receipt(tx_hash)
            tx = led.transaction(tx_hash)
        except LedgerUnavailable as exc:
            raise ApiError("service_unavailable", str(exc))
        if rc is None and tx is None:
            raise ApiError("not_found", "Transaction not found on this chain.")
        evs = [public_event(s.to_dict(), full=False)
               for s in col().where(filter=FieldFilter("tx.hash", "==", tx_hash.lower())).limit(60).stream()]
        return {"receipt": rc, "transaction": tx, "events": evs}

    @r.get("/ledger/blocks/{number}")
    def block_detail(number: str, v: Actor = A):
        regulator_only(v)
        led, reason = ledger_or_reason()
        if not led:
            raise ApiError("service_unavailable", reason or "Ledger not configured.")
        ident = "latest" if number == "latest" else int(number) if number.isdigit() else None
        if ident is None:
            raise ApiError("validation_failed", "Block number must be a whole number or 'latest'.")
        try:
            b = led.block(ident)
        except LedgerUnavailable as exc:
            raise ApiError("service_unavailable", str(exc))
        if b is None:
            raise ApiError("not_found", "Block not found.")
        return b

    @r.get("/ledger/timeline/{ref}")
    def timeline(ref: str, v: Actor = A):
        key = ref.strip().upper()
        if key.startswith("QR-"):
            key_pkg = key[3:]
        else:
            key_pkg = key
        rows = [s.to_dict() for s in col().where(filter=FieldFilter("refs", "array_contains", key_pkg)).limit(300).stream()]
        rows = [e for e in rows if visible(v, e)]
        rows.sort(key=lambda e: (e.get("operationTime"), e.get("createdAt"), e["id"]))
        return {"ref": key, "items": [public_event(e, full=False) for e in rows]}

    @r.post("/ledger/verify")
    def run_verify(body: VerifyRequest, v: Actor = A):
        regulator_only(v)
        if body.scope != "all" and not body.id:
            raise ApiError("validation_failed", "Enter the carton, batch or shipment ID to verify.", {"id": "Required."})
        led, _ = ledger_or_reason()
        t0 = time.monotonic()
        report = V.Verifier(db_fn(), led, get_recon_ledger()).verify(body.scope, (body.id or "").strip().upper() or None)
        report["alertIds"] = V.raise_integrity_alerts(db_fn(), report) if body.raiseAlerts else []
        if body.scope == "all":
            from .. import intel

            intel.save_integrity_snapshot(report)   # Stage 9: cached, timestamped result for compliance
        report["totalMs"] = int((time.monotonic() - t0) * 1000)
        return report

    @r.get("/ledger/metrics")
    def metrics(v: Actor = A):
        regulator_only(v)
        w = worker_fn()
        return {"transactions": list(w.metrics) if w else []}

    return r
