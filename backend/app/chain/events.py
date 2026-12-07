"""Blockchain lifecycle events and the transactional outbox (Stage 8).

Business operations call the ``record_*`` helpers INSIDE their Firestore
transaction. Each helper writes one ``ledger_events`` document (status
``pending``) in the same commit as the business change:

* the business operation fails  -> nothing is committed -> no ledger event;
* the business operation commits -> the ledger event is committed with it and
  can never be lost; the background worker (``worker.py``) anchors it later.

No blockchain call ever happens inside a transaction. Payloads contain only
non-personal business references (batch / carton / shipment / organisation /
facility / driver / truck IDs, units, times). Patient, prescription, referral,
identity and authentication data are never part of a payload – not even hashed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from . import canonical as C

COLLECTION = "ledger_events"

# Event type name -> on-chain uint16 code (docs/SMART_CONTRACT_SPEC.md §3).
EVENT_TYPES: dict[str, int] = {
    "BATCH_CREATED": 1,
    "CARTONS_REGISTERED": 2,
    "DISPATCH_TO_WAREHOUSE": 3,
    "WAREHOUSE_RECEIPT": 4,
    "DRIVER_PICKUP": 5,
    "ARRIVAL": 6,
    "DISTRIBUTOR_RECEIPT": 7,
    "SECOND_LEG_PICKUP": 8,
    "PHARMACY_RECEIPT": 9,
    "QUALITY_HOLD_CREATED": 10,
    "QUALITY_HOLD_DECISION": 11,
    "DISPENSING": 12,
    "BASELINE_CHECKPOINT": 13,
}
EVENT_LABELS = {
    "BATCH_CREATED": "Batch created",
    "CARTONS_REGISTERED": "Cartons registered",
    "DISPATCH_TO_WAREHOUSE": "Dispatched to warehouse",
    "WAREHOUSE_RECEIPT": "Warehouse receipt",
    "DRIVER_PICKUP": "Driver pickup (warehouse → distributor)",
    "ARRIVAL": "Truck arrived",
    "DISTRIBUTOR_RECEIPT": "Distributor receipt",
    "SECOND_LEG_PICKUP": "Driver pickup (distributor → pharmacy)",
    "PHARMACY_RECEIPT": "Pharmacy receipt",
    "QUALITY_HOLD_CREATED": "Quality hold placed",
    "QUALITY_HOLD_DECISION": "Quality-hold decision",
    "DISPENSING": "Medicine dispensed",
    "BASELINE_CHECKPOINT": "Baseline checkpoint (migration)",
    "CARTON_LOSS_DISPOSITION": "Carton recorded as permanently unaccounted for (reconciliation)",
}
# Stage 11: event types of the companion PharmaSentinelReconciliation contract (same chain, own sequence).
# The deployed PharmaSentinelLedger (types 1..13) is unchanged; codes are per contract.
RECON_EVENT_TYPES: dict[str, int] = {"CARTON_LOSS_DISPOSITION": 1}
LEDGER, RECONCILIATION = "ledger", "reconciliation"


def contract_of(event_type: str) -> str:
    return RECONCILIATION if event_type in RECON_EVENT_TYPES else LEDGER
ORIGINS = {"native": 1, "retrospective": 2, "baseline": 3}

# Status values of a ledger event (docs/BLOCKCHAIN_INTEGRITY_RULES.md §4).
PENDING, SUBMITTED, CONFIRMED, RETRY, FAILED, MISMATCH = (
    "pending", "submitted", "confirmed", "retry_required", "failed", "integrity_mismatch")
OPEN_STATUSES = (PENDING, SUBMITTED, RETRY)

# Words that must never appear as keys in a payload (defence in depth, tested).
FORBIDDEN_KEYS = {"patientId", "patientRef", "patientName", "prescriptionId", "prescriptionRef", "referralId",
                  "identityConfirmationId", "fingerprint", "dosageText", "uid", "email", "phone", "displayName",
                  "dispensedBy", "receivedBy", "remarks", "dispensingRef"}

# Set by Ctx users that want to know whether a commit created ledger events (worker wake-up).
_wake_hooks: list = []


def on_new_events(fn) -> None:
    _wake_hooks.append(fn)


def notify_new_events() -> None:
    for fn in list(_wake_hooks):
        try:
            fn()
        except Exception:  # noqa: BLE001 – a wake-up must never break a business response
            pass


def _check_private(value: Any, path: str = "payload") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k in FORBIDDEN_KEYS:
                raise ValueError(f"{path}.{k}: personal / authentication data must never be anchored")
            _check_private(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check_private(v, f"{path}[{i}]")


def build_event(*, event_type: str, event_key: str, operation_time: datetime, payload: dict, entity_type: str,
                entity_id: str, refs: Iterable[str], org_ids: Iterable[str], driver_ids: Iterable[str] = (),
                origin: str = "native", created_at: datetime, audit_event_id: str | None = None,
                carton_ids: Iterable[str] = ()) -> dict:
    if event_type not in EVENT_TYPES and event_type not in RECON_EVENT_TYPES:
        raise ValueError(f"unknown event type {event_type}")
    if origin not in ORIGINS:
        raise ValueError(f"unknown origin {origin}")
    _check_private(payload)
    env = C.envelope(event_type=event_type, event_key=event_key, origin=origin, operation_time=operation_time,
                     payload=payload)
    canon = C.canonical_bytes(env)
    eid = C.event_id(event_key)
    return {
        "id": eid,
        "eventKey": event_key,
        "eventType": event_type,
        "eventTypeCode": EVENT_TYPES.get(event_type) or RECON_EVENT_TYPES[event_type],
        "contract": contract_of(event_type),
        "schemaVersion": C.SCHEMA_VERSION,
        "scheme": C.SCHEME,
        "origin": origin,
        "originCode": ORIGINS[origin],
        "entityType": entity_type,
        "entityId": entity_id,
        "entityRef": C.entity_ref(entity_type, entity_id),
        "refs": C.sorted_ids(refs),
        "cartonIds": C.sorted_ids(carton_ids),
        "organizationIds": C.sorted_ids(org_ids),
        "driverIds": C.sorted_ids(driver_ids),
        "operationTime": operation_time,
        "snapshot": C.normalize(env),           # immutable event snapshot (never rewritten)
        "canonical": canon.decode("utf-8"),     # the exact bytes that were hashed
        "payloadHash": C.keccak_hex(canon),
        "status": PENDING,
        "sequence": None,
        "attempts": 0,
        "lastError": None,
        "nextAttemptAt": created_at,
        "createdAt": created_at,
        "auditEventId": audit_event_id,
        "tx": None,
    }


def put_event(ctx, ev: dict, *, check_existing: bool = False) -> str:
    """Writes the outbox document inside the caller's transaction."""
    if check_existing:
        old = ctx.data.get(COLLECTION, ev["id"])
        if old is not None:
            if old["payloadHash"] != ev["payloadHash"]:
                raise ValueError(f"ledger event {ev['eventKey']} already exists with a different payload – "
                                 "historical snapshots are never rewritten")
            return ev["id"]
    ctx.data.put(COLLECTION, ev["id"], ev)
    created = getattr(ctx, "ledger_created", None)
    if isinstance(created, list):
        created.append(ev["id"])
    return ev["id"]


# ============================================================================ helpers on business records


def _carton(p: dict, units: int | None = None) -> dict:
    return {"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}", "batchId": p["batchId"],
            "units": int(p["remainingUnits"] if units is None else units)}


def _manufacturers(ctx, pkgs: Iterable[dict]) -> list[str]:
    out = set()
    for p in pkgs:
        b = ctx.batch(p.get("batchId"))
        if b and b.get("manufacturerId"):
            out.add(b["manufacturerId"])
    return sorted(out)


def _refs(pkgs: Iterable[dict], *extra: str | None) -> list[str]:
    refs: set[str] = {x for x in extra if x}
    for p in pkgs:
        refs.update({p["id"], p.get("qrId") or f"QR-{p['id']}", p["batchId"]})
    return sorted(refs)


def _new(ctx, **kw) -> str:
    now = ctx.now()
    ev = build_event(created_at=now, **kw)
    return put_event(ctx, ev)


# ============================================================================ the twelve lifecycle events


def record_batch_created(ctx, batch: dict, packages: list[dict], plant_id: str, audit_id: str) -> None:
    t = batch["createdAt"]
    _new(ctx, event_type="BATCH_CREATED", event_key=f"BATCH_CREATED|{batch['id']}", operation_time=t,
         payload={"batchId": batch["id"], "batchNumber": batch["batchNumber"], "productId": batch["productId"],
                  "manufacturerOrgId": batch["manufacturerId"], "plantFacilityId": plant_id,
                  "manufacturedOn": batch.get("manufacturedAt"), "expiresOn": batch.get("expiresAt"),
                  "totalUnits": int(batch["totalUnits"]), "cartonCount": len(packages)},
         entity_type="BATCH", entity_id=batch["id"], refs=[batch["id"], batch["batchNumber"]],
         org_ids=[batch["manufacturerId"]], audit_event_id=audit_id)
    cartons = sorted(packages, key=lambda p: p["id"])
    _new(ctx, event_type="CARTONS_REGISTERED", event_key=f"CARTONS_REGISTERED|{batch['id']}", operation_time=t,
         payload={"batchId": batch["id"], "manufacturerOrgId": batch["manufacturerId"],
                  "cartons": [{"packageId": p["id"], "qrId": p["qrId"], "initialUnits": int(p["initialUnits"]),
                               "ownerOrgId": p["ownerOrgId"], "custodianType": p["custodianType"],
                               "custodianId": p["custodianId"]} for p in cartons],
                  "cartonCount": len(cartons), "totalUnits": sum(int(p["initialUnits"]) for p in cartons)},
         entity_type="BATCH", entity_id=batch["id"], refs=_refs(cartons, batch["id"]),
         org_ids=[batch["manufacturerId"]], audit_event_id=audit_id, carton_ids=[p["id"] for p in cartons])


def record_dispatch(ctx, shipment: dict, pkgs: list[dict], sender_org: str, receiver_org: str, audit_id: str) -> None:
    pkgs = sorted(pkgs, key=lambda p: p["id"])
    _new(ctx, event_type="DISPATCH_TO_WAREHOUSE", event_key=f"DISPATCH_TO_WAREHOUSE|{shipment['id']}",
         operation_time=shipment["dispatchedAt"],
         payload={"shipmentId": shipment["id"], "leg": shipment["leg"], "senderOrgId": sender_org,
                  "receiverOrgId": receiver_org, "sourceFacilityId": shipment["sourceFacilityId"],
                  "destinationFacilityId": shipment["destinationFacilityId"],
                  "cartons": [_carton(p) for p in pkgs], "cartonCount": len(pkgs),
                  "totalUnits": sum(int(p["remainingUnits"]) for p in pkgs),
                  "ownerAfter": sender_org, "custodyAfter": {"type": "shipment", "id": shipment["id"]}},
         entity_type="SHIPMENT", entity_id=shipment["id"], refs=_refs(pkgs, shipment["id"]),
         org_ids=sorted({sender_org, receiver_org, *_manufacturers(ctx, pkgs)}), audit_event_id=audit_id,
         carton_ids=[p["id"] for p in pkgs])


def _receipt_payload(shipment, pkgs_after, missing, receiver_org, facility_id, full, journey_id=None,
                     held=()) -> dict:
    return {"shipmentId": shipment["id"], "leg": shipment["leg"], "journeyId": journey_id,
            "orderId": shipment.get("orderId"), "allocationId": shipment.get("allocationId"),
            "receiverOrgId": receiver_org, "facilityId": facility_id,
            "receiptKind": "full" if full else "partial",
            "receivedCartons": [{**_carton(p), "stateAfter": p["state"]} for p in pkgs_after],
            "receivedCount": len(pkgs_after), "receivedUnits": sum(int(p["remainingUnits"]) for p in pkgs_after),
            "outstandingCartons": sorted(missing), "heldCartons": sorted(held),
            "ownerAfter": receiver_org, "custodyAfter": {"type": "facility", "id": facility_id}}


def record_warehouse_receipt(ctx, shipment: dict, pkgs_after: list[dict], missing: list[str], receiver_org: str,
                             facility_id: str, sender_org: str, audit_id: str) -> None:
    pkgs_after = sorted(pkgs_after, key=lambda p: p["id"])
    _new(ctx, event_type="WAREHOUSE_RECEIPT", event_key=f"WAREHOUSE_RECEIPT|{shipment['id']}|{audit_id}",
         operation_time=ctx.now(),
         payload=_receipt_payload(shipment, pkgs_after, missing, receiver_org, facility_id, not missing),
         entity_type="SHIPMENT", entity_id=shipment["id"], refs=_refs(pkgs_after, shipment["id"]),
         org_ids=sorted({sender_org, receiver_org, *_manufacturers(ctx, pkgs_after)}), audit_event_id=audit_id,
         carton_ids=[p["id"] for p in pkgs_after])


def record_pickup(ctx, shipment: dict, journey: dict, pkgs: list[dict], seller_org: str, buyer_org: str,
                  audit_id: str) -> None:
    pkgs = sorted(pkgs, key=lambda p: p["id"])
    etype = "SECOND_LEG_PICKUP" if shipment["leg"] == "distributor_to_pharmacy" else "DRIVER_PICKUP"
    _new(ctx, event_type=etype, event_key=f"{etype}|{shipment['id']}", operation_time=ctx.now(),
         payload={"shipmentId": shipment["id"], "journeyId": journey["id"], "leg": shipment["leg"],
                  "orderId": shipment.get("orderId"), "allocationId": shipment.get("allocationId"),
                  "driverId": journey["driverId"], "truckId": journey["truckId"],
                  "sourceFacilityId": shipment["sourceFacilityId"],
                  "destinationFacilityId": shipment["destinationFacilityId"],
                  "cartons": [_carton(p) for p in pkgs], "cartonCount": len(pkgs),
                  "ownerAfter": seller_org, "custodyAfter": {"type": "driver", "id": journey["driverId"]}},
         entity_type="SHIPMENT", entity_id=shipment["id"],
         refs=_refs(pkgs, shipment["id"], journey["id"], journey["truckId"]),
         org_ids=sorted({seller_org, buyer_org, *_manufacturers(ctx, pkgs)}), driver_ids=[journey["driverId"]],
         audit_event_id=audit_id, carton_ids=[p["id"] for p in pkgs])


def record_arrival(ctx, journey: dict, shipment: dict, org_ids: list[str]) -> None:
    ids = sorted(shipment.get("packageIds") or [])
    pkgs = [p for p in (ctx.package(i) for i in ids) if p]
    _new(ctx, event_type="ARRIVAL", event_key=f"ARRIVAL|{journey['id']}", operation_time=journey["arrivedAt"],
         payload={"journeyId": journey["id"], "shipmentId": shipment["id"], "leg": shipment["leg"],
                  "driverId": journey["driverId"], "truckId": journey["truckId"],
                  "destinationFacilityId": shipment["destinationFacilityId"], "cartonIds": ids,
                  "cartonCount": len(ids), "simulated": True},
         entity_type="SHIPMENT", entity_id=shipment["id"], refs=_refs(pkgs, shipment["id"], journey["id"]),
         org_ids=sorted({*org_ids, *_manufacturers(ctx, pkgs)}), driver_ids=[journey["driverId"]],
         carton_ids=ids)


def record_delivery_receipt(ctx, shipment: dict, journey: dict, pkgs_after: list[dict], missing: list[str],
                            held: list[str], receiver_org: str, receiver_type: str, facility_id: str,
                            sender_org: str, audit_id: str) -> None:
    pkgs_after = sorted(pkgs_after, key=lambda p: p["id"])
    etype = "PHARMACY_RECEIPT" if receiver_type == "pharmacy" else "DISTRIBUTOR_RECEIPT"
    orgs = sorted({sender_org, receiver_org, *_manufacturers(ctx, pkgs_after)})
    _new(ctx, event_type=etype, event_key=f"{etype}|{shipment['id']}|{audit_id}", operation_time=ctx.now(),
         payload=_receipt_payload(shipment, pkgs_after, missing, receiver_org, facility_id, not missing,
                                  journey["id"], held),
         entity_type="SHIPMENT", entity_id=shipment["id"], refs=_refs(pkgs_after, shipment["id"], journey["id"]),
         org_ids=orgs, driver_ids=[journey["driverId"]], audit_event_id=audit_id,
         carton_ids=[p["id"] for p in pkgs_after])
    if held:
        hp = [p for p in pkgs_after if p["id"] in set(held)]
        kinds = sorted({p.get("holdKind") or "unspecified" for p in hp})
        _new(ctx, event_type="QUALITY_HOLD_CREATED", event_key=f"QUALITY_HOLD_CREATED|{shipment['id']}|{audit_id}",
             operation_time=ctx.now(),
             payload={"shipmentId": shipment["id"], "journeyId": journey["id"], "facilityId": facility_id,
                      "ownerOrgId": receiver_org, "holdKinds": kinds,
                      "cartons": [{"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}",
                                   "batchId": p["batchId"], "holdKind": p.get("holdKind"),
                                   "alertIds": sorted(p.get("holdAlertIds") or [])} for p in hp],
                      "policy": "demo_quality_hold_v1", "official": False},
             entity_type="SHIPMENT", entity_id=shipment["id"], refs=_refs(hp, shipment["id"]),
             org_ids=orgs, audit_event_id=audit_id, carton_ids=[p["id"] for p in hp])


def record_hold_decision(ctx, pkg_after: dict, decision: str, audit_id: str) -> str:
    n = len(pkg_after.get("holdHistory") or [])
    return _new(ctx, event_type="QUALITY_HOLD_DECISION", event_key=f"QUALITY_HOLD_DECISION|{pkg_after['id']}|{audit_id}",
         operation_time=ctx.now(),
         payload={"packageId": pkg_after["id"], "qrId": pkg_after.get("qrId") or f"QR-{pkg_after['id']}",
                  "batchId": pkg_after["batchId"], "decision": decision, "decisionNumber": n,
                  "decidedByRole": "regulator", "policy": "demo_quality_hold_v1", "official": False,
                  "stateAfter": pkg_after["state"], "heldAfter": pkg_after["state"] == "held",
                  "ownerOrgId": pkg_after["ownerOrgId"]},
         entity_type="CARTON", entity_id=pkg_after["id"], refs=_refs([pkg_after]),
         org_ids=sorted({pkg_after["ownerOrgId"], *_manufacturers(ctx, [pkg_after])}), audit_event_id=audit_id,
         carton_ids=[pkg_after["id"]])


def record_regulatory_hold(ctx, case_id: str, pkgs_after: list[dict], decision_id: str, audit_id: str) -> str:
    """Stage 10: an authorised DEMO quality hold recorded by the regulator in an investigation. Reuses the
    existing QUALITY_HOLD_CREATED type (10) – the deployed contract is not changed. Only non-personal references:
    case / decision IDs and cartons; never case notes or clarification text."""
    hp = sorted(pkgs_after, key=lambda p: p["id"])
    return _new(ctx, event_type="QUALITY_HOLD_CREATED", event_key=f"QUALITY_HOLD_CREATED|{case_id}|{decision_id}",
                operation_time=ctx.now(),
                payload={"caseId": case_id, "decisionId": decision_id, "holdKinds": ["regulatory_review"],
                         "cartons": [{"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}",
                                      "batchId": p["batchId"], "holdKind": "regulatory_review",
                                      "facilityId": p.get("custodianId"), "ownerOrgId": p["ownerOrgId"]} for p in hp],
                         "policy": "demo-intervention-1.0", "official": False},
                entity_type="CASE", entity_id=case_id, refs=_refs(hp, case_id),
                org_ids=sorted({p["ownerOrgId"] for p in hp} | set(_manufacturers(ctx, hp))), audit_event_id=audit_id,
                carton_ids=[p["id"] for p in hp])


def record_dispensing(ctx, rec: dict, pkg_before: dict, pkg_after: dict, facility_id: str, audit_id: str) -> None:
    """Only non-personal fields: no patient / prescription / referral / identity / dispensingRef values."""
    disp_before = int(pkg_before.get("dispensedUnits") or (pkg_before["initialUnits"] - pkg_before["remainingUnits"]))
    _new(ctx, event_type="DISPENSING", event_key=f"DISPENSING|{rec['id']}", operation_time=rec["dispensedAt"],
         payload={"dispensingId": rec["id"], "pharmacyOrgId": rec["pharmacyOrgId"], "facilityId": facility_id,
                  "packageId": pkg_after["id"], "qrId": pkg_after.get("qrId") or f"QR-{pkg_after['id']}",
                  "batchId": rec["batchId"], "productId": rec["productId"], "units": int(rec["units"]),
                  "cartonInitialUnits": int(pkg_after["initialUnits"]),
                  "cartonUnitsBefore": int(pkg_before["remainingUnits"]),
                  "cartonUnitsAfter": int(pkg_after["remainingUnits"]),
                  "cartonDispensedBefore": disp_before, "cartonDispensedAfter": int(pkg_after["dispensedUnits"]),
                  "cartonStateAfter": pkg_after["state"], "identityMode": "simulated"},
         entity_type="CARTON", entity_id=pkg_after["id"], refs=_refs([pkg_after], rec["id"]),
         org_ids=sorted({rec["pharmacyOrgId"], *_manufacturers(ctx, [pkg_after])}), audit_event_id=audit_id,
         carton_ids=[pkg_after["id"]])


def record_loss_disposition(ctx, case_id: str, decision_id: str, before: dict, after: dict, shipment: dict,
                            audit_id: str) -> str:
    """Stage 11: an authorised demo regulator recorded an outstanding carton as permanently unaccounted for.
    Anchored on the companion PharmaSentinelReconciliation contract (type 1). Only non-personal references and
    quantities – never the reason text, case notes or clarification answers."""
    return _new(ctx, event_type="CARTON_LOSS_DISPOSITION",
                event_key=f"CARTON_LOSS_DISPOSITION|{before['id']}|{decision_id}", operation_time=ctx.now(),
                payload={"caseId": case_id, "decisionId": decision_id, "packageId": before["id"],
                         "qrId": before.get("qrId") or f"QR-{before['id']}", "batchId": before["batchId"],
                         "shipmentId": shipment["id"], "unitsBefore": int(before["remainingUnits"]),
                         "writtenOffUnits": int(after["writtenOffUnits"]), "remainingAfter": int(after["remainingUnits"]),
                         "initialUnits": int(before["initialUnits"]),
                         "lastKnownCustody": {"type": before.get("custodianType"), "id": before.get("custodianId")},
                         "lastKnownOwnerOrgId": before.get("ownerOrgId"), "policy": "demo-loss-disposition-1.0",
                         "official": False},
                entity_type="PACKAGE", entity_id=before["id"],
                refs=_refs([before], shipment["id"], shipment.get("journeyId"), case_id),
                org_ids=sorted({x for x in (before.get("ownerOrgId"), *(_manufacturers(ctx, [before]))) if x}),
                driver_ids=[shipment["driverId"]] if shipment.get("driverId") else [], audit_event_id=audit_id,
                carton_ids=[before["id"]])
