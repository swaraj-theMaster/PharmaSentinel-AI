"""Stage 5 – driver pickup: manifest, pickup scans, discrepancies, confirmation, journey.

The business logic is leg-agnostic: it works from the shipment, its allocation
and its source facility, so the Stage 7 distributor → pharmacy leg can reuse it.

Pickup scan sessions live in the existing ``scan_sessions`` / ``scan_events``
collections but are kept separate from warehouse receipt sessions:

* session document ``scan_sessions/pickup__{shipmentId}`` with ``purpose: "pickup"``
  (receipt sessions use ``scan_sessions/{shipmentId}`` and have no purpose field);
* every attempt is a ``scan_events`` record with ``purpose: "pickup"`` and the
  pickup ``sessionId`` – a receipt scan can never count as a pickup scan.

A scan only updates the session. Custody changes ONLY in :func:`confirm_pickup`,
one Firestore transaction that re-validates everything (full pickup only).
"""

from __future__ import annotations

from . import domain as D
from .errors import ApiError
from .operations import Actor, Ctx, once, require_role
from .records import project

PICKUP_STATES = ("assigned", "pickup_pending")
DISCREPANCY_KINDS = {"missing": "Missing carton", "damaged": "Damaged carton", "mismatched": "Label / carton mismatch",
                     "unavailable": "Carton not available", "other": "Other problem"}
OUTCOME_HELP = {
    "accepted": "Matched.",
    "duplicate_scan": "Already scanned – each carton counts once.",
    "unknown_code": "Not a known carton code.",
    "batch_code": "This is a batch code. Scan the label of each carton instead.",
    "wrong_shipment": "This carton belongs to another truck's job or shipment. Put it back.",
    "unexpected_carton": "This carton is not part of your job.",
    "carton_unavailable": "This carton cannot be collected (not at the warehouse, held, expired or already moved).",
}


def session_id(shipment_id: str) -> str:
    return f"pickup__{shipment_id}"


# ===================================================================== access


def _shipment_for_driver(ctx: Ctx, shipment_id: str, *, for_action: bool) -> tuple[dict, dict, dict]:
    """(shipment, allocation, driver) for the signed-in driver. Other drivers get 404."""
    v = ctx.actor
    require_role(v, "driver", "collect cartons")
    s = ctx.shipment(str(shipment_id or "").strip().upper())
    if s is None or s.get("driverId") != v.driverId or not s.get("allocationId"):
        raise ApiError("not_found", "Pickup job not found.")
    a = ctx.get("allocations", s["allocationId"])
    d = ctx.driver(v.driverId)
    if a is None or d is None or a.get("driverId") != d["id"]:
        raise ApiError("not_found", "Pickup job not found.")
    if for_action:
        if s["status"] in ("in_transit", "awaiting_receipt", "partially_received", "received") or a["status"] == "active":
            raise ApiError("already_picked_up", f"{s['id']} was already picked up"
                           + (f" at {D.format_date(s['dispatchedAt'])}" if s.get("dispatchedAt") else "") + ".")
        if s["status"] not in PICKUP_STATES or a["status"] != "assigned":
            raise ApiError("not_pickupable", f'A shipment that is "{D.SHIPMENT_LABELS.get(s["status"], s["status"])}" '
                                             "cannot be picked up.")
        truck = ctx.truck(d.get("truckId"))
        if truck is None or truck["id"] != a["truckId"] or truck["id"] != s.get("truckId"):
            raise ApiError("truck_mismatch", "Your current truck is not the truck assigned to this job.")
        problems = driver_problems(ctx, d)
        if problems:
            raise ApiError("driver_not_eligible", "You cannot collect cartons right now: " + " ".join(problems))
    return s, a, d


def driver_problems(ctx: Ctx, d: dict) -> list[str]:
    """Account + licence checks (the truck is intentionally busy with this job)."""
    users = ctx.data.where("users", "driverId", "==", d["id"])
    user = sorted(users, key=lambda u: u["uid"])[0] if users else None
    out = []
    if user is None or user.get("status") != "active":
        out.append("Your account is not active.")
    if d.get("verificationStatus") in ("rejected", "expired"):
        out.append(f"Your driving licence is {D.STATUS_LABELS.get(d['verificationStatus'], d['verificationStatus']).lower()}.")
    return out


def can_view(ctx: Ctx, s: dict) -> bool:
    v = ctx.actor
    if v.is_regulator:
        return True
    if v.role == "driver":
        return s.get("driverId") == v.driverId
    own = {f["id"] for f in ctx.facilities_of(v.organizationId)}
    if s["sourceFacilityId"] in own or s["destinationFacilityId"] in own:
        return True
    if v.role == "manufacturer":
        return any((ctx.batch((ctx.package(pid) or {}).get("batchId")) or {}).get("manufacturerId") == v.organizationId
                   for pid in s["packageIds"])
    return False


# ===================================================================== carton checks


def carton_issue(ctx: Ctx, s: dict, p: dict | None) -> str | None:
    """Why a manifest carton cannot be collected now (None = collectable)."""
    if p is None:
        return "The carton record is missing."
    if p.get("custodianType") != "facility" or p.get("custodianId") != s["sourceFacilityId"]:
        return "It is not at the pickup facility any more."
    if p.get("state") != "reserved":
        return f"It is {D.STATUS_LABELS.get(p.get('state'), p.get('state'))} – only reserved cartons can be collected."
    b = ctx.batch(p["batchId"])
    if b is None or D.is_expired_at(b, ctx.today):
        return "Its batch has expired."
    other = [a for a in ctx.open_allocations()
             if p["id"] in a.get("packageIds", []) and a["id"] != s.get("allocationId")]
    if other:
        return f"It is assigned to another job ({other[0]['id']})."
    return None


def _session(ctx: Ctx, s: dict) -> dict:
    return ctx.data.get("scan_sessions", session_id(s["id"])) or {
        "id": session_id(s["id"]), "purpose": "pickup", "shipmentId": s["id"], "facilityId": s["sourceFacilityId"],
        "sessionId": None, "scannedPackageIds": [], "discrepancies": []}


def _resolve(ctx: Ctx, code: str) -> tuple[dict | None, bool]:
    """(carton, is_batch_code) for a typed / scanned / decoded code."""
    from .operations import find_package_by_code

    pkg = find_package_by_code(ctx, code)
    if pkg is not None:
        return pkg, False
    b = ctx.batch(code)
    if b is not None or any(x.get("qrPayload") == code for x in ctx.data.where("batches", "qrPayload", "==", code)):
        return None, True
    return None, False


# ===================================================================== view


def pickup_view(ctx: Ctx, shipment_id: str) -> dict | None:
    v = ctx.actor
    s = ctx.shipment(str(shipment_id or "").strip().upper())
    if s is None or not s.get("allocationId") or not can_view(ctx, s):
        return None
    a = ctx.get("allocations", s["allocationId"])
    request = ctx.get("transport_requests", (a or {}).get("requestId"))
    driver, truck = ctx.driver(s.get("driverId")), ctx.truck(s.get("truckId"))
    sess = _session(ctx, s)
    scanned = set(sess.get("scannedPackageIds") or [])
    picked = s["status"] not in PICKUP_STATES
    manifest, units, products, cold = [], 0, {}, False
    for pid in s["packageIds"]:
        p = ctx.package(pid)
        b = ctx.batch((p or {}).get("batchId"))
        prod = ctx.product((b or {}).get("productId"))
        units += (p or {}).get("initialUnits", 0)
        if prod:
            products.setdefault(prod["id"], {"product": project("products", prod), "cartons": 0, "units": 0})
            products[prod["id"]]["cartons"] += 1
            products[prod["id"]]["units"] += (p or {}).get("initialUnits", 0)
            cold = cold or (((b or {}).get("productSpec") or {}).get("storageProfileId")
                            or prod.get("storageProfileId")) == D.COLD_PROFILE   # Stage 11: batch spec first
        issue = None if picked else carton_issue(ctx, s, p)
        manifest.append({"package": project("packages", p), "batch": project("batches", b),
                         "productName": (prod or {}).get("name"), "scanned": pid in scanned or picked,
                         "issue": issue})
    attempts = []
    if sess.get("sessionId"):
        events = sorted(ctx.data.where("scan_events", "sessionId", "==", sess["sessionId"]), key=lambda e: e["id"])
        attempts = [{k: e.get(k) for k in ("code", "outcome", "message", "at", "packageId")} for e in events]
    profiles = {sp["id"]: sp for sp in ctx.data.all("storage_profiles")}
    storage = sorted({(profiles.get((x["product"] or {}).get("storageProfileId")) or {}).get("label") or "–"
                      for x in products.values()})
    blockers = []
    if not picked:
        missing = [pid for pid in s["packageIds"] if pid not in scanned]
        if missing:
            blockers.append(f"{D.plural(len(missing), 'carton')} still to scan: {', '.join(missing)}.")
        bad = [m for m in manifest if m["issue"]]
        for m in bad:
            blockers.append(f"{m['package']['id'] if m['package'] else '?'}: {m['issue']}")
        if driver is not None:
            blockers += driver_problems(ctx, driver)
    journeys = ctx.data.where("journeys", "shipmentId", "==", s["id"])
    is_driver = v.role == "driver" and s.get("driverId") == v.driverId
    return {
        "shipment": project("shipments", s),
        "allocation": project("allocations", a),
        "request": project("transport_requests", request),
        "orderId": s.get("orderId"),
        "driver": project("drivers", driver),
        "truck": project("trucks", truck),
        "source": project("facilities", ctx.facility(s["sourceFacilityId"])),
        "destination": project("facilities", ctx.facility(s["destinationFacilityId"])),
        "products": list(products.values()),
        "storageRequirements": storage,
        "requiresColdChain": cold or bool((request or {}).get("requiresColdChain")),
        "manifest": manifest,
        "totalCartons": len(s["packageIds"]),
        "totalUnits": units,
        "scannedCount": len([pid for pid in s["packageIds"] if pid in scanned]) if not picked else len(s["packageIds"]),
        "remainingCount": 0 if picked else len([pid for pid in s["packageIds"] if pid not in scanned]),
        "rejectedCount": len([x for x in attempts if x["outcome"] != "accepted"]),
        "attempts": attempts,
        "discrepancies": list(sess.get("discrepancies") or []),
        "pickupStatus": "picked_up" if picked else ("in_progress" if scanned or attempts else "not_started"),
        "pickedUpAt": s.get("dispatchedAt") if picked else None,
        "expectedAt": s.get("expectedAt"),
        "canScan": is_driver and not picked and s["status"] in PICKUP_STATES,
        "canConfirm": is_driver and not picked and not blockers,
        "confirmBlockers": blockers,
        "journey": project("journeys", sorted(journeys, key=lambda j: j["id"])[0]) if journeys else None,
    }


# ===================================================================== scan


def record_pickup_scan(ctx: Ctx, req: dict) -> dict:
    """Validate one code against the manifest. Naturally de-duplicated; never moves custody."""
    s, a, d = _shipment_for_driver(ctx, req.get("shipmentId"), for_action=True)
    code = str(req.get("code") or "").strip().upper()
    if not code:
        raise ApiError("validation_failed", "Type or scan a carton code first.",
                       {"code": "Enter a carton code, e.g. QR-PKG-013."})
    if len(code) > 80:
        raise ApiError("validation_failed", "That code is too long to be a carton code.", {"code": "Too long."})
    sess = _session(ctx, s)
    scanned = list(sess.get("scannedPackageIds") or [])
    pkg, is_batch = _resolve(ctx, code)
    if is_batch:
        outcome = "batch_code"
        msg = f'"{code}" is a batch code. A batch label does not prove that a carton is on the truck – scan each carton.'
    elif pkg is None:
        outcome, msg = "unknown_code", f'"{code}" is not a known carton code. Check the label and try again.'
    elif pkg["id"] in scanned:
        outcome, msg = "duplicate_scan", f"{pkg['id']} was already scanned. Each carton is counted once."
    elif pkg["id"] not in s["packageIds"]:
        other = next((x for x in ctx.data.where("shipments", "status", "in", sorted(D.SHIPMENT_ACTIVE))
                      if pkg["id"] in x.get("packageIds", []) and x["id"] != s["id"]), None)
        if other is not None:
            outcome = "wrong_shipment"
            msg = f"{pkg['id']} belongs to shipment {other['id']} (another job). Do not load it on this truck."
        else:
            outcome, msg = "unexpected_carton", f"{pkg['id']} is not part of your job {s['id']}. Leave it at the warehouse."
    else:
        issue = carton_issue(ctx, s, pkg)
        if issue:
            outcome, msg = "carton_unavailable", f"{pkg['id']} cannot be collected: {issue}"
        else:
            outcome, msg = "accepted", f"{pkg['id']} matched."
    now = ctx.now()
    started = False
    if not sess.get("sessionId"):
        sess = {**sess, "sessionId": ctx.data.next_id("SCS", 3), "startedAt": now, "startedBy": ctx.actor.uid}
    if outcome == "accepted":
        scanned.append(pkg["id"])
        if s["status"] == "assigned":
            # Pickup started: recorded once (the status change makes it one-time).
            s = {**s, "status": "pickup_pending", "pickupStartedAt": now}
            ctx.put("shipments", s)
            started = True
    sess = {**sess, "scannedPackageIds": scanned, "updatedAt": now}
    ctx.data.put("scan_sessions", session_id(s["id"]), sess)
    eid = ctx.data.next_id("SCN", 4)
    attempt = {"code": code, "outcome": outcome, "message": msg, "at": now, "packageId": pkg["id"] if pkg else None}
    ctx.data.put("scan_events", eid, {**attempt, "id": eid, "purpose": "pickup", "sessionId": sess["sessionId"],
                                      "shipmentId": s["id"], "facilityId": s["sourceFacilityId"],
                                      "scannedBy": ctx.actor.uid, "driverId": d["id"]})
    if started:
        src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
        ctx.event(ctx.actor, f"Pickup started for {s['id']} at {src['name']} ({a['id']})", "shipment", s["id"],
                  org_ids=[src["organizationId"], dst["organizationId"]], driver_ids=[d["id"]])
    return {"attempt": attempt, "pickup": pickup_view(ctx, s["id"])}


def clear_pickup_scans(ctx: Ctx, shipment_id: str) -> dict:
    s, _, _ = _shipment_for_driver(ctx, shipment_id, for_action=True)
    sess = _session(ctx, s)
    if sess.get("sessionId"):
        ctx.data.put("scan_sessions", session_id(s["id"]), {**sess, "scannedPackageIds": [], "updatedAt": ctx.now(),
                                                             "restartedAt": ctx.now()})
    return pickup_view(ctx, s["id"])


# ===================================================================== discrepancy


def report_discrepancy(ctx: Ctx, req: dict) -> dict:
    """Records a problem. Never releases reservations, reassigns cartons or completes anything."""
    v = ctx.actor

    def body():
        s, a, d = _shipment_for_driver(ctx, req.get("shipmentId"), for_action=True)
        kind = req.get("kind")
        if kind not in DISCREPANCY_KINDS:
            raise ApiError("validation_failed", "Choose what kind of problem it is.",
                           {"kind": ", ".join(DISCREPANCY_KINDS)})
        note = " ".join(str(req.get("note") or "").split())
        if not 5 <= len(note) <= 500:
            raise ApiError("validation_failed", "Describe the problem in 5–500 characters.", {"note": "Required."})
        cartons = [str(x).strip().upper() for x in (req.get("packageIds") or [])]
        unknown = [c for c in cartons if c not in s["packageIds"]]
        if unknown:
            raise ApiError("validation_failed", f"{', '.join(unknown)} is not on your manifest.",
                           {"packageIds": "Only cartons of this job."})
        now = ctx.now()
        sess = _session(ctx, s)
        number = len(sess.get("discrepancies") or []) + 1
        if not sess.get("sessionId"):
            sess = {**sess, "sessionId": ctx.data.next_id("SCS", 3), "startedAt": now, "startedBy": v.uid}
        src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
        aid = ctx.data.next_id("ALT", 2)
        label = DISCREPANCY_KINDS[kind]
        mfr_orgs = sorted({(ctx.batch((ctx.package(pid) or {}).get("batchId")) or {}).get("manufacturerId")
                           for pid in (cartons or s["packageIds"])} - {None})
        orgs = [o for o in [src["organizationId"], dst["organizationId"], *mfr_orgs] if o]
        ctx.put("alerts", {"id": aid, "title": f"Pickup problem: {label.lower()}",
                           "description": f"{s['id']} ({d['displayName']}): {note}"
                                          + (f" Cartons: {', '.join(cartons)}." if cartons else ""),
                           "category": "scan_mismatch", "severity": "medium", "status": "open",
                           "entityType": "shipment", "entityId": s["id"], "organizationIds": orgs,
                           "driverIds": [d["id"]], "stateCode": (ctx.org(src["organizationId"]) or {}).get("stateCode", "NA"),
                           "raisedAt": now, "dedupeKey": f"pickup_discrepancy:{s['id']}:{number}"})
        entry = {"number": number, "kind": kind, "label": label, "note": note, "packageIds": cartons, "at": now,
                 "by": v.uid, "alertId": aid}
        ctx.data.put("scan_sessions", session_id(s["id"]),
                     {**sess, "discrepancies": [*(sess.get("discrepancies") or []), entry], "updatedAt": now})
        eid = ctx.event(v, f"Reported a pickup problem on {s['id']}: {label} – {note}", "shipment", s["id"],
                        org_ids=orgs, driver_ids=[d["id"]])
        msg = f"Pickup problem on {s['id']} reported by {d['displayName']}: {label} – {note}"
        ctx.notify_org(src["organizationId"], msg, f"/{(ctx.org(src['organizationId']) or {}).get('type')}/transport")
        ctx.notify_org(dst["organizationId"], msg, f"/{(ctx.org(dst['organizationId']) or {}).get('type')}/incoming")
        ctx.notify_regulators(msg, "/regulator/alerts")
        return {"discrepancy": entry, "alertId": aid, "auditEventId": eid}

    return once(ctx, "pickup_discrepancy", req, body)


# ===================================================================== confirmation


def confirm_pickup(ctx: Ctx, req: dict) -> dict:
    """Full pickup only, in ONE transaction (re-validates everything, then moves custody)."""
    v = ctx.actor

    def body():
        s, a, d = _shipment_for_driver(ctx, req.get("shipmentId"), for_action=True)
        sess = _session(ctx, s)
        scanned = set(sess.get("scannedPackageIds") or [])
        missing = [pid for pid in s["packageIds"] if pid not in scanned]
        if missing:
            raise ApiError("pickup_incomplete", f"Scan every carton first: {D.plural(len(missing), 'carton')} still "
                                                f"missing ({', '.join(missing)}). Partial pickup is not allowed.",
                           {"missing": ", ".join(missing)})
        if set(a.get("packageIds") or []) != set(s["packageIds"]):
            raise ApiError("allocation_inconsistent", "The allocation and the shipment list different cartons. "
                                                      "Nothing was changed; report the problem to the warehouse.")
        pool = ctx.data.get_many("packages", s["packageIds"])
        for pid in s["packageIds"]:
            issue = carton_issue(ctx, s, pool[pid])
            if issue:
                raise ApiError("carton_unavailable", f"{pid} cannot be collected: {issue} Nothing was changed.")
        if ctx.data.get("unique_keys", f"journey__{s['id']}") is not None:
            raise ApiError("already_picked_up", f"{s['id']} already has a journey.")
        now = ctx.now()
        truck = ctx.truck(a["truckId"])
        src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
        # 2–4: cartons into transport custody; ownership unchanged.
        items = ctx.data.get_many("shipment_items", [f"{s['id']}_{pid}" for pid in s["packageIds"]])
        for pid in s["packageIds"]:
            p = pool[pid]
            ctx.put("packages", {**p, "state": "in_transit", "custodianType": "driver", "custodianId": d["id"],
                                 "custodyChangedAt": now})
            item = items.get(f"{s['id']}_{pid}")
            if item is not None:
                ctx.put("shipment_items", {**item, "status": "picked_up", "pickedUpAt": now}, f"{s['id']}_{pid}")
        # 5–6, 9
        ctx.put("allocations", {**a, "status": "active", "pickedUpAt": now})
        jid = ctx.data.next_id("JRN", 2)
        s = {**s, "status": "in_transit", "dispatchedAt": now, "pickedUpAt": now, "journeyId": jid}
        ctx.put("shipments", s)
        ctx.put("trucks", {**truck, "available": False, "activeShipmentId": s["id"]})
        # 10: exactly one journey per shipment (uniqueness key in the same commit)
        journey = {"id": jid, "shipmentId": s["id"], "allocationId": a["id"], "routeId": None,
                   "driverId": d["id"], "truckId": truck["id"], "sourceFacilityId": src["id"],
                   "destinationFacilityId": dst["id"], "leg": s["leg"], "status": "ready", "progressPct": 0.0,
                   "speedKph": 0.0, "clockMultiplier": 1.0, "trackingActive": True, "offRoute": False, "sequence": 0,
                   "pickedUpAt": now, "startedAt": None, "endedAt": None, "updatedAt": now, "simulated": True,
                   "simulationNote": "Initialised at pickup. No movement or location until the Stage 6 simulation."}
        ctx.put("journeys", journey)
        ctx.put("unique_keys", {"id": f"journey__{s['id']}", "kind": "journey", "shipmentId": s["id"],
                                "journeyId": jid, "createdAt": now}, f"journey__{s['id']}")
        # 7: order status – in transit once every carton of the order has been picked up.
        order = ctx.order(s.get("orderId"))
        order_status = None
        if order is not None:
            rsv = ctx.get("reservations", order.get("reservationId"))
            order_cartons = set((rsv or {}).get("packageIds") or [])
            others = ctx.data.get_many("packages", sorted(order_cartons - set(s["packageIds"])))
            moved = {pid for pid in order_cartons
                     if (pid in s["packageIds"]) or ((others.get(pid) or {}).get("state") == "in_transit")}
            if order_cartons and moved == order_cartons and order["status"] in ("allocated", "partially_allocated"):
                ctx.put("orders", {**order, "status": "in_transit"})
                order_status = "in_transit"
            else:
                order_status = order["status"]
        units = sum(pool[pid]["initialUnits"] for pid in s["packageIds"])
        # 11–12: audit + notifications (inside the transaction → never duplicated)
        org_ids = [src["organizationId"], dst["organizationId"]]
        mfr_orgs = sorted({(ctx.batch(pool[pid]["batchId"]) or {}).get("manufacturerId") for pid in s["packageIds"]} - {None})
        eid = ctx.event(v, f"Confirmed pickup of {s['id']}: {D.plural(len(s['packageIds']), 'carton')} "
                           f"({D.format_count(units)} units) from {src['name']} on truck {truck['registrationNo']}; "
                           f"custody transferred to the driver; journey {jid} ready (simulated)",
                        "shipment", s["id"], org_ids=[*org_ids, *mfr_orgs], driver_ids=[d["id"]])
        from .chain import events as L

        L.record_pickup(ctx, s, journey, [ctx.package(pid) for pid in s["packageIds"]], src["organizationId"],
                        dst["organizationId"], eid)
        ctx.event(v, f"Journey {jid} initialised for {s['id']} (status ready, simulated)",
                  "journey", jid, org_ids=org_ids, driver_ids=[d["id"]])
        count = D.plural(len(s["packageIds"]), "carton")
        ctx.notify(v.uid, f"Pickup of {s['id']} confirmed: {count} on your truck. Journey {jid} is ready "
                          "– open the driving simulator to start.", "/driver/journeys")
        ctx.notify_org(src["organizationId"], f"{d['displayName']} collected {count} for {s['id']} "
                                              f"({truck['registrationNo']}). They left your inventory.",
                       f"/{(ctx.org(src['organizationId']) or {}).get('type')}/shipments")
        ctx.notify_org(dst["organizationId"], f"{s['id']} is on the way: {count} with {d['displayName']} "
                                              f"({truck['registrationNo']}). Journey {jid} ready.",
                       f"/{(ctx.org(dst['organizationId']) or {}).get('type')}/incoming")
        for org in mfr_orgs:
            if org not in org_ids:
                ctx.notify_org(org, f"Cartons of your batches left {src['name']} in {s['id']} "
                                    f"({truck['registrationNo']}).", "/manufacturer/transport")
        return {"shipment": project("shipments", s), "allocation": project("allocations", {**a, "status": "active",
                                                                                            "pickedUpAt": now}),
                "journey": project("journeys", journey), "orderStatus": order_status,
                "transferredPackageIds": list(s["packageIds"]), "transferredUnits": units, "auditEventId": eid}

    return once(ctx, "confirm_pickup", req, body)


def journey_view(ctx: Ctx, journey_id: str) -> dict | None:
    j = ctx.get("journeys", str(journey_id or "").strip().upper())
    if j is None:
        return None
    s = ctx.shipment(j["shipmentId"])
    if s is None or not can_view(ctx, s):
        return None
    out = project("journeys", j)
    out.update({k: j.get(k) for k in ("allocationId", "sourceFacilityId", "destinationFacilityId", "leg", "pickedUpAt",
                                      "simulated", "simulationNote")})
    return {"journey": out, "shipment": project("shipments", s),
            "source": project("facilities", ctx.facility(s["sourceFacilityId"])),
            "destination": project("facilities", ctx.facility(s["destinationFacilityId"])),
            "driver": project("drivers", ctx.driver(j["driverId"])), "truck": project("trucks", ctx.truck(j["truckId"])),
            "note": "Simulated journey. Stage 5 only initialises it (ready, 0 %, 0 km/h). Movement, location and "
                    "live updates arrive with the Stage 6 simulation – no real GPS is ever collected."}


__all__ = ["pickup_view", "record_pickup_scan", "clear_pickup_scans", "report_discrepancy", "confirm_pickup",
           "journey_view", "Actor"]
