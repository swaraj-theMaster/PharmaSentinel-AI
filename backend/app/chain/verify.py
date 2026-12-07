"""Blockchain-backed integrity verification (Stage 8, Module K + L).

For each carton in scope:

1. every ledger event of the carton: the stored snapshot is re-serialized canonically and
   re-hashed; the hash must equal the stored ``payloadHash`` (detects a rewritten snapshot);
2. every event marked *confirmed* must exist in the contract with the SAME payload hash
   (detects a missing or altered on-chain commitment);
3. the expected carton state is rebuilt from the evidence (registration or baseline
   checkpoint, then transfers, receipts, holds, decisions, dispensing) and compared with
   the operational database: ownership, custody, held status, remaining units, dispensed
   units, and quantity conservation (original = remaining + dispensed);
4. per shipment with Stage 8 receipt evidence: the received carton set in the database
   must equal the union of the cartons in its receipt events.

Results are classified – pending evidence is NOT tampering, an unreachable node is an
infrastructure problem, and old records without evidence are "historical evidence
incomplete". Discrepancies raise ONE deduplicated alert per carton / shipment and kind.
Nothing is ever modified or re-anchored automatically.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from . import canonical as C
from . import events as E
from .ledger import BlockchainLedger, LedgerIdentityError, LedgerUnavailable

# Classification (most severe last).
OK = "confirmed_matching"
PENDING = "pending"
UNAVAILABLE = "blockchain_unavailable"
INCOMPLETE = "historical_incomplete"
FAILED = "anchor_failed"
MISSING = "missing_confirmed_event"
PAYLOAD = "payload_mismatch"
STATE = "state_mismatch"
SEVERITY = [OK, PENDING, UNAVAILABLE, INCOMPLETE, FAILED, MISSING, PAYLOAD, STATE]
LABELS = {
    OK: "Confirmed on the blockchain and matching",
    PENDING: "Blockchain protection still pending",
    UNAVAILABLE: "Blockchain network unavailable – could not check",
    INCOMPLETE: "Historical evidence incomplete (before Stage 8)",
    FAILED: "Evidence could not be anchored (technical review)",
    MISSING: "Confirmed evidence missing on the blockchain",
    PAYLOAD: "Evidence snapshot does not match its blockchain commitment",
    STATE: "Database state differs from the blockchain-backed evidence",
}
ALERTING = {MISSING, PAYLOAD, STATE}

TRANSFER_TYPES = {"DISPATCH_TO_WAREHOUSE", "WAREHOUSE_RECEIPT", "DRIVER_PICKUP", "SECOND_LEG_PICKUP",
                  "DISTRIBUTOR_RECEIPT", "PHARMACY_RECEIPT"}
RECEIPT_TYPES = {"WAREHOUSE_RECEIPT", "DISTRIBUTOR_RECEIPT", "PHARMACY_RECEIPT"}


def worst(statuses) -> str:
    s = list(statuses) or [OK]
    return max(s, key=SEVERITY.index)


def _sort_key(ev: dict):
    """Commit order; events with the same timestamp follow the lifecycle order (registration before
    transfers before receipts before holds before dispensing)."""
    created = ev.get("createdAt") or datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (created, E.EVENT_TYPES.get(ev["eventType"], 99), ev["id"])


# ============================================================================ event-level checks


def check_event(ev: dict, ledger: BlockchainLedger | None, cache: dict) -> dict:
    """Snapshot hash + on-chain commitment of ONE event."""
    out: dict[str, Any] = {"eventId": ev["id"], "eventType": ev["eventType"], "label": E.EVENT_LABELS[ev["eventType"]],
                           "origin": ev["origin"], "ledgerStatus": ev["status"], "payloadHash": ev["payloadHash"],
                           "operationTime": ev.get("operationTime"), "sequence": ev.get("sequence"),
                           "txHash": (ev.get("tx") or {}).get("hash"),
                           "blockNumber": (ev.get("tx") or {}).get("blockNumber"), "problems": []}
    recomputed = C.payload_hash(ev["snapshot"])
    out["recomputedHash"] = recomputed
    if recomputed != ev["payloadHash"] or C.keccak_hex(ev["canonical"].encode("utf-8")) != ev["payloadHash"]:
        out["problems"].append("The stored event snapshot was changed after it was recorded (its hash no longer "
                               "matches the original commitment).")
        out["status"] = PAYLOAD
        if ev["status"] != E.CONFIRMED:
            return out
    if ev["status"] in (E.PENDING, E.SUBMITTED, E.RETRY):
        out.setdefault("status", PENDING)
        return out
    if ev["status"] == E.FAILED:
        out.setdefault("status", FAILED)
        return out
    if ev["status"] == E.MISMATCH:
        out["problems"].append("The worker found a different payload hash on the blockchain for this event.")
        out["status"] = PAYLOAD
        return out
    # confirmed -> must be on chain with the same hash
    if ledger is None:
        out["status"] = worst([out.get("status", OK), UNAVAILABLE])
        return out
    try:
        if ev["id"] not in cache:
            cache[ev["id"]] = ledger.get_event(ev["id"])
        rec = cache[ev["id"]]
    except (LedgerUnavailable, LedgerIdentityError) as exc:
        out["problems"].append(str(exc))
        out["status"] = worst([out.get("status", OK), UNAVAILABLE])
        return out
    if rec is None:
        out["problems"].append("Firestore says this event is confirmed, but the contract has no such event.")
        out["status"] = MISSING
        return out
    out["onChain"] = rec
    if rec["payloadHash"] != ev["payloadHash"]:
        out["problems"].append("The blockchain commitment differs from the stored payload hash.")
        out["status"] = PAYLOAD
    elif (ev.get("tx") or {}).get("blockNumber") not in (None, rec["blockNumber"]):
        out["problems"].append("The recorded block number differs from the contract record.")
        out["status"] = MISSING
    out.setdefault("status", OK)
    return out


# ============================================================================ state reconstruction


def _blank() -> dict:
    return {"known": False, "initialUnits": None, "remainingUnits": None, "dispensedUnits": 0, "writtenOffUnits": 0,
            "ownerOrgId": None, "custodianType": None, "custodianId": None, "held": False, "basis": None}


def apply_event(state: dict, ev: dict, pid: str) -> list[str]:
    """Applies one event's evidence to a carton state. Returns internal-consistency problems."""
    p = ev["snapshot"]["payload"]
    t = ev["eventType"]
    issues: list[str] = []
    if t == "BASELINE_CHECKPOINT":
        state.update({"known": True, "initialUnits": p["initialUnits"], "remainingUnits": p["remainingUnits"],
                      "dispensedUnits": p["dispensedUnits"], "ownerOrgId": p["ownerOrgId"],
                      "custodianType": p["custodianType"], "custodianId": p["custodianId"], "held": p["held"],
                      "basis": "baseline"})
        return issues
    if not state["known"] and t != "CARTONS_REGISTERED":
        return issues
    if t == "CARTONS_REGISTERED":
        c = next((x for x in p["cartons"] if x["packageId"] == pid), None)
        if c:
            state.update({"known": True, "initialUnits": c["initialUnits"], "remainingUnits": c["initialUnits"],
                          "dispensedUnits": 0, "ownerOrgId": c["ownerOrgId"], "custodianType": c["custodianType"],
                          "custodianId": c["custodianId"], "held": False, "basis": "registration"})
    elif t == "DISPATCH_TO_WAREHOUSE" or t in ("DRIVER_PICKUP", "SECOND_LEG_PICKUP"):
        state.update({"ownerOrgId": p["ownerAfter"], "custodianType": p["custodyAfter"]["type"],
                      "custodianId": p["custodyAfter"]["id"]})
    elif t in RECEIPT_TYPES:
        state.update({"ownerOrgId": p["ownerAfter"], "custodianType": p["custodyAfter"]["type"],
                      "custodianId": p["custodyAfter"]["id"], "held": pid in set(p.get("heldCartons") or [])})
    elif t == "QUALITY_HOLD_CREATED":
        state["held"] = True
    elif t == "QUALITY_HOLD_DECISION":
        state["held"] = bool(p["heldAfter"])
    elif t == "DISPENSING":
        if state["remainingUnits"] is not None and p["cartonUnitsBefore"] != state["remainingUnits"]:
            issues.append(f"{ev['eventKey']}: evidence says {p['cartonUnitsBefore']} units before dispensing, the "
                          f"earlier evidence says {state['remainingUnits']}.")
        if p["cartonUnitsBefore"] - p["units"] != p["cartonUnitsAfter"]:
            issues.append(f"{ev['eventKey']}: before − dispensed ≠ after inside the evidence.")
        state["remainingUnits"] = (state["remainingUnits"] if state["remainingUnits"] is not None
                                   else p["cartonUnitsBefore"]) - p["units"]
        state["dispensedUnits"] = int(state["dispensedUnits"] or 0) + p["units"]
    elif t == "CARTON_LOSS_DISPOSITION":
        # Stage 11 (companion reconciliation contract): the outstanding units are recorded as written off; the
        # carton keeps its last known owner / custody (a disposition, never a receipt).
        if state["remainingUnits"] is not None and p["unitsBefore"] != state["remainingUnits"]:
            issues.append(f"{ev['eventKey']}: evidence says {p['unitsBefore']} units before the disposition, the "
                          f"earlier evidence says {state['remainingUnits']}.")
        state["remainingUnits"] = 0
        state["writtenOffUnits"] = int(state.get("writtenOffUnits") or 0) + int(p["writtenOffUnits"])
    return issues


def expected_state(pid: str, evs: list[dict]) -> tuple[dict, list[str], list[dict]]:
    """Expected state from the evidence (latest baseline, then native events after it)."""
    evs = sorted(evs, key=_sort_key)
    base_idx = max((i for i, e in enumerate(evs) if e["eventType"] == "BASELINE_CHECKPOINT"), default=None)
    used = []
    state = _blank()
    issues: list[str] = []
    for i, ev in enumerate(evs):
        if ev["origin"] == "retrospective":
            continue                      # timeline only – never used to derive state
        if base_idx is not None and i < base_idx:
            continue
        issues += apply_event(state, ev, pid)
        used.append(ev)
    return state, issues, used


def recorded_state(p: dict) -> dict:
    dispensed = p.get("dispensedUnits")
    if dispensed is None:   # Stage 11: units written off are not dispensed
        dispensed = int(p["initialUnits"]) - int(p["remainingUnits"]) - int(p.get("writtenOffUnits") or 0)
    # writtenOffUnits: Stage 11. A missing value is 0 – before Stage 11 no write-off operation existed at all.
    return {"initialUnits": int(p["initialUnits"]), "remainingUnits": int(p["remainingUnits"]),
            "dispensedUnits": int(dispensed), "writtenOffUnits": int(p.get("writtenOffUnits") or 0),
            "ownerOrgId": p.get("ownerOrgId"),
            "custodianType": p.get("custodianType"), "custodianId": p.get("custodianId"),
            "held": p.get("state") == "held"}


FIELDS = [("initialUnits", "Original units"), ("remainingUnits", "Remaining units"),
          ("dispensedUnits", "Dispensed units"), ("writtenOffUnits", "Written-off units"),
          ("ownerOrgId", "Recorded owner"),
          ("custodianType", "Custody type"), ("custodianId", "Custodian"), ("held", "On quality hold")]


# ============================================================================ the verifier


class Verifier:
    def __init__(self, client, ledger: BlockchainLedger | None, recon: BlockchainLedger | None = None) -> None:
        self.client = client
        self.ledger = ledger
        self.recon = recon     # Stage 11: companion reconciliation contract (loss dispositions)
        self._chain_cache: dict[str, dict | None] = {}

    # ---- loading (bounded queries)
    def events_for_cartons(self, pids: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {p: [] for p in pids}
        seen: dict[str, dict] = {}
        for i in range(0, len(pids), 30):
            chunk = pids[i:i + 30]
            q = self.client.collection(E.COLLECTION).where(filter=FieldFilter("cartonIds", "array_contains_any", chunk))
            for s in q.stream():
                seen[s.id] = s.to_dict()
        for ev in seen.values():
            for c in ev.get("cartonIds") or []:
                if c in out:
                    out[c].append(ev)
        return out

    def packages(self, pids: list[str]) -> dict[str, dict | None]:
        refs = [self.client.collection("packages").document(p) for p in pids]
        got = {s.id: (s.to_dict() if s.exists else None) for s in self.client.get_all(refs)} if refs else {}
        return {p: got.get(p) for p in pids}

    def cartons_in_scope(self, scope: str, ident: str | None) -> list[str]:
        col = self.client.collection("packages")
        if scope == "carton":
            pid = (ident or "").upper()
            if pid.startswith("QR-"):
                pid = pid[3:]
            return [pid]
        if scope == "batch":
            return sorted(s.id for s in col.where(filter=FieldFilter("batchId", "==", ident)).stream())
        if scope == "shipment":
            snap = self.client.collection("shipments").document(ident or "-").get()
            return sorted((snap.to_dict() or {}).get("packageIds") or []) if snap.exists else []
        if scope == "all":
            return sorted(s.id for s in col.select(["batchId"]).stream())
        raise ValueError("scope must be carton | batch | shipment | all")

    # ---- run
    def verify(self, scope: str, ident: str | None = None) -> dict:
        t0 = time.monotonic()
        pids = self.cartons_in_scope(scope, ident)
        pkgs = self.packages(pids)
        by_carton = self.events_for_cartons(pids)
        event_checks: dict[str, dict] = {}
        cartons = []
        shipment_ids: set[str] = set()
        for pid in pids:
            p = pkgs.get(pid)
            evs = by_carton.get(pid, [])
            for ev in evs:
                if ev["id"] not in event_checks:
                    event_checks[ev["id"]] = check_event(
                        ev, self.recon if ev.get("contract") == E.RECONCILIATION else self.ledger, self._chain_cache)
                if ev["eventType"] in RECEIPT_TYPES and ev["origin"] == "native":
                    shipment_ids.add(ev["entityId"])
            cartons.append(self._carton(pid, p, evs, event_checks))
        shipments = [self._shipment(sid) for sid in sorted(shipment_ids)]
        overall = worst([c["status"] for c in cartons] + [s["status"] for s in shipments])
        counts: dict[str, int] = {}
        for c in cartons:
            counts[c["status"]] = counts.get(c["status"], 0) + 1
        return {"scope": scope, "id": ident, "status": overall, "label": LABELS[overall],
                "cartonCount": len(cartons), "eventCount": len(event_checks), "counts": counts,
                "cartons": cartons, "shipments": shipments,
                "events": sorted(event_checks.values(), key=lambda e: (e.get("sequence") or 10**12, e["eventId"])),
                "durationMs": int((time.monotonic() - t0) * 1000), "checkedAt": datetime.now(timezone.utc),
                "network": self.ledger.settings.network if self.ledger else None,
                "note": "Blockchain evidence proves that recorded events were not changed after anchoring. It does "
                        "not prove the physical authenticity of a medicine."}

    def _carton(self, pid: str, p: dict | None, evs: list[dict], checks: dict) -> dict:
        res: dict[str, Any] = {"packageId": pid, "qrId": f"QR-{pid}", "eventIds": [e["id"] for e in evs],
                               "comparison": [], "problems": []}
        if p is None:
            res.update(status=INCOMPLETE if not evs else STATE, problems=["Carton not found in the database."])
            return res
        res["batchId"] = p.get("batchId")
        ev_statuses = [checks[e["id"]]["status"] for e in evs]
        exp, issues, used = expected_state(pid, evs)
        rec = recorded_state(p)
        if not exp["known"]:
            res.update(status=worst([INCOMPLETE, *[s for s in ev_statuses if s in (PAYLOAD, MISSING)]]),
                       problems=["No registration or baseline evidence for this carton yet (created before Stage 8 "
                                 "and not migrated, or its registration event is missing)."], recorded=rec)
            return res
        res["basis"] = exp["basis"]
        mismatched = []
        for key, label in FIELDS:
            e_val, r_val = exp.get(key), rec.get(key)
            same = e_val == r_val
            res["comparison"].append({"field": key, "label": label, "expected": e_val, "recorded": r_val,
                                      "matches": same})
            if not same:
                mismatched.append(label)
        conserved = rec["initialUnits"] == rec["remainingUnits"] + rec["dispensedUnits"] + rec["writtenOffUnits"]
        res["conservation"] = {"original": rec["initialUnits"], "remaining": rec["remainingUnits"],
                               "dispensed": rec["dispensedUnits"], "writtenOff": rec["writtenOffUnits"],
                               "holds": conserved, "expectedRemaining": exp["remainingUnits"]}
        if not conserved:
            res["problems"].append(f"Quantity conservation fails in the database: {rec['initialUnits']} original ≠ "
                                   f"{rec['remainingUnits']} remaining + {rec['dispensedUnits']} dispensed + "
                                   f"{rec['writtenOffUnits']} written off.")
        res["problems"] += issues
        open_evs = [e for e in used if checks[e["id"]]["status"] == PENDING]
        status_list = list(ev_statuses)
        if mismatched or not conserved or issues:
            if open_evs:
                # The pending evidence may explain the difference: wait, never call it tampering.
                res["problems"].append("Some evidence is still pending; the comparison is repeated after "
                                       "confirmation.")
                status_list.append(PENDING)
            else:
                res["problems"].insert(0, "Different from the evidence: " + ", ".join(mismatched or ["quantities"]))
                status_list.append(STATE)
        res["expected"], res["recorded"] = exp, rec
        res["status"] = worst(status_list or [OK])
        return res

    def _shipment(self, sid: str) -> dict:
        snap = self.client.collection("shipments").document(sid).get()
        s = snap.to_dict() if snap.exists else {}
        q = self.client.collection(E.COLLECTION).where(filter=FieldFilter("entityId", "==", sid))
        evs = [x.to_dict() for x in q.stream()]
        receipts = [e for e in evs if e["eventType"] in RECEIPT_TYPES]
        native = [e for e in receipts if e["origin"] == "native"]
        retro = [e for e in receipts if e["origin"] != "native"]
        expected = sorted({c["packageId"] for e in receipts for c in e["snapshot"]["payload"]["receivedCartons"]})
        recorded = sorted(set(s.get("receivedPackageIds") or []))
        out = {"shipmentId": sid, "expectedReceived": expected, "recordedReceived": recorded,
               "receiptEvents": len(receipts), "status": OK, "problems": []}
        if retro and not native:
            out["status"] = INCOMPLETE
        elif expected != recorded:
            pend = any(e["status"] != E.CONFIRMED for e in native)
            out["status"] = PENDING if pend else STATE
            out["problems"].append("The received carton set differs from the receipt evidence: database "
                                   f"{recorded}, evidence {expected}.")
        return out


# ============================================================================ alerts (deduplicated)


def raise_integrity_alerts(client, report: dict) -> list[str]:
    from ..clock import SystemClock
    from ..documents import raise_alert
    from ..operations import Ctx
    from ..store import run_transaction

    findings = []
    for c in report["cartons"]:
        if c["status"] in ALERTING:
            findings.append(("carton", c["packageId"], c["status"], c))
    for s in report["shipments"]:
        if s["status"] == STATE:
            findings.append(("shipment", s["shipmentId"], "receipt_set", s))
    created: list[str] = []
    for kind, ident, status, detail in findings:
        title = {"carton": {STATE: f"Integrity mismatch on {ident}: database differs from blockchain evidence",
                            PAYLOAD: f"Integrity mismatch on {ident}: evidence snapshot altered",
                            MISSING: f"Integrity problem on {ident}: confirmed evidence missing on the blockchain"},
                 "shipment": {"receipt_set": f"Integrity mismatch on {ident}: received carton set differs"}}[kind][status]
        desc = "; ".join(detail.get("problems") or [])[:900]
        signature = C.keccak_hex(repr(sorted((x["field"], str(x["recorded"])) for x in detail.get("comparison", [])
                                             if not x["matches"])).encode() + desc.encode())[:18]

        def op(data, kind=kind, ident=ident, status=status, title=title, desc=desc, signature=signature):
            ctx = Ctx(data, SystemClock())
            pkg = ctx.package(ident) if kind == "carton" else None
            orgs = [pkg.get("ownerOrgId")] if pkg else []
            return raise_alert(ctx, dedupe_key=f"ledger_integrity:{kind}:{ident}:{status}:{signature}",
                               title=title, description=desc + " No record was changed automatically; a regulator "
                               "investigation (Stage 10) decides what happened.", severity="high",
                               entity_type="package" if kind == "carton" else "shipment", entity_id=ident,
                               org_ids=orgs, driver_ids=[], state_code="NA", category="blockchain_integrity",
                               extra={"integrityStatus": status, "verificationScope": report["scope"]})

        aid = run_transaction(client, op)
        if aid:
            created.append(aid)
    return created
