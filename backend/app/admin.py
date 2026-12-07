"""Stage 11 (Modules B, C, F, G, H): post-approval setup, facility / truck administration, authorised trading
relationships and the synthetic academic registry.

All roles and organisations come from the server-side account (never from the request). Every change is one
Firestore transaction with its audit event; repeated requests are idempotent (``clientRequestId``).
Policies: docs/ORGANIZATION_ADMINISTRATION_SPEC.md, docs/SUPPLY_LINK_AUTHORIZATION_RULES.md.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from . import domain as D
from . import geo
from .documents import fresh_id
from .errors import ApiError
from .operations import Ctx, once
from .records import project

# ===================================================================== trading relationships (G / H)
FORWARD = {("manufacturer", "warehouse"), ("warehouse", "distributor"), ("distributor", "pharmacy")}
REQ_OPEN = {"requested", "counterparty_accepted"}
REQ_LABELS = {"requested": "Waiting for the counterparty", "counterparty_accepted": "Waiting for the regulator",
              "declined": "Declined by the counterparty", "authorized": "Authorised – link active",
              "rejected": "Rejected by the regulator", "withdrawn": "Withdrawn by the requester"}
ORG_ROLES = ("manufacturer", "warehouse", "distributor", "pharmacy")


def _reason(req: dict, key: str = "reason", n: int = 5) -> str:
    r = " ".join(str(req.get(key) or "").split())
    if len(r) < n:
        raise ApiError("validation_failed", f"Write a reason (at least {n} characters).", {key: "Required."})
    return r[:500]


def _my_org(ctx: Ctx) -> dict:
    v = ctx.actor
    if v.role not in ORG_ROLES:
        raise ApiError("forbidden", "Only organisation accounts manage trading relationships.")
    o = ctx.org(v.organizationId)
    if o is None or o.get("status") != "active":
        raise ApiError("not_eligible", "Your organisation must be approved first.")
    return o


def link_id(seller: str, buyer: str) -> str:
    return f"{seller}__{buyer}"


def _req_out(ctx: Ctx, r: dict) -> dict:
    s, b = ctx.org(r["sellerOrgId"]) or {}, ctx.org(r["buyerOrgId"]) or {}
    return {**r, "label": REQ_LABELS.get(r["status"], r["status"]),
            "seller": {"id": s.get("id"), "name": s.get("name"), "type": s.get("type"), "stateCode": s.get("stateCode")},
            "buyer": {"id": b.get("id"), "name": b.get("name"), "type": b.get("type"), "stateCode": b.get("stateCode")}}


def _link_out(ctx: Ctx, link: dict) -> dict:
    s, b = ctx.org(link["sellerOrgId"]) or {}, ctx.org(link["buyerOrgId"]) or {}
    return {"id": link.get("id") or link_id(link["sellerOrgId"], link["buyerOrgId"]),
            "sellerOrgId": link["sellerOrgId"], "buyerOrgId": link["buyerOrgId"],
            "active": link.get("active", True), "version": link.get("version"),
            "agreedAt": link.get("agreedAt"), "authorizedAt": link.get("authorizedAt"),
            "authorizedBy": link.get("authorizedByLabel"), "effectiveAt": link.get("effectiveAt"),
            "deactivatedAt": link.get("deactivatedAt"), "deactivationReason": link.get("deactivationReason"),
            "requestId": link.get("requestId"), "origin": link.get("origin", "seeded"),
            "history": link.get("history") or [],
            "seller": {"id": s.get("id"), "name": s.get("name"), "type": s.get("type"), "stateCode": s.get("stateCode")},
            "buyer": {"id": b.get("id"), "name": b.get("name"), "type": b.get("type"), "stateCode": b.get("stateCode")}}


def trading_overview(ctx: Ctx) -> dict:
    """Links and requests visible to the caller (own organisation; regulator: all)."""
    v = ctx.actor
    if v.is_regulator:
        links = ctx.data.all("supply_links")
        reqs = ctx.data.all("supply_link_requests")
    else:
        o = _my_org(ctx)
        links = ctx.data.where("supply_links", "sellerOrgId", "==", o["id"]) + \
            ctx.data.where("supply_links", "buyerOrgId", "==", o["id"])
        reqs = ctx.data.where("supply_link_requests", "sellerOrgId", "==", o["id"]) + \
            ctx.data.where("supply_link_requests", "buyerOrgId", "==", o["id"])
    seen, out_reqs = set(), []
    for r in sorted(reqs, key=lambda r: r["id"], reverse=True):
        if r["id"] not in seen:
            seen.add(r["id"])
            out_reqs.append(_req_out(ctx, r))
    links = {(l["sellerOrgId"], l["buyerOrgId"]): l for l in links}
    role = None if v.is_regulator else ctx.org(v.organizationId)["type"]
    partners = {"sellTo": [b for a, b in FORWARD if a == role], "buyFrom": [a for a, b in FORWARD if b == role]}
    return {"links": [_link_out(ctx, l) for _, l in sorted(links.items())], "requests": out_reqs,
            "allowedPartnerTypes": partners, "policy": "demo-supply-link-1.0"}


def partner_candidates(ctx: Ctx, partner_type: str) -> list[dict]:
    """Active organisations of an allowed counterpart type (name, type, state only)."""
    o = _my_org(ctx)
    if (o["type"], partner_type) not in FORWARD and (partner_type, o["type"]) not in FORWARD:
        raise ApiError("validation_failed", "This partner type is not a supported trading relationship.",
                       {"type": "?"})
    rows = [x for x in ctx.data.where("organizations", "type", "==", partner_type) if x.get("status") == "active"]
    return [{"id": x["id"], "name": x["name"], "type": x["type"], "stateCode": x.get("stateCode"),
             "city": x.get("city")} for x in sorted(rows, key=lambda x: x["id"])]


def request_link(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor

    def body():
        me = _my_org(ctx)
        other = ctx.org(str(req.get("counterpartyOrgId") or "").strip().upper())
        if other is None or other.get("status") != "active":
            raise ApiError("not_found", "Choose an approved organisation.", {"counterpartyOrgId": "?"})
        if other["id"] == me["id"]:
            raise ApiError("validation_failed", "An organisation cannot trade with itself.", {"counterpartyOrgId": "?"})
        if (me["type"], other["type"]) in FORWARD:
            seller, buyer = me, other
        elif (other["type"], me["type"]) in FORWARD:
            seller, buyer = other, me
        else:
            raise ApiError("invalid_role_pair",
                           f"A {me['type']} and a {other['type']} cannot have a direct supply link (allowed: "
                           "manufacturer → warehouse → distributor → pharmacy).")
        lid = link_id(seller["id"], buyer["id"])
        cur = ctx.get("supply_links", lid)
        if cur is not None and cur.get("active", True):
            raise ApiError("duplicate_link", f"{seller['name']} → {buyer['name']} is already active.")
        open_reqs = [r for r in ctx.data.where("supply_link_requests", "linkId", "==", lid) if r["status"] in REQ_OPEN]
        if open_reqs:
            raise ApiError("duplicate_request", f"Request {open_reqs[0]['id']} for this relationship is still open.")
        note = " ".join(str(req.get("note") or "").split())[:300] or None
        now = ctx.now()
        rid = ctx.data.next_id("SLR", 4)
        r = {"id": rid, "linkId": lid, "sellerOrgId": seller["id"], "buyerOrgId": buyer["id"],
             "requestedByOrgId": me["id"], "requestedBy": v.uid, "counterpartyOrgId": other["id"],
             "status": "requested", "note": note, "createdAt": now, "updatedAt": now,
             "history": [{"at": now, "by": v.uid, "byOrgId": me["id"], "action": "requested", "note": note}]}
        ctx.put("supply_link_requests", r)
        eid = ctx.event(v, f"Trading relationship requested ({rid}): {seller['name']} → {buyer['name']}",
                        "supply_link", lid, org_ids=[seller["id"], buyer["id"]])
        ctx.notify_org(other["id"], f"{me['name']} requests a supply relationship ({seller['name']} → {buyer['name']}). "
                                    "Accept or decline it under Trading partners.", f"/{other['type']}/partners")
        return {"request": _req_out(ctx, r), "auditEventId": eid}

    return once(ctx, "supply_link_request", req, body)


def _request(ctx: Ctx, rid: str) -> dict:
    r = ctx.get("supply_link_requests", str(rid or "").strip().upper())
    if r is None:
        raise ApiError("not_found", "Request not found.")
    return r


def respond_link(ctx: Ctx, rid: str, req: dict) -> dict:
    v = ctx.actor

    def body():
        me = _my_org(ctx)
        r = _request(ctx, rid)
        if me["id"] != r["counterpartyOrgId"]:
            raise ApiError("forbidden", "Only the counterparty organisation can accept or decline this request.")
        if r["status"] != "requested":
            raise ApiError("conflict", f"The request is '{REQ_LABELS[r['status']]}'.")
        decision = req.get("decision")
        if decision not in ("accept", "decline"):
            raise ApiError("validation_failed", "Choose accept or decline.", {"decision": "accept | decline"})
        note = " ".join(str(req.get("note") or "").split())[:300] or None
        if decision == "decline" and not note:
            raise ApiError("validation_failed", "Say why you decline.", {"note": "Required."})
        now = ctx.now()
        status = "counterparty_accepted" if decision == "accept" else "declined"
        r = {**r, "status": status, "updatedAt": now, **({"agreedAt": now, "agreedBy": v.uid} if status ==
                                                         "counterparty_accepted" else {}),
             "history": list(r["history"]) + [{"at": now, "by": v.uid, "byOrgId": me["id"], "action": status,
                                               "note": note}]}
        ctx.put("supply_link_requests", r)
        eid = ctx.event(v, f"Trading relationship {r['id']}: {REQ_LABELS[status].lower()}", "supply_link", r["linkId"],
                        org_ids=[r["sellerOrgId"], r["buyerOrgId"]])
        ctx.notify_org(r["requestedByOrgId"], f"{me['name']} {'accepted' if status != 'declined' else 'declined'} "
                                              f"trading request {r['id']}.",
                       f"/{(ctx.org(r['requestedByOrgId']) or {}).get('type', 'manufacturer')}/partners")
        if status == "counterparty_accepted":
            ctx.notify_regulators(f"Trading relationship {r['id']} was agreed by both organisations and waits for "
                                  "your authorisation.", "/regulator/partners")
        return {"request": _req_out(ctx, r), "auditEventId": eid}

    return once(ctx, "supply_link_respond", {**req, "requestId": rid}, body)


def withdraw_link_request(ctx: Ctx, rid: str, req: dict) -> dict:
    v = ctx.actor

    def body():
        me = _my_org(ctx)
        r = _request(ctx, rid)
        if me["id"] != r["requestedByOrgId"]:
            raise ApiError("forbidden", "Only the requesting organisation can withdraw the request.")
        if r["status"] not in REQ_OPEN:
            raise ApiError("conflict", f"The request is '{REQ_LABELS[r['status']]}'.")
        now = ctx.now()
        r = {**r, "status": "withdrawn", "updatedAt": now,
             "history": list(r["history"]) + [{"at": now, "by": v.uid, "byOrgId": me["id"], "action": "withdrawn"}]}
        ctx.put("supply_link_requests", r)
        ctx.event(v, f"Trading relationship request {r['id']} withdrawn", "supply_link", r["linkId"],
                  org_ids=[r["sellerOrgId"], r["buyerOrgId"]])
        return {"request": _req_out(ctx, r)}

    return once(ctx, "supply_link_withdraw", {**req, "requestId": rid}, body)


def authorize_link(ctx: Ctx, rid: str, req: dict) -> dict:
    v = ctx.actor
    if not v.is_regulator:
        raise ApiError("forbidden", "Only the demo regulator authorises trading relationships.")

    def body():
        r = _request(ctx, rid)
        if r["status"] != "counterparty_accepted":
            raise ApiError("counterparty_agreement_required",
                           "The counterparty has not accepted this request – a relationship is never activated "
                           "without the documented agreement of both organisations.")
        decision = req.get("decision")
        if decision not in ("authorize", "reject"):
            raise ApiError("validation_failed", "Choose authorize or reject.", {"decision": "authorize | reject"})
        reason = _reason(req)
        now = ctx.now()
        seller, buyer = ctx.org(r["sellerOrgId"]), ctx.org(r["buyerOrgId"])
        for o in (seller, buyer):
            if o is None or o.get("status") != "active":
                raise ApiError("not_eligible", "Both organisations must be active.")
        status = "authorized" if decision == "authorize" else "rejected"
        r = {**r, "status": status, "updatedAt": now, "decidedAt": now, "decidedBy": v.uid, "decisionReason": reason,
             "history": list(r["history"]) + [{"at": now, "by": v.uid, "action": status, "note": reason}]}
        ctx.put("supply_link_requests", r)
        link = None
        if status == "authorized":
            cur = ctx.get("supply_links", r["linkId"])
            if cur is not None and cur.get("active", True):
                raise ApiError("duplicate_link", "This relationship is already active.")
            version = int((cur or {}).get("version") or (1 if cur else 0)) + 1
            hist = list((cur or {}).get("history") or [])
            if cur is not None and not hist:
                hist.append({"version": version - 1, "origin": cur.get("origin", "seeded"),
                             "activeFrom": cur.get("effectiveAt"), "activeUntil": cur.get("deactivatedAt"),
                             "deactivationReason": cur.get("deactivationReason")})
            hist.append({"version": version, "requestId": r["id"], "agreedAt": r.get("agreedAt"),
                         "authorizedAt": now, "authorizedBy": v.uid, "activeFrom": now})
            link = {**(cur or {}), "id": r["linkId"], "sellerOrgId": r["sellerOrgId"], "buyerOrgId": r["buyerOrgId"],
                    "active": True, "version": version, "requestId": r["id"], "requestedByOrgId": r["requestedByOrgId"],
                    "agreedAt": r.get("agreedAt"), "authorizedAt": now, "authorizedBy": v.uid,
                    "authorizedByLabel": ctx.actor_label(v), "effectiveAt": now, "deactivatedAt": None,
                    "deactivationReason": None, "origin": "stage11_workflow", "history": hist,
                    "policy": "demo-supply-link-1.0"}
            if "seq" not in link:
                link["seq"] = 10**6 + int(r["id"].split("-")[1])
            ctx.put("supply_links", link, r["linkId"])
        eid = ctx.event(v, f"Trading relationship {r['id']} {status} by the demo regulator "
                           f"({seller['name']} → {buyer['name']}) – {reason}", "supply_link", r["linkId"],
                        org_ids=[seller["id"], buyer["id"]])
        for o in (seller, buyer):
            ctx.notify_org(o["id"], f"Trading relationship {seller['name']} → {buyer['name']}: "
                                    f"{'authorised – active now' if status == 'authorized' else 'rejected'} "
                                    "(academic demo).", f"/{o['type']}/partners")
        return {"request": _req_out(ctx, r), "link": _link_out(ctx, link) if link else None, "auditEventId": eid}

    return once(ctx, "supply_link_authorize", {**req, "requestId": rid}, body)


def deactivate_link(ctx: Ctx, lid: str, req: dict) -> dict:
    """Stops NEW orders / dispatches. Accepted orders, reservations, allocations and shipments that were authorised
    at the time continue (their recorded supplyAuthorization stays valid); nothing is cancelled automatically."""
    v = ctx.actor

    def body():
        link = ctx.get("supply_links", str(lid or "").strip().upper())
        if link is None:
            raise ApiError("not_found", "Supply link not found.")
        if not v.is_regulator and v.organizationId not in (link["sellerOrgId"], link["buyerOrgId"]):
            raise ApiError("forbidden", "Only the two organisations or the regulator can deactivate this link.")
        if not link.get("active", True):
            raise ApiError("conflict", "The link is already inactive.")
        reason = _reason(req)
        now = ctx.now()
        open_orders = [o for o in ctx.data.where("orders", "sellerOrgId", "==", link["sellerOrgId"])
                       if o["buyerOrgId"] == link["buyerOrgId"] and o["status"] not in D.ORDER_CLOSED]
        hist = list(link.get("history") or [])
        if not hist:
            hist.append({"version": int(link.get("version") or 1), "origin": link.get("origin", "seeded"),
                         "activeFrom": link.get("effectiveAt")})
        hist[-1] = {**hist[-1], "activeUntil": now, "deactivatedBy": v.uid, "deactivationReason": reason}
        upd = {**link, "active": False, "deactivatedAt": now, "deactivatedBy": v.uid, "deactivationReason": reason,
               "version": int(link.get("version") or 1), "history": hist,
               "openOrdersAtDeactivation": [o["id"] for o in open_orders]}
        ctx.put("supply_links", upd, link["id"] if link.get("id") else link_id(link["sellerOrgId"], link["buyerOrgId"]))
        eid = ctx.event(v, f"Supply link {upd.get('id')} deactivated – {reason}. New orders and dispatches are "
                           f"refused; {len(open_orders)} order(s) accepted before stay valid.", "supply_link",
                        upd.get("id"), org_ids=[link["sellerOrgId"], link["buyerOrgId"]])
        for oid in (link["sellerOrgId"], link["buyerOrgId"]):
            o = ctx.org(oid) or {}
            ctx.notify_org(oid, f"Supply link {upd.get('id')} was deactivated: {reason}", f"/{o.get('type', '')}/partners")
        return {"link": _link_out(ctx, upd), "openOrdersKept": upd["openOrdersAtDeactivation"], "auditEventId": eid}

    return once(ctx, "supply_link_deactivate", {**req, "linkId": lid}, body)


# ===================================================================== facilities and trucks (F)
def _facility_load(ctx: Ctx, fid: str) -> int:
    return sum(1 for p in ctx.data.where("packages", "custodianId", "==", fid)
               if p.get("custodianType") == "facility" and p.get("state") not in ("dispensed", "written_off"))


def update_facility(ctx: Ctx, fid: str, req: dict) -> dict:
    v = ctx.actor

    def body():
        f = ctx.facility(str(fid or "").strip().upper())
        if f is None:
            raise ApiError("not_found", "Facility not found.")
        if v.role not in ORG_ROLES or f.get("organizationId") != v.organizationId:
            raise ApiError("forbidden", "You can only manage your own organisation's facilities.")
        errors: dict = {}
        upd = dict(f)
        if "name" in req and req["name"] is not None:
            n = " ".join(str(req["name"]).split())
            if not 3 <= len(n) <= 80:
                errors["name"] = "3–80 characters."
            upd["name"] = n
        if "city" in req and req["city"] is not None:
            c = " ".join(str(req["city"]).split())
            if not 2 <= len(c) <= 60:
                errors["city"] = "2–60 characters."
            upd["city"] = c
        if "stateCode" in req and req["stateCode"] is not None:
            code = geo.normalize(str(req["stateCode"]))
            if code == geo.UNASSIGNED:
                errors["stateCode"] = "Choose a state or union territory from the list."
            upd["stateCode"] = code
        load = _facility_load(ctx, f["id"])
        if "capacityCartons" in req and req["capacityCartons"] is not None:
            cap = req["capacityCartons"]
            if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= 100_000:
                errors["capacityCartons"] = "A whole number from 1 to 100,000."
            elif cap < load:
                errors["capacityCartons"] = f"{load} cartons are stored here now – capacity cannot be lower."
            upd["capacityCartons"] = cap
        if "coldStorage" in req and req["coldStorage"] is not None:
            if not req["coldStorage"] and any(
                    ((ctx.batch(p["batchId"]) or {}).get("productSpec") or {}).get("requiresColdChain") or
                    (ctx.product((ctx.batch(p["batchId"]) or {}).get("productId")) or {}).get("storageProfileId")
                    == D.COLD_PROFILE
                    for p in ctx.data.where("packages", "custodianId", "==", f["id"])
                    if p.get("custodianType") == "facility" and p.get("state") not in ("dispensed", "written_off")):
                errors["coldStorage"] = "Cold-chain stock is stored here – cold storage cannot be switched off."
            upd["coldStorage"] = bool(req["coldStorage"])
        if "status" in req and req["status"] is not None:
            st = req["status"]
            if st not in ("active", "inactive"):
                errors["status"] = "active | inactive"
            elif st == "inactive" and load:
                errors["status"] = f"{load} cartons are stored here – move or receive them first."
            elif st == "inactive" and any(s["status"] in D.SHIPMENT_ACTIVE for k in ("sourceFacilityId",
                                                                                   "destinationFacilityId")
                                          for s in ctx.data.where("shipments", k, "==", f["id"])):
                errors["status"] = "A shipment to or from this facility is still open."
            upd["status"] = st
        if errors:
            raise ApiError("validation_failed", next(iter(errors.values())), errors)
        changed = [k for k in ("name", "city", "stateCode", "capacityCartons", "coldStorage", "status")
                   if upd.get(k) != f.get(k)]
        if not changed:
            raise ApiError("no_change", "Nothing changed.")
        now = ctx.now()
        upd["updatedAt"] = now
        upd["history"] = list(f.get("history") or []) + [
            {"at": now, "by": v.uid, "changes": {k: {"from": f.get(k), "to": upd.get(k)} for k in changed}}]
        ctx.put("facilities", upd)
        eid = ctx.event(v, f"Facility {f['id']} updated: {', '.join(changed)}", "facility", f["id"],
                        org_ids=[f["organizationId"]])
        return {"facility": {**project("facilities", upd), "coldStorage": upd.get("coldStorage"),
                             "status": upd.get("status", "active"), "history": upd["history"]}, "auditEventId": eid}

    return once(ctx, "facility_update", {**req, "facilityId": fid}, body)


def update_my_truck(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    if v.role != "driver":
        raise ApiError("forbidden", "Only a driver manages their own truck.")

    def body():
        d = ctx.driver(v.driverId)
        t = ctx.truck((d or {}).get("truckId"))
        if t is None or t.get("driverId") != v.driverId:
            raise ApiError("not_found", "No truck is registered to your driver profile.")
        busy = t.get("activeShipmentId") or any(
            a.get("status") in D.ALLOCATION_OPEN for a in ctx.data.where("allocations", "truckId", "==", t["id"]))
        errors: dict = {}
        upd = dict(t)
        if "vehicleType" in req and req["vehicleType"] is not None:
            vt = " ".join(str(req["vehicleType"]).split())
            if not 3 <= len(vt) <= 40:
                errors["vehicleType"] = "3–40 characters."
            upd["vehicleType"] = vt
        if "registrationNo" in req and req["registrationNo"] is not None:
            reg = str(req["registrationNo"]).strip().upper()
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9\-]{5,19}", reg):
                errors["registrationNo"] = "6–20 letters, digits or '-'."
            elif any(x["id"] != t["id"] for x in ctx.data.where("trucks", "registrationNo", "==", reg)):
                errors["registrationNo"] = "This registration number belongs to another truck."
            upd["registrationNo"] = reg
        if "capacityCartons" in req and req["capacityCartons"] is not None:
            cap = req["capacityCartons"]
            if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= D.MAX_CARTONS:
                errors["capacityCartons"] = f"A whole number from 1 to {D.MAX_CARTONS}."
            upd["capacityCartons"] = cap
        if "refrigerated" in req and req["refrigerated"] is not None:
            upd["refrigerated"] = bool(req["refrigerated"])
        changed = [k for k in ("vehicleType", "registrationNo", "capacityCartons", "refrigerated")
                   if upd.get(k) != t.get(k)]
        if busy and any(k in changed for k in ("capacityCartons", "refrigerated", "registrationNo")):
            errors["truck"] = ("The truck has an active job – capacity, refrigeration and registration can change "
                               "only after the delivery is complete.")
        if errors:
            raise ApiError("truck_busy" if "truck" in errors else "validation_failed", next(iter(errors.values())),
                           errors)
        if not changed:
            raise ApiError("no_change", "Nothing changed.")
        now = ctx.now()
        # profile edits never release, assign or deactivate the truck: 'available' / 'activeShipmentId' unchanged
        upd["updatedAt"] = now
        upd["history"] = list(t.get("history") or []) + [
            {"at": now, "by": v.uid, "changes": {k: {"from": t.get(k), "to": upd.get(k)} for k in changed}}]
        ctx.put("trucks", upd)
        eid = ctx.event(v, f"Truck {t['id']} profile updated: {', '.join(changed)}", "truck", t["id"],
                        org_ids=[], driver_ids=[v.driverId])
        return {"truck": {**project("trucks", upd), "history": upd["history"]}, "auditEventId": eid}

    return once(ctx, "truck_update", req, body)


# ===================================================================== synthetic registry (C)
def _registry_types() -> tuple[str, ...]:
    """Document categories the fictional sample generator can render (= the application's document types)."""
    from seed import documents as SD

    return tuple(sorted(SD.AUTHORITIES))


REGISTRY_TYPES = _registry_types()
REG_STATUSES = ("listed", "expired", "withdrawn")
WATERMARK = "SAMPLE — ACADEMIC DEMO — NOT VALID FOR OFFICIAL USE"


def _regulator(ctx: Ctx, what: str) -> None:
    if not ctx.actor.is_regulator:
        raise ApiError("forbidden", f"Only the demo regulator can {what} (organisations can never create or edit "
                                    "the registry entries their own documents are compared with).")


def registry_out(r: dict) -> dict:
    """Never returns the evaluation answers (groundTruth / expectedOutcome)."""
    return {k: r.get(k) for k in ("id", "referenceNumber", "typeCode", "registryName", "holderName", "holderReference",
                                  "issuedAt", "expiresAt", "registryStatus", "fictional", "createdAt", "createdBy",
                                  "updatedAt", "revision", "history", "origin", "note")}


def list_registry(ctx: Ctx, q: str | None = None) -> dict:
    _regulator(ctx, "view the synthetic registry")
    rows = ctx.data.all("reference_registry")
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in " ".join(str(r.get(k) or "") for k in ("id", "referenceNumber", "holderName",
                                                                                "holderReference")).lower()]
    return {"items": [registry_out(r) for r in sorted(rows, key=lambda r: r["id"])], "types": list(REGISTRY_TYPES),
            "statuses": list(REG_STATUSES),
            "label": "Synthetic academic registry – fictional entries for OCR demonstrations, not a government "
                     "register."}


def _day(v, key: str, errors: dict) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v)[:10])
        return d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        errors[key] = "Date as YYYY-MM-DD."
        return None


def _registry_fields(ctx: Ctx, req: dict, cur: dict | None) -> dict:
    errors: dict = {}
    m = {**(cur or {}), **{k: req[k] for k in ("typeCode", "referenceNumber", "holderName", "holderReference",
                                               "issuingAuthority", "issuedAt", "expiresAt", "registryStatus")
                           if req.get(k) is not None}}
    if m.get("typeCode") not in REGISTRY_TYPES:
        errors["typeCode"] = "Choose a document category."
    ref = str(m.get("referenceNumber") or "").strip().upper()
    if not re.fullmatch(r"DEMO-[A-Z0-9\-]{3,30}", ref):
        errors["referenceNumber"] = "A fictional reference starting with DEMO- (e.g. DEMO-MFG-LIC-0901)."
    holder = " ".join(str(m.get("holderName") or "").split())
    if not 3 <= len(holder) <= 100:
        errors["holderName"] = "3–100 characters."
    holder_ref = str(m.get("holderReference") or "").strip().upper()
    if holder_ref and ctx.org(holder_ref) is None and ctx.driver(holder_ref) is None:
        errors["holderReference"] = "An organisation or driver ID of this application (or leave empty)."
    auth = " ".join(str(m.get("issuingAuthority") or m.get("registryName") or "").split())
    if "fictional" not in auth.lower() and "demo" not in auth.lower():
        errors["issuingAuthority"] = "Use a clearly fictional authority name (containing 'Demo' or 'fictional')."
    issued = m["issuedAt"] if isinstance(m.get("issuedAt"), datetime) else _day(m.get("issuedAt"), "issuedAt", errors)
    expires = m["expiresAt"] if isinstance(m.get("expiresAt"), datetime) else _day(m.get("expiresAt"), "expiresAt",
                                                                                   errors)
    if issued and expires and expires <= issued:
        errors["expiresAt"] = "Must be after the issue date."
    status = m.get("registryStatus") or "listed"
    if status not in REG_STATUSES:
        errors["registryStatus"] = "listed | expired | withdrawn"
    if errors:
        raise ApiError("validation_failed", next(iter(errors.values())), errors)
    return {"typeCode": m["typeCode"], "referenceNumber": ref, "holderName": holder, "holderReference": holder_ref or None,
            "registryName": auth, "issuedAt": issued, "expiresAt": expires, "registryStatus": status}


def create_registry_entry(ctx: Ctx, req: dict) -> dict:
    _regulator(ctx, "create synthetic registry entries")
    v = ctx.actor

    def body():
        f = _registry_fields(ctx, req, None)
        dup = ctx.data.where("reference_registry", "referenceNumber", "==", f["referenceNumber"])
        if dup:
            raise ApiError("duplicate_reference", f"{f['referenceNumber']} is already in the registry ({dup[0]['id']}).",
                           {"referenceNumber": "Use another fictional number."})
        now = ctx.now()
        rid = fresh_id(ctx, "reference_registry", "REGX", "REG-ADM-", 4)
        r = {"id": rid, **f, "fictional": True, "origin": "regulator_registry_admin", "revision": 1, "createdAt": now,
             "createdBy": v.uid, "updatedAt": now,
             "note": "Synthetic academic registry entry created by the demo regulator. Not a government record.",
             "history": [{"revision": 1, "at": now, "by": v.uid, "action": "created", "values": _hist_values(f)}]}
        ctx.put("reference_registry", r)
        eid = ctx.event(v, f"Synthetic registry entry {rid} created ({f['referenceNumber']}, {f['holderName']})",
                        "reference_registry", rid, org_ids=[f["holderReference"]] if f["holderReference"] and
                        ctx.org(f["holderReference"]) else [])
        return {"entry": registry_out(r), "auditEventId": eid}

    return once(ctx, "registry_create", req, body)


def _hist_values(f: dict) -> dict:
    return {k: (v.date().isoformat() if isinstance(v, datetime) else v) for k, v in f.items()}


def update_registry_entry(ctx: Ctx, rid: str, req: dict) -> dict:
    _regulator(ctx, "edit synthetic registry entries")
    v = ctx.actor

    def body():
        cur = ctx.get("reference_registry", str(rid or "").strip())
        if cur is None:
            raise ApiError("not_found", "Registry entry not found.")
        reason = _reason(req)
        f = _registry_fields(ctx, req, cur)
        if f["referenceNumber"] != cur.get("referenceNumber") and \
                ctx.data.where("reference_registry", "referenceNumber", "==", f["referenceNumber"]):
            raise ApiError("duplicate_reference", "That reference number is already used.")
        changed = [k for k in f if f[k] != cur.get(k)]
        if not changed:
            raise ApiError("no_change", "Nothing changed.")
        now = ctx.now()
        rev = int(cur.get("revision") or 1) + 1
        hist = list(cur.get("history") or [])
        if not hist:
            hist.append({"revision": rev - 1, "at": cur.get("createdAt"), "action": "seeded",
                         "values": _hist_values({k: cur.get(k) for k in f})})
        hist.append({"revision": rev, "at": now, "by": v.uid, "action": "revised", "fields": changed, "reason": reason,
                     "values": _hist_values(f)})
        upd = {**cur, **f, "revision": rev, "updatedAt": now, "history": hist}
        ctx.put("reference_registry", upd)
        eid = ctx.event(v, f"Synthetic registry entry {cur['id']} revised ({', '.join(changed)}) – {reason}",
                        "reference_registry", cur["id"], org_ids=[])
        return {"entry": registry_out(upd), "auditEventId": eid}

    return once(ctx, "registry_update", {**req, "entryId": rid}, body)


def sample_document(ctx: Ctx, rid: str, fmt: str = "pdf") -> tuple[bytes, str, str]:
    """A watermarked fictional sample file for a registry entry (reuses the Stage 4/9 generator)."""
    _regulator(ctx, "generate sample documents")
    r = ctx.get("reference_registry", str(rid or "").strip())
    if r is None:
        raise ApiError("not_found", "Registry entry not found.")
    from seed import documents as SD

    spec = SD.SampleSpec(key=f"registry-{r['id']}".lower(), type_code=r["typeCode"], number=r["referenceNumber"],
                         holder=r["holderName"], holder_ref=r.get("holderReference") or "applicant",
                         issued=r["issuedAt"], expires=r["expiresAt"], variant="valid", fmt=fmt)
    data, mime = SD.render(spec)
    return data, mime, SD.file_name(spec)


# ===================================================================== setup checklist (B)
def setup_checklist(ctx: Ctx) -> dict:
    v = ctx.actor
    role = v.role
    items: list[dict] = []

    def add(key, label, done, route, hint):
        items.append({"key": key, "label": label, "done": bool(done), "route": route, "hint": hint})

    if role == "regulator":
        return {"role": role, "items": [], "complete": True}
    if role == "driver":
        d = ctx.driver(v.driverId) or {}
        t = ctx.truck(d.get("truckId")) or {}
        docs = ctx.data.where("documents", "ownerId", "==", d.get("id") or "-")
        add("profile", "Driver profile and fictional licence reference", d.get("demoLicenseRef"), "/driver/truck",
            "Saved during registration.")
        add("documents", "Fictional driving documents uploaded", docs, "/driver/documents",
            "Upload the sample driving licence (and vehicle papers if requested).")
        add("truck", "Truck details, capacity and refrigeration", t.get("registrationNo") and t.get("capacityCartons"),
            "/driver/truck", "Edit them on My truck while no delivery is active.")
        add("duty", "On duty (available for jobs)", d.get("available"), "/driver/truck",
            "Switch yourself on duty when you are ready to accept transport requests.")
    else:
        o = ctx.org(v.organizationId) or {}
        facs = ctx.facilities_of(o.get("id"))
        docs = ctx.data.where("documents", "ownerId", "==", o.get("id") or "-")
        links = [l for l in ctx.data.where("supply_links", "sellerOrgId", "==", o.get("id") or "-") +
                 ctx.data.where("supply_links", "buyerOrgId", "==", o.get("id") or "-") if l.get("active", True)]
        add("profile", "Organisation profile approved", o.get("status") == "active", f"/{role}/dashboard",
            "The demo regulator approves the account application.")
        add("facility", "Facility details (state, capacity, storage)", facs and facs[0].get("stateCode"),
            f"/{role}/partners", "Check or edit your facility under Trading partners → My facility.")
        add("documents", "Applicable documents uploaded", docs, f"/{role}/documents",
            "Upload your fictional licence / certificate samples.")
        if role == "manufacturer":
            prods = [p for p in ctx.data.where("products", "manufacturerId", "==", o.get("id") or "-")
                     if p.get("status", "active") == "active"]
            add("products", "At least one active product", prods, "/manufacturer/products",
                "Create a fictional product and activate it.")
        partner_types = sorted({b for a, b in FORWARD if a == role} | {a for a, b in FORWARD if b == role})
        add("links", "Authorised trading partners (" + ", ".join(partner_types) + ")", links, f"/{role}/partners",
            "Request a relationship; the partner accepts and the demo regulator authorises it.")
        if role == "pharmacy":
            pts = ctx.data.where("patients", "pharmacyOrgId", "==", o.get("id") or "-")
            add("patients", "Fictional patients and synthetic prescriptions", pts, "/pharmacy/patients",
                "Add a fictional patient; prescriptions are synthetic fixtures.")
    done = sum(1 for i in items if i["done"])
    return {"role": role, "items": items, "done": done, "total": len(items), "complete": done == len(items),
            "next": next((i for i in items if not i["done"]), None)}
