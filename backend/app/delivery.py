"""Stage 7 – destination receipt of driver shipments (warehouse → distributor and
distributor → pharmacy), delivery confirmation, minimal quality hold.

Rules: ``docs/DISTRIBUTION_AND_DISPENSING_RULES.md``; contract §14.

* One generic implementation for both driver legs (the leg decides who receives).
* Receipt scan sessions ``scan_sessions/delivery__{shipmentId}`` (``purpose: "delivery"``)
  are separate from pickup sessions (``pickup__…``) and from the Stage 2 warehouse
  receipt sessions (``{shipmentId}``); a scan only ever counts for its own session.
* Scanning never changes custody, ownership or inventory. Only ``confirm_delivery``
  does, in ONE Firestore transaction (with persistent idempotency).
* Partial receipt transfers only the scanned cartons; the others stay with the driver,
  the truck stays busy, the order keeps its open obligations.
"""

from __future__ import annotations

from . import domain as D
from .documents import raise_alert
from .errors import ApiError
from .operations import Ctx, once, outstanding, refresh_batch, shipment_item
from .pickup import _resolve, can_view
from .records import project

DRIVER_LEGS = ("warehouse_to_distributor", "distributor_to_pharmacy")
RECEIVER_ROLE = {"warehouse_to_distributor": "distributor", "distributor_to_pharmacy": "pharmacy"}
RECEIVABLE = ("awaiting_receipt", "partially_received")
DISCREPANCY_KINDS = {
    "missing": "Missing carton(s)",
    "damaged": "Damaged carton(s)",
    "incorrect": "Incorrect carton(s)",
    "quantity": "Quantity discrepancy",
    "tampering": "Suspected tampering / quality concern",
}
HOLD_KINDS = ("damaged", "tampering")  # reported cartons go to the simulated quality hold
OUTCOME_MESSAGES = {
    "batch_code": "That is a BATCH code. Scan the QR code of each individual carton.",
    "unknown_code": "Not a known carton code. Check the label and try again.",
}


def session_id(shipment_id: str) -> str:
    return f"delivery__{shipment_id}"


def org_route(ctx: Ctx, org_id: str | None, page: str) -> str:
    return f"/{(ctx.org(org_id) or {}).get('type', 'regulator')}/{page}"


# ===================================================================== lookups


def _shipment(ctx: Ctx, shipment_id: str) -> dict | None:
    s = ctx.shipment(str(shipment_id or "").strip().upper())
    if s is None or not can_view(ctx, s):
        return None
    return s


def journey_of(ctx: Ctx, s: dict) -> dict | None:
    j = ctx.get("journeys", s.get("journeyId")) if s.get("journeyId") else None
    if j is None:
        found = sorted(ctx.data.where("journeys", "shipmentId", "==", s["id"]), key=lambda x: x["id"])
        j = found[0] if found else None
    return j


def is_receiver(ctx: Ctx, s: dict) -> bool:
    v = ctx.actor
    if s.get("leg") not in DRIVER_LEGS or v.role != RECEIVER_ROLE[s["leg"]]:
        return False
    return s["destinationFacilityId"] in {f["id"] for f in ctx.facilities_of(v.organizationId)}


def receive_blockers(ctx: Ctx, s: dict, j: dict | None) -> list[tuple[str, str]]:
    """(error code, message) for every failed precondition – empty = receivable."""
    out: list[tuple[str, str]] = []
    if s.get("leg") not in DRIVER_LEGS:
        out.append(("not_receivable", "This shipment is not a driver delivery."))
        return out
    if s["status"] == "received":
        out.append(("already_received", "This delivery was already fully received. Stock was credited once."))
        return out
    if s["status"] == "received_with_loss":   # Stage 11
        out.append(("already_resolved", "This delivery is closed: every carton was received or has an authorised "
                                        "loss disposition. A carton that appears later needs regulator review."))
        return out
    if s["status"] not in RECEIVABLE:
        out.append(("not_arrived", f'The shipment is "{D.SHIPMENT_LABELS.get(s["status"], s["status"])}". '
                                   "Receipt is possible only after the truck has arrived."))
    if j is None or not j.get("simulated"):
        out.append(("not_receivable", "This shipment has no simulated journey. Older illustrative journeys "
                                      "cannot become operational deliveries."))
    elif j.get("status") != "arrived":
        out.append(("not_arrived", f'The truck is "{j.get("status")}", not arrived. Wait until it reaches you.'))
    elif ctx.data.get("unique_keys", f"arrival__{j['id']}") is None:
        out.append(("not_arrived", "No arrival was recorded for this journey."))
    a = ctx.get("allocations", s.get("allocationId"))
    if a is None or a.get("status") != "active" or a.get("driverId") != s.get("driverId") \
            or not set(s["packageIds"]) <= set(a.get("packageIds") or []):
        out.append(("allocation_inconsistent", "The truck allocation does not match this shipment."))
    return out


def receivable(ctx: Ctx, shipment_id: str) -> tuple[dict, dict]:
    """(shipment, journey) for the authorised receiver – raises the first failed precondition."""
    v = ctx.actor
    s = _shipment(ctx, shipment_id)
    if s is None:
        raise ApiError("not_found", "Shipment not found.")
    if not is_receiver(ctx, s):
        raise ApiError("forbidden", "Only the receiving organisation of this delivery can receive it."
                       if not v.is_regulator else "The regulator can view receipts but not confirm them.")
    j = journey_of(ctx, s)
    blockers = receive_blockers(ctx, s, j)
    if blockers:
        raise ApiError(*blockers[0])
    return s, j


def carton_issue(ctx: Ctx, s: dict, p: dict | None) -> str | None:
    """Why an outstanding manifest carton cannot be received now (None = receivable)."""
    if p is None:
        return "The carton record is missing."
    if p.get("custodianType") != "driver" or p.get("custodianId") != s.get("driverId"):
        return "It is not recorded on this truck any more."
    if p.get("state") == "written_off":
        return "It has a recorded loss disposition – regulator review is required."
    if p.get("state") != "in_transit":
        return f"It is {p.get('state')}, not in transit."
    return None


def _session(ctx: Ctx, s: dict) -> dict:
    return ctx.data.get("scan_sessions", session_id(s["id"])) or {
        "id": session_id(s["id"]), "purpose": "delivery", "shipmentId": s["id"],
        "facilityId": s["destinationFacilityId"], "sessionId": None, "scannedPackageIds": [], "discrepancies": []}


def storage_concerns(ctx: Ctx, j: dict | None) -> list[dict]:
    """Unresolved storage excursion alerts of this journey's truck sensor (quality-hold policy)."""
    if j is None:
        return []
    out = [a for a in ctx.data.where("alerts", "entityId", "==", f"DEV-{j['id']}")
           if a.get("category") == "storage" and a.get("status") != "resolved"]
    return sorted(out, key=lambda a: a["id"])


def transport_alerts(ctx: Ctx, s: dict, j: dict | None) -> list[dict]:
    ids = {s["id"], f"DEV-{j['id']}" if j else "-", j["id"] if j else "-"}
    out = [a for a in ctx.data.all("alerts") if a.get("entityId") in ids or (j and a.get("journeyId") == j["id"])]
    return [project("alerts", a) for a in sorted(out, key=lambda a: a["id"])]


# ===================================================================== view


def delivery_view(ctx: Ctx, shipment_id: str) -> dict | None:
    v = ctx.actor
    s = _shipment(ctx, shipment_id)
    if s is None or s.get("leg") not in DRIVER_LEGS:
        return None
    j = journey_of(ctx, s)
    receiver = is_receiver(ctx, s)
    blockers = receive_blockers(ctx, s, j)
    sess = _session(ctx, s)
    scanned = set(sess.get("scannedPackageIds") or [])
    received = set(s.get("receivedPackageIds") or [])
    manifest, units = [], 0
    for pid in s["packageIds"]:
        p = ctx.package(pid)
        b = ctx.batch((p or {}).get("batchId"))
        prod = ctx.product((b or {}).get("productId"))
        units += (p or {}).get("initialUnits", 0)
        state = "received" if pid in received else ("scanned" if pid in scanned else "expected")
        manifest.append({"package": project("packages", p), "batch": project("batches", b),
                         "productName": (prod or {}).get("name"), "status": state,
                         "issue": None if pid in received else carton_issue(ctx, s, p)})
    attempts = []
    if sess.get("sessionId"):
        events = sorted(ctx.data.where("scan_events", "sessionId", "==", sess["sessionId"]), key=lambda e: e["id"])
        attempts = [{k: e.get(k) for k in ("code", "outcome", "message", "at", "packageId")} for e in events]
    evs = sorted(ctx.data.where("journey_events", "journeyId", "==", j["id"]), key=lambda x: x["id"]) if j else []
    concerns = storage_concerns(ctx, j)
    out_ids = outstanding(s)
    reason = None
    if v.is_regulator:
        reason = "The regulator can view receipts but not confirm them."
    elif not receiver:
        reason = "Only the receiving organisation confirms this delivery. You can follow it read-only."
    elif blockers:
        reason = blockers[0][1]
    return {
        "shipment": project("shipments", s),
        "orderId": s.get("orderId"),
        "allocation": project("allocations", ctx.get("allocations", s.get("allocationId"))),
        "journey": project("journeys", j),
        "driver": project("drivers", ctx.driver(s.get("driverId"))),
        "truck": project("trucks", ctx.truck(s.get("truckId"))),
        "source": project("facilities", ctx.facility(s["sourceFacilityId"])),
        "destination": project("facilities", ctx.facility(s["destinationFacilityId"])),
        "arrivedAt": (j or {}).get("arrivedAt") or s.get("arrivedAt"),
        "manifest": manifest,
        "expectedCartons": len(s["packageIds"]),
        "expectedUnits": units,
        "receivedCount": len(received),
        "scannedCount": len([pid for pid in out_ids if pid in scanned]),
        "remainingCount": len([pid for pid in out_ids if pid not in scanned]),
        "rejectedCount": len([x for x in attempts if x["outcome"] != "accepted"]),
        "attempts": attempts,
        "discrepancies": list(sess.get("discrepancies") or []),
        "journeyEvents": [{k: x.get(k) for k in ("id", "kind", "message", "at")} for x in evs[-30:]],
        "alerts": transport_alerts(ctx, s, j),
        "qualityHoldExpected": bool(concerns),
        "qualityNote": (f"{len(concerns)} unresolved storage excursion alert(s) on this truck's simulated sensor "
                        "– received cartons go to the simulated QUALITY HOLD (counted, but not available for "
                        "orders or dispensing until a regulator decision)." if concerns else None),
        "receiptStatus": ("received" if s["status"] == "received" else
                          "partially_received" if s["status"] == "partially_received" else
                          "in_progress" if scanned or attempts else "not_started"),
        "canReceive": receiver and not blockers,
        "notReceivableReason": reason,
    }


# ===================================================================== scan


def record_delivery_scan(ctx: Ctx, req: dict) -> dict:
    """Validate one code against the delivery manifest. Naturally de-duplicated; never moves custody."""
    s, _j = receivable(ctx, req.get("shipmentId"))
    code = str(req.get("code") or "").strip().upper()
    if not code:
        raise ApiError("validation_failed", "Type or scan a carton code first.", {"code": "Enter a carton code."})
    pkg, is_batch = _resolve(ctx, code)
    sess = _session(ctx, s)
    scanned = list(sess.get("scannedPackageIds") or [])
    if is_batch:
        outcome, msg = "batch_code", OUTCOME_MESSAGES["batch_code"]
    elif pkg is None:
        outcome, msg = "unknown_code", f'"{code}": ' + OUTCOME_MESSAGES["unknown_code"]
    elif pkg["id"] in (s.get("receivedPackageIds") or []):
        outcome, msg = "already_received", f"{pkg['id']} was already received in an earlier confirmation."
    elif pkg.get("state") == "written_off":
        # Stage 11 (Module M): ordinary receipt never silently reverses a loss disposition
        d = pkg.get("lossDisposition") or {}
        outcome, msg = "loss_disposition_exists", (
            f"{pkg['id']} has a recorded loss disposition (case {d.get('caseId', '?')}, decision "
            f"{d.get('decisionId', '?')}). It cannot be received by scanning – put it aside and ask the regulator "
            "for a review.")
    elif pkg["id"] not in s["packageIds"]:
        other = [x for x in ctx.data.where("shipments", "packageIds", "array_contains", pkg["id"])
                 if x["id"] != s["id"] and x["status"] in D.SHIPMENT_ACTIVE]
        if other:
            outcome, msg = "wrong_shipment", (f"{pkg['id']} belongs to another delivery ({other[0]['id']}, "
                                              f"truck {other[0].get('truckId') or '–'}). Do not accept it here.")
        else:
            outcome, msg = "unexpected_carton", f"{pkg['id']} is not part of delivery {s['id']}. Put it aside."
    elif pkg["id"] in scanned:
        outcome, msg = "duplicate_scan", f"{pkg['id']} was already scanned. Each carton is counted once."
    else:
        issue = carton_issue(ctx, s, pkg)
        if issue:
            outcome, msg = "carton_unavailable", f"{pkg['id']}: {issue}"
        else:
            outcome, msg = "accepted", f"{pkg['id']} matched."
    now = ctx.now()
    if not sess.get("sessionId"):
        sess = {**sess, "sessionId": ctx.data.next_id("SCS", 3), "startedAt": now, "startedBy": ctx.actor.uid}
    if outcome == "accepted":
        scanned.append(pkg["id"])
    sess = {**sess, "scannedPackageIds": scanned, "updatedAt": now}
    ctx.data.put("scan_sessions", session_id(s["id"]), sess)
    eid = ctx.data.next_id("SCN", 4)
    attempt = {"code": code, "outcome": outcome, "message": msg, "at": now, "packageId": pkg["id"] if pkg else None}
    ctx.data.put("scan_events", eid, {**attempt, "id": eid, "purpose": "delivery", "sessionId": sess["sessionId"],
                                      "shipmentId": s["id"], "facilityId": s["destinationFacilityId"],
                                      "scannedBy": ctx.actor.uid})
    return {"attempt": attempt, "delivery": delivery_view(ctx, s["id"])}


def clear_delivery_scans(ctx: Ctx, shipment_id: str) -> dict:
    """Start again: clears the matched list, keeps every attempt and every reported problem."""
    s, _ = receivable(ctx, shipment_id)
    sess = _session(ctx, s)
    if sess.get("sessionId"):
        ctx.data.put("scan_sessions", session_id(s["id"]),
                     {**sess, "scannedPackageIds": [], "restartedAt": ctx.now(), "updatedAt": ctx.now()})
    return delivery_view(ctx, s["id"])


def report_delivery_discrepancy(ctx: Ctx, req: dict) -> dict:
    """Missing / damaged / incorrect / quantity / tampering. Raises an alert; moves nothing."""
    def body():
        s, j = receivable(ctx, req.get("shipmentId"))
        kind = req.get("kind")
        if kind not in DISCREPANCY_KINDS:
            raise ApiError("validation_failed", "Choose what is wrong.", {"kind": "Choose a problem type."})
        note = str(req.get("note") or "").strip()
        if len(note) < 5:
            raise ApiError("validation_failed", "Describe the problem (at least 5 characters).",
                           {"note": "At least 5 characters."})
        pkgs = [str(x).strip().upper() for x in (req.get("packageIds") or [])]
        bad = [x for x in pkgs if x not in s["packageIds"]]
        if bad:
            raise ApiError("validation_failed", f"Not part of this delivery: {', '.join(bad)}.",
                           {"packageIds": "Choose cartons of this delivery."})
        if kind in HOLD_KINDS and not pkgs:
            raise ApiError("validation_failed", "Choose the affected carton(s).",
                           {"packageIds": "Choose at least one carton."})
        sess = _session(ctx, s)
        n = len(sess.get("discrepancies") or []) + 1
        now = ctx.now()
        src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
        label = DISCREPANCY_KINDS[kind]
        msg = (f"Delivery problem on {s['id']} at {dst['name']}: {label}"
               f"{' – ' + ', '.join(pkgs) if pkgs else ''}. {note}")
        aid = raise_alert(ctx, dedupe_key=f"delivery_discrepancy:{s['id']}:{n}", title=f"Delivery discrepancy: {label}",
                          description=msg, severity="high" if kind in HOLD_KINDS else "medium",
                          entity_type="shipment", entity_id=s["id"],
                          org_ids=[src["organizationId"], dst["organizationId"]], driver_ids=[s["driverId"]],
                          state_code=(ctx.org(dst["organizationId"]) or {}).get("stateCode", "NA"),
                          category="quality_hold" if kind in HOLD_KINDS else "scan_mismatch",
                          extra={"journeyId": (j or {}).get("id"), "shipmentId": s["id"], "packageIds": pkgs})
        disc = {"number": n, "kind": kind, "label": label, "note": note, "packageIds": pkgs, "at": now,
                "by": ctx.actor.uid, "alertId": aid}
        if not sess.get("sessionId"):
            sess = {**sess, "sessionId": ctx.data.next_id("SCS", 3), "startedAt": now, "startedBy": ctx.actor.uid}
        sess = {**sess, "discrepancies": list(sess.get("discrepancies") or []) + [disc], "updatedAt": now}
        ctx.data.put("scan_sessions", session_id(s["id"]), sess)
        ctx.event(ctx.actor, msg, "shipment", s["id"], org_ids=[src["organizationId"], dst["organizationId"]],
                  driver_ids=[s["driverId"]])
        ctx.notify_org(src["organizationId"], msg, org_route(ctx, src["organizationId"], "alerts"))
        ctx.notify_driver(s["driverId"], msg, "/driver/journeys")
        ctx.notify_regulators(msg, "/regulator/alerts")
        return {"discrepancy": disc, "alertId": aid}

    return once(ctx, "delivery_discrepancy", req, body)


# ===================================================================== confirm


def _order_progress(ctx: Ctx, order: dict, extra_received_units: int) -> dict:
    """Recomputes the parent order after a delivery (only this truck's cartons changed)."""
    items = ctx.order_items(order["id"])
    if items:
        it = items[0]
        ctx.put("order_items", {**it, "receivedUnits": int(it.get("receivedUnits") or 0) + extra_received_units})
    rsv = ctx.get("reservations", order.get("reservationId"))
    requests = ctx.data.where("transport_requests", "orderId", "==", order["id"])
    done = bool(rsv) and rsv.get("status") == "consumed" and all(r["remainingCartons"] == 0 for r in requests)
    status = "completed" if done else "partially_received"
    upd = {**order, "status": status, **({"completedAt": ctx.now()} if done else {})}
    ctx.put("orders", upd)
    return upd


def confirm_delivery(ctx: Ctx, req: dict, sequence_floor: int = 0) -> dict:
    """Full or explicitly confirmed partial receipt in ONE transaction (contract §14.5)."""
    v = ctx.actor

    def body():
        s, j = receivable(ctx, req.get("shipmentId"))  # re-validates actor, journey, shipment, allocation
        sess = _session(ctx, s)
        out = outstanding(s)
        scanned_set = set(sess.get("scannedPackageIds") or [])
        scanned = [pid for pid in out if pid in scanned_set]
        if not scanned:
            raise ApiError("nothing_scanned", "Scan at least one carton before confirming the delivery.")
        pkgs = ctx.data.get_many("packages", scanned)
        for pid in scanned:
            issue = carton_issue(ctx, s, pkgs.get(pid))
            if issue:
                raise ApiError("custody_mismatch", f"{pid}: {issue} Nothing was changed.")
        missing = [pid for pid in out if pid not in scanned_set]
        if missing and not req.get("acceptPartial"):
            raise ApiError("partial_not_confirmed",
                           f"{D.plural(len(missing), 'carton')} not scanned yet. Scan them, or confirm a partial "
                           "receipt explicitly.")
        now = ctx.now()
        src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
        concerns = storage_concerns(ctx, j)
        reported = {pid for d in (sess.get("discrepancies") or []) if d["kind"] in HOLD_KINDS for pid in d["packageIds"]}
        units = available_units = 0
        held, batch_ids = [], []
        for pid in scanned:
            p = pkgs[pid]
            b = ctx.batch(p["batchId"])
            units += p["remainingUnits"]
            if b["id"] not in batch_ids:
                batch_ids.append(b["id"])
            hold = None
            if pid in reported:
                hold = {"holdKind": "reported_damage", "holdReason": "Reported damaged / quality concern at receipt "
                                                                    f"of {s['id']}."}
            elif concerns:
                hold = {"holdKind": "storage_excursion",
                        "holdReason": f"Unresolved storage excursion on the truck sensor during {j['id']} "
                                      f"({', '.join(a['id'] for a in concerns)})."}
            state = "expired" if D.is_expired_at(b, now) else ("held" if hold else "available")
            upd = {**p, "ownerOrgId": dst["organizationId"], "custodianType": "facility", "custodianId": dst["id"],
                   "state": state, "custodyChangedAt": now, "lastReceivedShipmentId": s["id"]}
            if hold:
                upd.update({**hold, "heldAt": now, "holdShipmentId": s["id"], "holdJourneyId": j["id"],
                            "holdAlertIds": [a["id"] for a in concerns] if hold["holdKind"] == "storage_excursion" else
                            [d["alertId"] for d in sess.get("discrepancies") or [] if pid in d["packageIds"]],
                            "holdDecision": None})
                held.append(pid)
            elif state == "available":
                available_units += p["remainingUnits"]
            ctx.put("packages", upd)
            item = ctx.data.get("shipment_items", f"{s['id']}_{pid}") or shipment_item(s["id"], p, now)
            ctx.data.put("shipment_items", f"{s['id']}_{pid}",
                         {**item, "status": "received", "receivedAt": now, "receivedBy": v.uid})
        received = list(s.get("receivedPackageIds") or []) + scanned
        full = not missing
        upd_s = {**s, "status": "received" if full else "partially_received", "receivedAt": now,
                 "receivedBy": v.uid, "receivedPackageIds": received}
        ctx.put("shipments", upd_s)
        # reservation items of THIS shipment only
        order = ctx.order(s.get("orderId"))
        rsv = ctx.get("reservations", (order or {}).get("reservationId"))
        if rsv is not None:
            consumed = list(dict.fromkeys(list(rsv.get("consumedPackageIds") or []) + scanned))
            done = set(rsv["packageIds"]) <= set(consumed)
            ctx.put("reservations", {**rsv, "consumedPackageIds": consumed,
                                     "status": "consumed" if done else rsv["status"],
                                     **({"consumedAt": now} if done else {})})
        a = ctx.get("allocations", s["allocationId"])
        truck = ctx.truck(s.get("truckId"))
        truck_released = False
        upd_j = j
        if full:
            ctx.put("allocations", {**a, "status": "completed", "completedAt": now})
            upd_j = {**j, "status": "completed", "completedAt": now, "trackingActive": False, "speedKph": 0.0,
                     "sequence": max(int(j.get("sequence") or 0), int(sequence_floor)) + 1, "updatedAt": now}
            ctx.put("journeys", upd_j)
            dev = ctx.data.get("iot_devices", f"DEV-{j['id']}")
            if dev is not None:
                ctx.data.put("iot_devices", f"DEV-{j['id']}", {**dev, "archived": True, "archivedAt": now})
            if truck is not None and truck.get("activeShipmentId") == s["id"]:
                # Releases only the job: the driver's own on-duty switch and licence checks are untouched.
                ctx.put("trucks", {**truck, "available": True, "activeShipmentId": None})
                truck_released = True
        order_upd = _order_progress(ctx, order, units) if order is not None else None
        for bid in batch_ids:
            refresh_batch(ctx, bid)
        ctx.data.delete("scan_sessions", session_id(s["id"]))
        alert_id = None
        if missing:
            alert_id = raise_alert(
                ctx, dedupe_key=f"delivery_partial:{s['id']}:{len(received)}",
                title=f"Partial delivery: {D.plural(len(missing), 'carton')} not received from {s['id']}",
                description=(f"{dst['name']} received {len(scanned)} of {len(out)} outstanding cartons. Not received: "
                             f"{', '.join(missing)} – they stay recorded with driver {s['driverId']} (truck stays "
                             "busy) until received or reviewed. No loss is recorded automatically."),
                severity="high", entity_type="shipment", entity_id=s["id"],
                org_ids=[src["organizationId"], dst["organizationId"]], driver_ids=[s["driverId"]],
                state_code=(ctx.org(dst["organizationId"]) or {}).get("stateCode", "NA"), category="scan_mismatch",
                extra={"journeyId": j["id"], "shipmentId": s["id"], "packageIds": missing})
        note = str(req.get("note") or "").strip()
        held_txt = f"; {len(held)} on quality hold" if held else ""
        action = (f"Received {s['id']}: {D.plural(len(scanned), 'carton')} ({D.format_count(units)} units) – custody "
                  f"and ownership to {dst['name']}{held_txt}" if full else
                  f"Partially received {s['id']}: {len(scanned)} of {len(out)} cartons{held_txt}; "
                  f"{len(missing)} still with the driver")
        if note:
            action += f" – note: {note}"
        orgs = [src["organizationId"], dst["organizationId"]]
        audit_id = ctx.event(v, action, "shipment", s["id"], org_ids=orgs, driver_ids=[s["driverId"]])
        from .chain import events as L

        L.record_delivery_receipt(ctx, upd_s, j, [ctx.package(pid) for pid in scanned], missing, held,
                                  dst["organizationId"], (ctx.org(dst["organizationId"]) or {}).get("type", ""),
                                  dst["id"], src["organizationId"], audit_id)
        if full:
            ctx.event(v, f"Journey {j['id']} completed by confirmed delivery; truck "
                         f"{(truck or {}).get('registrationNo', s.get('truckId'))} released", "journey", j["id"],
                      org_ids=orgs, driver_ids=[s["driverId"]])
        eid = ctx.data.next_id("JEV", 4)
        ctx.put("journey_events", {"id": eid, "journeyId": j["id"], "shipmentId": s["id"],
                                   "kind": "delivered" if full else "partially_received", "message": action,
                                   "at": now, "sequence": upd_j.get("sequence"),
                                   "simElapsedSec": (j.get("sim") or {}).get("simElapsedSec")})
        from . import jobs as J
        from . import investigations as INV

        if not (s.get("receivedPackageIds") or []):            # first receipt of a truck shipment
            J.add_in_txn(ctx, "shipment", s["id"], "delivery_receipt")
        J.add_in_txn(ctx, "graph", s["id"], "delivery_receipt")
        J.add_in_txn(ctx, "compliance", f"{dst['organizationId']}@{now.date().isoformat()}", "delivery_receipt")
        INV.note_reconciliation(ctx, s["id"], scanned, missing)       # Stage 10: open cases see the receipt
        msg = (f"{dst['name']} confirmed delivery {s['id']} ({D.plural(len(scanned), 'carton')})." if full else
               f"{dst['name']} received only {len(scanned)} of {len(out)} cartons of {s['id']}.")
        ctx.notify_org(src["organizationId"], msg, org_route(ctx, src["organizationId"], "shipments"))
        ctx.notify_org(dst["organizationId"], msg + (f" {len(held)} carton(s) are on quality hold." if held else ""),
                       org_route(ctx, dst["organizationId"], "inventory"))
        ctx.notify_driver(s["driverId"], msg + (" Your truck is free for the next job." if truck_released else
                                                 " Your truck stays assigned until the rest is resolved."),
                          "/driver/history")
        if missing or held:
            ctx.notify_regulators(msg + (f" {len(held)} carton(s) on quality hold." if held else ""),
                                  "/regulator/alerts")
        return {"shipment": project("shipments", upd_s), "journey": project("journeys", upd_j),
                "receivedPackageIds": scanned, "missingPackageIds": missing, "heldPackageIds": held,
                "creditedUnits": units, "availableUnits": available_units, "alertId": alert_id,
                "journeyCompleted": full, "truckReleased": truck_released,
                "orderStatus": (order_upd or {}).get("status")}

    return once(ctx, "confirm_delivery", req, body)


# ===================================================================== quality hold (minimal)


def quality_holds(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    out = []
    for p in ctx.data.where("packages", "state", "==", "held"):
        if not v.is_regulator and p.get("ownerOrgId") != v.organizationId:
            continue
        b = ctx.batch(p["batchId"])
        out.append({"package": project("packages", p), "batch": project("batches", b),
                    "productName": (ctx.product((b or {}).get("productId")) or {}).get("name"),
                    "facility": project("facilities", ctx.facility(p.get("custodianId"))),
                    "alerts": [project("alerts", a) for a in (ctx.get("alerts", x) for x in p.get("holdAlertIds") or [])
                               if a]})
    return sorted(out, key=lambda x: x["package"]["id"])


def decide_quality_hold(ctx: Ctx, req: dict) -> dict:
    """Regulator demo disposition: release to stock or keep on hold. Remarks + confirmation required."""
    v = ctx.actor
    if not v.is_regulator:
        raise ApiError("forbidden", "Only the demo regulator records quality-hold decisions.")

    def body():
        pid = str(req.get("packageId") or "").strip().upper()
        p = ctx.package(pid)
        if p is None:
            raise ApiError("not_found", "Carton not found.")
        if p.get("state") != "held":
            raise ApiError("not_held", f"{pid} is not on quality hold.")
        decision = req.get("decision")
        if decision not in ("release", "keep_hold"):
            raise ApiError("validation_failed", "Choose release or keep on hold.", {"decision": "release or keep_hold"})
        remarks = str(req.get("remarks") or "").strip()
        if len(remarks) < 10:
            raise ApiError("validation_failed", "Write the reason for the decision (at least 10 characters).",
                           {"remarks": "At least 10 characters."})
        if req.get("confirm") is not True:
            raise ApiError("confirmation_required", "Tick the confirmation box first.")
        res = apply_hold_decision(ctx, p, decision, remarks)
        return {"package": project("packages", res["package"]), "decision": res["decision"]}

    return once(ctx, "quality_hold_decision", req, body)


def apply_hold_decision(ctx: Ctx, p: dict, decision: str, remarks: str, case_id: str | None = None) -> dict:
    """The ONE hold-decision operation (Stage 7 page and Stage 10 case decisions): history, stock state, audit,
    blockchain outbox event, notification and batch refresh – inside the caller's transaction."""
    v = ctx.actor
    pid = p["id"]
    now = ctx.now()
    b = ctx.batch(p["batchId"])
    rec = {"decision": decision, "remarks": remarks, "by": v.uid, "at": now,
           "policy": "demo_quality_hold_v1", "official": False}
    if case_id:
        rec["caseId"] = case_id
    history = list(p.get("holdHistory") or []) + [rec]
    if decision == "release":
        state = "expired" if D.is_expired_at(b, now) else "available"
        upd = {**p, "state": state, "holdDecision": rec, "holdHistory": history, "holdReleasedAt": now}
    else:
        upd = {**p, "holdDecision": rec, "holdHistory": history}
    ctx.put("packages", upd)
    txt = ("released to stock" if decision == "release" else "kept on quality hold")
    audit_id = ctx.event(v, f"Demo quality-hold decision on {pid}: {txt} – {remarks} (simulated, not an official "
                            "decision)", "package", pid, org_ids=[p["ownerOrgId"]])
    from .chain import events as L

    lid = L.record_hold_decision(ctx, upd, decision, audit_id)
    ctx.notify_org(p["ownerOrgId"], f"Regulator decision on {pid}: {txt}. {remarks}",
                   org_route(ctx, p["ownerOrgId"], "inventory"))
    refresh_batch(ctx, b["id"])
    return {"package": upd, "decision": rec, "ledgerEventId": lid}
