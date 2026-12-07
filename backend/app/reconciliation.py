"""Stage 11 (Modules J–M): conservative ACADEMIC permanent-loss disposition for unresolved missing cartons.

Default behaviour is unchanged: a carton missing after a partial receipt stays recorded with the driver, the truck
stays assigned and the allocation stays open until the carton is received. This module adds ONE separate,
authorised resolution: inside an investigation case, the demo regulator may record that specific outstanding
cartons are permanently unaccounted for. That is an accounting disposition in fictional data – never a claim
about where a real medicine is or that it was destroyed.

Policy: docs/INVENTORY_RECONCILIATION_POLICY.md. Everything below runs inside the caller's single Firestore
transaction (``investigations.record_decision``):

* preconditions: active case that links the shipment; a driver delivery with existing partial-receipt evidence
  (``partially_received`` with at least one received carton); every carton named explicitly, still outstanding,
  still ``in_transit`` with THIS shipment's driver; clarification history in the case OR a documented reason why
  clarification is unavailable; reason ≥ 10 characters; confirmation (checked by the caller);
* effects: carton -> ``written_off`` (remainingUnits 0, ``writtenOffUnits`` = the units it carried, original units
  unchanged, last known owner / custody kept, ``lossDisposition`` record); shipment keeps its manifest, received
  list and scans and gains ``writtenOffPackageIds``; only when NO cargo obligation is left does the shipment become
  ``received_with_loss``, the allocation complete, the journey complete and the truck become free (the driver's own
  duty switch and licence checks are untouched); reservation / order outcomes record the loss honestly
  (``completed_with_loss``, never plain ``completed``);
* evidence: one CARTON_LOSS_DISPOSITION outbox event per carton for the companion PharmaSentinelReconciliation
  contract (pending until the worker confirms it on Besu), an audit event and a case timeline entry.

Late recovery (Module M): ordinary receipt scanning refuses a written-off carton (``loss_disposition_exists``);
a recovery workflow is NOT implemented – it needs a separate regulator review (documented limitation).
"""
from __future__ import annotations

from .errors import ApiError

POLICY = "demo-loss-disposition-1.0"
MIN_EXPLANATION = 10


def _clarification_basis(ctx, case: dict, shipment: dict, req: dict) -> dict:
    clar = [r for r in ctx.data.where("clarification_requests", "caseId", "==", case["id"])]
    involved = {shipment.get("driverId")} | {(ctx.facility(shipment.get(k)) or {}).get("organizationId")
                                             for k in ("sourceFacilityId", "destinationFacilityId")}
    relevant = [r for r in clar if r.get("recipientId") in involved]
    if relevant:
        return {"basis": "clarification_history",
                "clarificationIds": sorted(r["id"] for r in relevant),
                "clarificationStatuses": {r["id"]: r.get("status") for r in relevant}}
    why = " ".join(str(req.get("clarificationUnavailableReason") or "").split())
    if len(why) < MIN_EXPLANATION:
        raise ApiError("clarification_required",
                       "Request a clarification from the driver or an organisation of this shipment first, or "
                       "explain why clarification is not available (at least 10 characters).",
                       {"clarificationUnavailableReason": "Required when the case has no clarification request."})
    return {"basis": "documented_unavailability", "explanation": why[:500]}


def record_permanent_loss(ctx, case: dict, req: dict, decision_id: str, reason: str) -> dict:
    from . import delivery as DV
    from . import domain as D
    from .chain import events as L
    from .operations import outstanding

    sid = str(req.get("shipmentId") or "").strip().upper()
    if not sid or sid not in set(case.get("shipmentIds") or []):
        raise ApiError("validation_failed", "Choose a shipment that is linked to this case.", {"shipmentId": "?"})
    s = ctx.get("shipments", sid)
    if s is None:
        raise ApiError("not_found", f"Shipment {sid} not found.")
    if s.get("leg") not in DV.DRIVER_LEGS:
        raise ApiError("not_eligible", "Only cartons of a driver delivery can get a loss disposition.")
    received = list(s.get("receivedPackageIds") or [])
    named = [str(x).strip().upper() for x in (req.get("packageIds") or [])]
    done_before = set(s.get("writtenOffPackageIds") or []) & set(named)
    if done_before:
        raise ApiError("already_written_off", f"{', '.join(sorted(done_before))} already has a loss disposition – "
                                              "it is never written off twice.")
    if s.get("status") != "partially_received" or not received:
        raise ApiError("not_eligible", f"{sid} has no partial-receipt evidence (status '{s.get('status')}'). A loss "
                                       "disposition is only possible after a confirmed partial receipt.")
    open_ids = outstanding(s)
    pids = [str(x).strip().upper() for x in (req.get("packageIds") or []) if str(x).strip()]
    if not pids:
        raise ApiError("validation_failed", "Name the outstanding carton(s) explicitly.", {"packageIds": "Required."})
    if len(set(pids)) != len(pids):
        raise ApiError("validation_failed", "A carton is listed twice.", {"packageIds": "Duplicate."})
    already = set(s.get("writtenOffPackageIds") or [])
    for pid in pids:
        if pid in already:
            raise ApiError("already_written_off", f"{pid} already has a loss disposition – it is never written off "
                                                  "twice.")
        if pid in received:
            raise ApiError("already_received", f"{pid} was received – received stock cannot be written off here.")
        if pid not in open_ids:
            raise ApiError("not_outstanding", f"{pid} is not an outstanding carton of {sid}.")
    pkgs = ctx.data.get_many("packages", pids)
    for pid in pids:
        p = pkgs.get(pid)
        if p is None:
            raise ApiError("not_found", f"Carton {pid} not found.")
        if p.get("state") != "in_transit" or p.get("custodianType") != "driver" or \
                p.get("custodianId") != s.get("driverId"):
            raise ApiError("custody_mismatch", f"{pid} is not recorded as in transit with driver {s.get('driverId')} "
                                               f"(state '{p.get('state')}'). Nothing was changed.")
        if int(p.get("dispensedUnits") or 0) or int(p["remainingUnits"]) <= 0 or \
                int(p.get("writtenOffUnits") or 0):
            raise ApiError("not_eligible", f"{pid} has no undisposed units left.")
    basis = _clarification_basis(ctx, case, s, req)
    now = ctx.now()
    v = ctx.actor
    src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
    orgs = sorted({x for x in ((src or {}).get("organizationId"), (dst or {}).get("organizationId")) if x})
    units_total = sum(int(pkgs[p]["remainingUnits"]) for p in pids)
    audit = ctx.event(v, f"Authorised demo LOSS DISPOSITION – case {case['id']}, decision {decision_id}: "
                         f"{D.plural(len(pids), 'carton')} of {sid} ({D.format_count(units_total)} units) recorded as "
                         f"permanently unaccounted for: {', '.join(pids)} – {reason} (accounting disposition in "
                         "fictional data, not a physical finding)", "shipment", sid, org_ids=orgs,
                      driver_ids=[s["driverId"]])
    ledger_ids, batch_ids = [], []
    for pid in pids:
        p = pkgs[pid]
        units = int(p["remainingUnits"])
        disp = {"caseId": case["id"], "decisionId": decision_id, "shipmentId": sid, "at": now, "by": v.uid,
                "units": units, "reason": reason, "policy": POLICY, "official": False,
                "lastKnownCustody": {"type": p.get("custodianType"), "id": p.get("custodianId")},
                "lastKnownOwnerOrgId": p.get("ownerOrgId"), "clarification": basis}
        after = {**p, "state": "written_off", "remainingUnits": 0, "writtenOffUnits": units,
                 "writtenOffAt": now, "lossDisposition": disp, "stateBeforeDisposition": p.get("state")}
        ctx.put("packages", after)
        item = ctx.data.get("shipment_items", f"{sid}_{pid}")
        if item is not None:
            ctx.data.put("shipment_items", f"{sid}_{pid}", {**item, "status": "written_off", "writtenOffAt": now})
        ledger_ids.append(L.record_loss_disposition(ctx, case["id"], decision_id, p, after, s, audit))
        if p["batchId"] not in batch_ids:
            batch_ids.append(p["batchId"])
    written = sorted(already | set(pids))
    remaining_obligation = [x for x in open_ids if x not in set(pids)]
    s_upd = {**s, "writtenOffPackageIds": written, "lossRecordedAt": now, "lossCaseId": case["id"]}
    resolved = not remaining_obligation
    journey_completed, truck_released, j_upd = False, False, None
    order_status = None
    if resolved:
        s_upd["status"] = "received_with_loss"
        s_upd["resolvedAt"] = now
        a = ctx.get("allocations", s.get("allocationId"))
        if a is not None:
            ctx.put("allocations", {**a, "status": "completed", "completedAt": now, "lossRecorded": True,
                                    "writtenOffPackageIds": written})
        j = ctx.get("journeys", s.get("journeyId")) if s.get("journeyId") else None
        if j is not None and j.get("status") != "completed":
            j_upd = {**j, "status": "completed", "completedAt": now, "trackingActive": False, "speedKph": 0.0,
                     "sequence": int(j.get("sequence") or 0) + 1, "updatedAt": now,
                     "completedBy": "loss_disposition", "lossDecisionId": decision_id}
            ctx.put("journeys", j_upd)
            dev = ctx.data.get("iot_devices", f"DEV-{j['id']}")
            if dev is not None:
                ctx.data.put("iot_devices", f"DEV-{j['id']}", {**dev, "archived": True, "archivedAt": now})
            journey_completed = True
        truck = ctx.truck(s.get("truckId")) if s.get("truckId") else None
        if truck is not None and truck.get("activeShipmentId") == sid:
            # Releases only this job: the driver's own on-duty switch and document eligibility stay as they are.
            ctx.put("trucks", {**truck, "available": True, "activeShipmentId": None})
            truck_released = True
    ctx.put("shipments", s_upd)
    order = ctx.order(s.get("orderId")) if s.get("orderId") else None
    if order is not None:
        rsv = ctx.get("reservations", order.get("reservationId"))
        if rsv is not None:
            lost = sorted(set(rsv.get("writtenOffPackageIds") or []) | set(pids))
            consumed = set(rsv.get("consumedPackageIds") or [])
            done = set(rsv["packageIds"]) <= (consumed | set(lost))
            ctx.put("reservations", {**rsv, "writtenOffPackageIds": lost,
                                     **({"status": "consumed", "consumedAt": now} if done else {})})
        items = ctx.order_items(order["id"])
        if items:
            it = items[0]
            ctx.put("order_items", {**it, "writtenOffUnits": int(it.get("writtenOffUnits") or 0) + units_total})
        rsv2 = ctx.get("reservations", order.get("reservationId"))
        requests = ctx.data.where("transport_requests", "orderId", "==", order["id"])
        done = bool(rsv2) and rsv2.get("status") == "consumed" and all(r["remainingCartons"] == 0 for r in requests)
        order_status = "completed_with_loss" if done else order.get("status")
        ctx.put("orders", {**order, "status": order_status, "lossUnits": int(order.get("lossUnits") or 0) + units_total,
                           **({"completedAt": now} if done else {})})
    for bid in batch_ids:
        DV.refresh_batch(ctx, bid)
    effects = [f"{D.plural(len(pids), 'carton')} ({D.format_count(units_total)} units) of {sid} recorded as "
               "permanently unaccounted for (accounting disposition in fictional data; original quantities, manifest "
               "and scans unchanged; not a receipt)."]
    if resolved:
        effects.append(f"No cargo obligation of {sid} is left: shipment received with a recorded loss"
                       + ("; journey completed" if journey_completed else "")
                       + ("; truck released (the driver's duty status is unchanged)." if truck_released else "."))
    else:
        effects.append(f"Still outstanding: {', '.join(remaining_obligation)} – the truck stays assigned.")
    for org in orgs:
        ctx.notify_org(org, f"Regulator decision {decision_id} (academic demo): {D.plural(len(pids), 'carton')} of "
                            f"{sid} recorded as permanently unaccounted for.", DV.org_route(ctx, org, "shipments"))
    ctx.notify_driver(s["driverId"], f"Regulator decision {decision_id} (academic demo): {', '.join(pids)} of {sid} "
                                     "recorded as unaccounted for." + (" Your truck is free for the next job."
                                                                         if truck_released else ""), "/driver/history")
    return {"effects": effects, "ledgerIds": ledger_ids, "packageIds": pids, "communicated": orgs,
            "reconciliation": {"shipmentId": sid, "writtenOffPackageIds": pids, "writtenOffUnits": units_total,
                               "obligationsLeft": remaining_obligation, "shipmentStatus": s_upd.get("status"),
                               "journeyId": s.get("journeyId"), "journeyCompleted": journey_completed,
                               "journey": j_upd, "truckReleased": truck_released, "orderStatus": order_status,
                               "clarificationBasis": basis["basis"]}}
