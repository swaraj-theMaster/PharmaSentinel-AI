"""Operational feature inputs from Firestore (Stage 9, Module J) – the same canonical inputs the generator builds.

Bounded reads only (one shipment, its journey + device, its scan events; one buyer's orders; one pharmacy's
records). Information that the application has not recorded stays missing (None) – e.g. journeys from before
Stage 9 have no sensor summary, so their sensor features are "unavailable", never 0.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from google.cloud.firestore_v1.base_query import FieldFilter

DEFAULT_SPEED_KPH = 40.0          # fallback only; app.sim.motion.DEFAULT_SPEED is used


def _get(db, col, doc_id):
    if not doc_id:
        return None
    s = db.collection(col).document(doc_id).get()
    return s.to_dict() if s.exists else None


def _where(db, col, field, op, value, limit=500):
    return [s.to_dict() | {"_id": s.id} for s in
            db.collection(col).where(filter=FieldFilter(field, op, value)).limit(limit).stream()]


def shipment_inputs(db, shipment_id: str) -> tuple[dict, dict]:
    """(inputs, context). Assessed at the FIRST receipt of a truck shipment."""
    s = _get(db, "shipments", shipment_id)
    if not s or not s.get("journeyId"):
        raise LookupError("Only received truck shipments (with a journey) are assessed.")
    j = _get(db, "journeys", s["journeyId"]) or {}
    sim = j.get("sim") or {}
    dev = _get(db, "iot_devices", f"DEV-{s['journeyId']}") or {}
    from app.sim import motion

    speed = getattr(motion, "DEFAULT_SPEED", DEFAULT_SPEED_KPH)
    dist = sim.get("plannedDistanceKm") or (j.get("route") or {}).get("distanceKm")
    expected = dist / speed * 3600.0 if dist else None
    scans = _where(db, "scan_events", "shipmentId", "==", shipment_id)
    attempts = len(scans) if scans else None
    rejected = sum(1 for e in scans if e.get("outcome") not in ("accepted",)) if scans else None
    ids = s.get("packageIds") or []
    received = s.get("receivedPackageIds") or []
    cold = None
    pk = _get(db, "packages", ids[0]) if ids else None
    if pk:
        b = _get(db, "batches", pk.get("batchId")) or {}
        prod = _get(db, "products", b.get("productId")) or {}
        spid = (b.get("productSpec") or {}).get("storageProfileId") or prod.get("storageProfileId")  # Stage 11
        if spid:
            cold = spid == "SP-COLD"
    inputs = {"cartons": len(ids), "missingAtFirstReceipt": max(0, len(ids) - len(received)) if received else None,
              "scanAttempts": attempts, "scanRejected": rejected, "expectedSec": expected,
              "actualSec": sim.get("simElapsedSec"), "deviationEpisodes": sim.get("deviationEpisode"),
              "coldChain": cold, "sensor": dev.get("sensorSummary")}
    fac = _get(db, "facilities", s.get("destinationFacilityId")) or {}
    src = _get(db, "facilities", s.get("sourceFacilityId")) or {}
    ctx = {"entityType": "shipment", "entityId": shipment_id, "organizationIds":
           sorted({x for x in (fac.get("organizationId"), src.get("organizationId")) if x}),
           "driverIds": [s["driverId"]] if s.get("driverId") else [],
           "refs": [shipment_id, s["journeyId"], *ids],
           "notes": ([] if dev.get("sensorSummary") else
                     ["No sensor summary recorded for this journey (created before Stage 9 or no readings) – sensor "
                      "features are unavailable."])}
    return inputs, ctx


def order_inputs(db, order_id: str) -> tuple[dict, dict]:
    o = _get(db, "orders", order_id)
    if not o:
        raise LookupError("Order not found.")
    buyer = o["buyerOrgId"]
    at = o.get("requestedAt") or datetime.now(timezone.utc)
    items = _where(db, "order_items", "orderId", "==", order_id, 50)
    units = sum(int(i.get("requestedUnits") or 0) for i in items)
    hist = []
    for x in _where(db, "orders", "buyerOrgId", "==", buyer, 500):
        if x["_id"] == order_id or not x.get("requestedAt") or x["requestedAt"] >= at:
            continue
        u = sum(int(i.get("requestedUnits") or 0) for i in _where(db, "order_items", "orderId", "==", x["_id"], 50))
        hist.append((x["requestedAt"], u))
    org = _get(db, "organizations", buyer) or {}
    outflow = None
    if org.get("type") == "pharmacy":
        rows = _where(db, "dispensing", "pharmacyOrgId", "==", buyer, 2000)
        outflow = sum(int(d.get("units") or 0) for d in rows
                      if d.get("dispensedAt") and at - timedelta(days=30) <= d["dispensedAt"] < at) or None
    inputs = {"units": units, "items": len(items) or 1, "buyerType": org.get("type"), "at": at, "history": hist,
              "buyerOutflow30d": outflow}
    ctx = {"entityType": "order", "entityId": order_id, "organizationIds": sorted({buyer, o.get("sellerOrgId")} - {None}),
           "driverIds": [], "refs": [order_id], "notes": [] if len(hist) >= 3 else
           [f"The buyer has only {len(hist)} earlier order(s); the relative-volume feature needs 3."]}
    return inputs, ctx


def pharmacy_week_inputs(db, pharmacy_org: str, at: datetime | None = None) -> tuple[dict, dict]:
    at = at or datetime.now(timezone.utc)
    disp = [(d["dispensedAt"], int(d.get("units") or 0)) for d in _where(db, "dispensing", "pharmacyOrgId", "==",
                                                                       pharmacy_org, 3000) if d.get("dispensedAt")]
    fac = [f["_id"] for f in _where(db, "facilities", "organizationId", "==", pharmacy_org, 20)]
    received = []
    for s in (_where(db, "shipments", "destinationFacilityId", "in", fac, 500) if fac else []):
        if s.get("receivedAt"):
            units = 0
            for pid in s.get("receivedPackageIds") or []:
                p = _get(db, "packages", pid) or {}
                units += int(p.get("initialUnits") or 0)
            received.append((s["receivedAt"], units))
    pk = _where(db, "packages", "ownerOrgId", "==", pharmacy_org, 2000)
    held = [p for p in pk if p.get("custodianType") == "facility" and p.get("custodianId") in fac
            and int(p.get("remainingUnits") or 0) > 0]
    incons = [p for p in pk if p.get("dispensedUnits") is not None and
              int(p["initialUnits"]) != int(p["remainingUnits"]) + int(p["dispensedUnits"])]
    alerts = _where(db, "alerts", "organizationIds", "array_contains", pharmacy_org, 500)
    blocked = sum(1 for a in alerts if a.get("category") == "prescription" and a.get("raisedAt")
                  and at - timedelta(days=7) < a["raisedAt"] <= at)
    holds = sum(1 for p in pk if p.get("heldAt") and at - timedelta(days=28) < p["heldAt"] <= at)
    inputs = {"at": at, "dispensing": disp, "received": received, "blocked7d": blocked,
              "cartonsHeld": len(held) or None, "cartonsInconsistent": len(incons), "holds28d": holds}
    ctx = {"entityType": "pharmacy_week", "entityId": f"{pharmacy_org}@{at.date().isoformat()}",
           "organizationIds": [pharmacy_org], "driverIds": [], "refs": [pharmacy_org],
           "notes": ["Non-personal dispensing statistics only (units, counts, times) – no patient or prescription data."]}
    return inputs, ctx


BUILDERS = {"shipment": shipment_inputs, "order": order_inputs, "pharmacy_week": pharmacy_week_inputs}
