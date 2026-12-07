"""Stage 4 – account onboarding (pending users) and regulator account review.

Account states stay exactly ``pending`` / ``active`` / ``suspended`` (blueprint
§14). The review workflow lives in a separate record,
``account_applications/{uid}``, whose ``status`` is one of:

``draft`` → ``submitted`` → ``approved``            (user becomes ``active``)
                         → ``correction_requested`` → ``submitted`` …
                         → ``rejected``            (user becomes ``suspended``)

The server creates and links every organisation, facility, driver and truck
record itself. A request can never name an existing organisation / driver ID,
so nobody can join someone else's organisation.
"""

from __future__ import annotations

import re

from . import domain as D
from .documents import (DOCUMENT_TYPES, ORG_ROLES, display_status, document_json, fresh_id, is_current, is_expired,
                        owner_info, raise_alert, required_types, type_code_of, types_for_role)
from .errors import ApiError
from .operations import Actor, Ctx, once, require_role
from .records import project

ORG_PREFIX = {"manufacturer": "M", "warehouse": "W", "distributor": "D", "pharmacy": "P"}
DEFAULT_CAPACITY = {"manufacturer": 500, "warehouse": 2000, "distributor": 600, "pharmacy": 60}
EDITABLE = ("draft", "correction_requested")
APP_LABELS = {"draft": "Not submitted yet", "submitted": "Submitted – waiting for the regulator",
              "correction_requested": "Correction requested", "approved": "Approved", "rejected": "Rejected"}


def _app(ctx: Ctx, uid: str) -> dict | None:
    return ctx.get("account_applications", uid)


def new_application(ctx: Ctx, profile: dict) -> dict:
    now = ctx.now()
    return {"uid": profile["uid"], "id": ctx.data.next_id("APP", 2),
            "role": profile["role"], "status": "draft", "applicantName": profile["displayName"],
            "email": profile["email"], "organizationId": None, "facilityId": None, "driverId": None, "truckId": None,
            "details": {}, "createdAt": now, "updatedAt": now, "submittedAt": None, "decidedAt": None,
            "decidedBy": None, "decidedByLabel": None, "decisionRemarks": None, "submissionCount": 0,
            "history": [{"at": now, "action": "registered", "by": profile["uid"], "byLabel": profile["displayName"],
                         "remarks": None}]}


def ensure_application(ctx: Ctx, profile: dict) -> dict:
    app = _app(ctx, profile["uid"])
    if app is None:
        app = new_application(ctx, profile)
        ctx.put("account_applications", app, profile["uid"])
    return app


def _history(app: dict, ctx: Ctx, v: Actor, action: str, remarks: str | None = None) -> list[dict]:
    return [*app.get("history", []), {"at": ctx.now(), "action": action, "by": v.uid,
                                      "byLabel": v.displayName or ctx.actor_label(v), "remarks": remarks}]


# ===================================================================== checklists


def owner_id_of(profile: dict) -> str | None:
    return profile.get("driverId") if profile["role"] == "driver" else profile.get("organizationId")


def owner_documents(ctx: Ctx, owner_id: str | None) -> list[dict]:
    if not owner_id:
        return []
    return sorted(ctx.data.where("documents", "ownerId", "==", owner_id), key=lambda d: d["id"])


def checklist(ctx: Ctx, role: str, owner_id: str | None) -> list[dict]:
    docs = [d for d in owner_documents(ctx, owner_id) if is_current(d)]
    out = []
    for t in types_for_role(role):
        mine = [d for d in docs if type_code_of(d) == t["code"]]
        latest = mine[-1] if mine else None
        state = display_status(latest, ctx.today) if latest else "missing"
        out.append({"typeCode": t["code"], "label": t["label"], "required": t["required"], "state": state,
                    "document": document_json(ctx, latest) if latest else None,
                    "uploaded": latest is not None and state not in ("rejected", "correction_requested", "expired"),
                    "accepted": state == "accepted_for_demo"})
    return out


def _details_complete(ctx: Ctx, profile: dict) -> list[str]:
    missing = []
    if profile["role"] == "driver":
        d = ctx.driver(profile.get("driverId"))
        if d is None or ctx.truck(d.get("truckId")) is None:
            missing.append("Save your driver and truck details (step 1).")
    elif profile["role"] in ORG_ROLES:
        o = ctx.org(profile.get("organizationId"))
        if o is None or not ctx.facilities_of(o["id"]):
            missing.append("Save your organisation and facility details (step 1).")
    return missing


def submit_blockers(ctx: Ctx, profile: dict) -> list[str]:
    missing = _details_complete(ctx, profile)
    for item in checklist(ctx, profile["role"], owner_id_of(profile)):
        if item["required"] and not item["uploaded"]:
            missing.append(f"Upload your {item['label']}" + (" again (a correction was requested)."
                                                             if item["state"] in ("correction_requested", "rejected")
                                                             else " (expired – upload a renewed one)."
                                                             if item["state"] == "expired" else "."))
    return missing


def approval_blockers(ctx: Ctx, uid: str) -> list[str]:
    profile = ctx.get("users", uid)
    app = _app(ctx, uid)
    if profile is None or app is None:
        return ["The application does not exist."]
    out = []
    if profile["status"] != "pending":
        out.append(f"The account is {profile['status']}, not pending.")
    if profile["role"] != app["role"] or profile["role"] not in D.PUBLIC_ROLES:
        out.append("The requested role is not valid.")
    if profile["role"] == "driver":
        d = ctx.driver(profile.get("driverId"))
        t = ctx.truck((d or {}).get("truckId"))
        if d is None or d.get("userId") != uid:
            out.append("No driver record is linked to this applicant.")
        if t is None or t.get("driverId") != (d or {}).get("id"):
            out.append("No truck is linked to this driver.")
    else:
        o = ctx.org(profile.get("organizationId"))
        if o is None or o.get("applicantUid") != uid or o.get("type") != profile["role"]:
            out.append("No organisation created by this applicant is linked to the account.")
        elif not ctx.facilities_of(o["id"]):
            out.append("The organisation has no facility.")
    for item in checklist(ctx, profile["role"], owner_id_of(profile)):
        if item["required"] and not item["accepted"]:
            out.append(f"{item['label']}: must be accepted for the demo first (now: "
                       f"{'missing' if item['state'] == 'missing' else item['state'].replace('_', ' ')}).")
    return out


# ===================================================================== pending user: view + profile + submit


def onboarding_view(ctx: Ctx, profile: dict) -> dict:
    app = _app(ctx, profile["uid"])
    role = profile["role"]
    owner = owner_id_of(profile)
    status = (app or {}).get("status", "draft")
    org = ctx.org(profile.get("organizationId")) if role in ORG_ROLES else None
    fac = ctx.facilities_of(org["id"])[0] if org and ctx.facilities_of(org["id"]) else None
    drv = ctx.driver(profile.get("driverId")) if role == "driver" else None
    trk = ctx.truck((drv or {}).get("truckId")) if drv else None
    editable = profile["status"] == "pending" and status in EDITABLE
    blockers = submit_blockers(ctx, profile) if profile["status"] == "pending" else []
    return {
        "user": project("users", profile),
        "application": application_json(app) if app else None,
        "applicationStatus": status,
        "applicationLabel": APP_LABELS[status],
        "organization": project("organizations", org),
        "facility": project("facilities", fac),
        "driver": project("drivers", drv),
        "truck": project("trucks", trk),
        "registrationDetails": {str(k): str(v) for k, v in (profile.get("registration") or {}).items()},
        "documentTypes": types_for_role(role),
        "checklist": checklist(ctx, role, owner),
        "documents": [document_json(ctx, d) for d in owner_documents(ctx, owner)],
        "canEdit": editable,
        "canSubmit": editable and not blockers,
        "missing": blockers,
        "states": [{"code": c, "name": n} for c, n in D.STATE_NAMES.items()],
    }


def _clean(value, field, errors, lo, hi, pattern=None, upper=False, hint=None):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if upper:
        text = text.upper()
    if not lo <= len(text) <= hi or (pattern and not re.fullmatch(pattern, text)):
        errors[field] = hint or f"{lo}–{hi} characters."
    return text


def save_profile(ctx: Ctx, profile: dict, req: dict) -> dict:
    """Creates or updates the applicant's own organisation + facility, or driver + truck."""
    v = ctx.actor
    uid = profile["uid"]
    profile = ctx.get("users", uid)  # transactional read
    if profile["status"] != "pending":
        raise ApiError("application_locked", "Only pending accounts complete an application.")
    app = ensure_application(ctx, profile)
    if app["status"] not in EDITABLE:
        raise ApiError("application_locked", "Your application is with the reviewer. You can change it again if a "
                                             "correction is requested.")
    role = profile["role"]
    errors: dict[str, str] = {}
    from . import geo

    state = geo.normalize(str(req.get("stateCode") or ""))      # Stage 11: canonical psc-1 code (aliases mapped)
    if state not in D.STATE_NAMES:
        errors["stateCode"] = "Choose a state from the list."
    now = ctx.now()
    if role == "driver":
        licence = _clean(req.get("licenceRef"), "licenceRef", errors, 3, 40, r"[A-Z0-9][A-Z0-9\-/]*", True,
                         "Fictional driving licence reference, e.g. DEMO-DL-0101.")
        reg = _clean(req.get("truckRegistrationNo"), "truckRegistrationNo", errors, 6, 20, r"[A-Z0-9][A-Z0-9\-]*",
                     True, "e.g. MH-12-DEMO-0101 (letters, digits and '-').")
        vtype = _clean(req.get("vehicleType"), "vehicleType", errors, 3, 40)
        cap = req.get("capacityCartons")
        if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= D.MAX_CARTONS:
            errors["capacityCartons"] = f"A whole number from 1 to {D.MAX_CARTONS}."
        refrigerated = bool(req.get("refrigerated"))
        if not errors:
            clash = [t for t in ctx.data.where("trucks", "registrationNo", "==", reg)
                     if t.get("driverId") != profile.get("driverId")]
            if clash:
                errors["truckRegistrationNo"] = "This registration number is already registered to another truck."
        if errors:
            raise ApiError("validation_failed", next(iter(errors.values())), errors)
        drv = ctx.driver(profile.get("driverId"))
        if drv is None:
            did = fresh_id(ctx, "drivers", "DRV", "DRV-", 2)
            tid = fresh_id(ctx, "trucks", "TRK", "TRK-", 2)
            drv = {"id": did, "userId": uid, "displayName": profile["displayName"], "verificationStatus": "submitted",
                   "available": False, "truckId": tid, "createdAt": now, "applicantUid": uid,
                   "seq": 10**6 + int(did.split("-")[1])}
            truck = {"id": tid, "driverId": did, "available": False, "activeShipmentId": None, "createdAt": now,
                     "seq": 10**6 + int(tid.split("-")[1])}
        else:
            truck = ctx.truck(drv["truckId"]) or {"id": drv["truckId"], "driverId": drv["id"], "available": False,
                                                  "activeShipmentId": None, "createdAt": now}
        drv = {**drv, "demoLicenseRef": licence, "stateCode": state, "displayName": profile["displayName"],
               "updatedAt": now}
        truck = {**truck, "registrationNo": reg, "vehicleType": vtype, "capacityCartons": cap,
                 "refrigerated": refrigerated, "updatedAt": now}
        ctx.put("drivers", drv)
        ctx.put("trucks", truck)
        profile = {**profile, "driverId": drv["id"], "updatedAt": now}
        app = {**app, "driverId": drv["id"], "truckId": truck["id"],
               "details": {"licenceRef": licence, "stateCode": state, "truckRegistrationNo": reg,
                           "vehicleType": vtype, "capacityCartons": cap, "refrigerated": refrigerated}}
        org_ids, driver_ids = [], [drv["id"]]
    elif role in ORG_ROLES:
        name = _clean(req.get("organizationName"), "organizationName", errors, 3, 80)
        ref = _clean(req.get("registrationRef"), "registrationRef", errors, 3, 40, r"[A-Z0-9][A-Z0-9\-/]*", True,
                     "Fictional registration reference, e.g. DEMO-MFG-0103.")
        city = _clean(req.get("city"), "city", errors, 2, 60)
        fac_name = _clean(req.get("facilityName"), "facilityName", errors, 3, 80)
        cap = req.get("capacityCartons", DEFAULT_CAPACITY[role])
        if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= 100_000:
            errors["capacityCartons"] = "A whole number from 1 to 100,000."
        if not errors:
            clash = [o for o in ctx.data.where("organizations", "registrationRef", "==", ref)
                     if o["id"] != profile.get("organizationId")]
            if clash:
                errors["registrationRef"] = "This registration reference belongs to another organisation."
        if errors:
            raise ApiError("validation_failed", next(iter(errors.values())), errors)
        org = ctx.org(profile.get("organizationId"))
        if org is not None and org.get("applicantUid") != uid:
            raise ApiError("forbidden", "This account is linked to an organisation it did not create.")
        letter = ORG_PREFIX[role]
        if org is None:
            oid = fresh_id(ctx, "organizations", f"ORG-{letter}", f"ORG-{letter}", 2)
            org = {"id": oid, "type": role, "status": "pending", "applicantUid": uid, "createdAt": now,
                   "seq": 10**6 + int(oid[-2:])}
        org = {**org, "name": name, "registrationRef": ref, "stateCode": state, "city": city, "updatedAt": now}
        facs = ctx.facilities_of(org["id"])
        fac = facs[0] if facs else {"id": fresh_id(ctx, "facilities", f"FAC-{letter}", f"FAC-{letter}", 2),
                                    "organizationId": org["id"], "createdAt": now}
        fac = {**fac, "name": fac_name, "stateCode": state, "city": city, "capacityCartons": cap, "updatedAt": now,
               "seq": fac.get("seq", 10**6 + int(fac["id"][-2:]))}
        ctx.put("organizations", org)
        ctx.put("facilities", fac)
        profile = {**profile, "organizationId": org["id"], "updatedAt": now}
        app = {**app, "organizationId": org["id"], "facilityId": fac["id"],
               "details": {"organizationName": name, "registrationRef": ref, "stateCode": state, "city": city,
                           "facilityName": fac_name, "capacityCartons": cap}}
        org_ids, driver_ids = [org["id"]], []
    else:
        raise ApiError("forbidden", "This role has no application.")
    app = {**app, "updatedAt": now, "history": _history(app, ctx, v, "details_saved")}
    ctx.put("users", profile, uid)
    ctx.put("account_applications", app, uid)
    ctx.event(v, f"Saved {D.ROLE_LABELS[role].lower()} application details", "account_application", uid,
              org_ids=org_ids, driver_ids=driver_ids)
    return onboarding_view(ctx, profile)


def submit_application(ctx: Ctx, profile: dict, req: dict) -> dict:
    v = ctx.actor
    uid = profile["uid"]

    def body():
        p = ctx.get("users", uid)
        if p["status"] != "pending":
            raise ApiError("application_locked", "Only pending accounts can submit an application.")
        app = ensure_application(ctx, p)
        if app["status"] not in EDITABLE:
            raise ApiError("application_locked", f"The application is already {APP_LABELS[app['status']].lower()}.")
        blockers = submit_blockers(ctx, p)
        if blockers:
            raise ApiError("application_incomplete", "Not ready to submit: " + " ".join(blockers))
        now = ctx.now()
        count = int(app.get("submissionCount", 0)) + 1
        app = {**app, "status": "submitted", "submittedAt": now, "updatedAt": now, "submissionCount": count,
               "history": _history(app, ctx, v, "submitted" if count == 1 else "resubmitted")}
        ctx.put("account_applications", app, uid)
        owner = owner_info(ctx, owner_id_of(p))
        orgs, drivers = ([owner["id"]], []) if owner["type"] == "organization" else ([], [owner["id"]])
        eid = ctx.event(v, f"{'Submitted' if count == 1 else 'Resubmitted'} a {D.ROLE_LABELS[p['role']].lower()} "
                           f"account application ({app['id']})", "account_application", uid,
                        org_ids=orgs, driver_ids=drivers)
        ctx.notify_regulators(f"{'New' if count == 1 else 'Updated'} account application {app['id']}: "
                              f"{p['displayName']} ({D.ROLE_LABELS[p['role']]}, {owner['name']}).",
                              f"/regulator/applications/{uid}")
        raise_alert(ctx, dedupe_key=f"application:{uid}:{count}", title="New account application",
                    description=f"{owner['name']} applied for a {D.ROLE_LABELS[p['role']].lower()} account "
                                f"({app['id']}). Review the documents and decide.",
                    severity="low", entity_type="account_application", entity_id=uid, org_ids=orgs,
                    driver_ids=drivers, state_code=owner.get("stateCode"))
        return {"application": application_json(app), "auditEventId": eid}

    return once(ctx, "submit_application", req, body)


# ===================================================================== regulator


def application_json(app: dict) -> dict:
    keys = ["uid", "id", "role", "status", "applicantName", "email", "organizationId", "facilityId", "driverId",
            "truckId", "details", "createdAt", "updatedAt", "submittedAt", "decidedAt", "decidedBy", "decidedByLabel",
            "decisionRemarks", "submissionCount", "history"]
    out = {k: app.get(k) for k in keys}
    out["details"] = out["details"] or {}
    out["history"] = out["history"] or []
    out["submissionCount"] = int(out["submissionCount"] or 0)
    out["statusLabel"] = APP_LABELS.get(app["status"], app["status"])
    return out


def _summary(ctx: Ctx, app: dict) -> dict:
    profile = ctx.get("users", app["uid"]) or {}
    owner_id = owner_id_of(profile) if profile else None
    items = checklist(ctx, app["role"], owner_id)
    out = application_json(app)
    out["accountStatus"] = profile.get("status")
    out["ownerName"] = owner_info(ctx, owner_id)["name"] if owner_id else None
    out["requiredDocuments"] = len([i for i in items if i["required"]])
    out["acceptedDocuments"] = len([i for i in items if i["required"] and i["accepted"]])
    out["documentsToReview"] = len([i for i in items if i["document"] and i["state"] in ("submitted", "under_review")])
    return out


def list_applications(ctx: Ctx, status: str | None = None, role: str | None = None, q: str | None = None) -> list[dict]:
    require_role(ctx.actor, "regulator", "review account applications")
    out = []
    for app in ctx.data.all("account_applications"):
        if status and app["status"] != status:
            continue
        if role and app["role"] != role:
            continue
        s = _summary(ctx, app)
        if q and q.strip().lower() not in " ".join(str(x or "") for x in (s["id"], s["applicantName"], s["email"],
                                                                         s["ownerName"])).lower():
            continue
        out.append(s)
    order = {"submitted": 0, "correction_requested": 1, "draft": 2, "approved": 3, "rejected": 4}
    out.sort(key=lambda s: (order.get(s["status"], 9), -(s["submittedAt"] or s["createdAt"]).timestamp(), s["uid"]))
    return out


def application_detail(ctx: Ctx, uid: str) -> dict | None:
    require_role(ctx.actor, "regulator", "review account applications")
    app = _app(ctx, uid)
    profile = ctx.get("users", uid)
    if app is None or profile is None:
        return None
    view = onboarding_view(ctx, profile)
    view["application"] = _summary(ctx, app)
    view["approvalBlockers"] = approval_blockers(ctx, uid) if app["status"] == "submitted" else []
    view["canDecide"] = app["status"] in ("submitted", "correction_requested")
    view["canApprove"] = app["status"] == "submitted" and not view["approvalBlockers"]
    return view


def decide_application(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "regulator", "decide account applications")

    def body():
        uid = str(req.get("uid") or "")
        app = _app(ctx, uid)
        profile = ctx.get("users", uid)
        if app is None or profile is None:
            raise ApiError("not_found", "Application not found.")
        decision = req.get("decision")
        if decision not in ("approve", "request_correction", "reject"):
            raise ApiError("validation_failed", "Choose a decision.",
                           {"decision": "approve, request_correction or reject."})
        remarks = " ".join(str(req.get("remarks") or "").split())
        if decision != "approve" and len(remarks) < 5:
            raise ApiError("validation_failed", "Explain the reason to the applicant (at least 5 characters).",
                           {"remarks": "Required for this decision."})
        if len(remarks) > 500:
            raise ApiError("validation_failed", "Remarks can be at most 500 characters.", {"remarks": "Too long."})
        if app["status"] in ("approved", "rejected"):
            raise ApiError("application_already_decided",
                           f"This application was already {app['status']} by {app.get('decidedByLabel') or 'a reviewer'}.")
        allowed = {"approve": ("submitted",), "request_correction": ("submitted",),
                   "reject": ("submitted", "correction_requested")}[decision]
        if app["status"] not in allowed:
            raise ApiError("application_not_submitted",
                           f"The application is {APP_LABELS[app['status']].lower()}; this decision is not possible now.")
        now = ctx.now()
        owner_id = owner_id_of(profile)
        owner = owner_info(ctx, owner_id) if owner_id else {"type": "none", "id": None, "name": profile["displayName"]}
        orgs, drivers = ([owner["id"]], []) if owner["type"] == "organization" else (
            ([], [owner["id"]]) if owner["type"] == "driver" else ([], []))
        if decision == "approve":
            blockers = approval_blockers(ctx, uid)
            if blockers:
                raise ApiError("application_incomplete", "Cannot approve yet: " + " ".join(blockers))
            profile = {**profile, "status": "active", "updatedAt": now, "approvedAt": now, "approvedBy": v.uid}
            if profile["role"] == "driver":
                d = ctx.driver(profile["driverId"])
                lic = next((x for x in owner_documents(ctx, d["id"]) if is_current(x)
                            and type_code_of(x) == "driving_licence"), None)
                ctx.put("drivers", {**d, "verificationStatus": (lic or {}).get("status", "under_review"),
                                    "available": False, "updatedAt": now})
                t = ctx.truck(d["truckId"])
                ctx.put("trucks", {**t, "available": True, "updatedAt": now})
            else:
                o = ctx.org(profile["organizationId"])
                ctx.put("organizations", {**o, "status": "active", "updatedAt": now})
            new_status, msg = "approved", ("Your account was approved for the demo. Refresh your account status to "
                                            "open your dashboard.")
        elif decision == "request_correction":
            new_status, msg = "correction_requested", f"Correction requested for your application: {remarks}"
        else:
            profile = {**profile, "status": "suspended", "updatedAt": now}
            if profile["role"] in ORG_ROLES:
                o = ctx.org(profile.get("organizationId"))
                if o and o.get("applicantUid") == uid and o["status"] == "pending":
                    ctx.put("organizations", {**o, "status": "suspended", "updatedAt": now})
            new_status, msg = "rejected", f"Your application was rejected: {remarks}"
        app = {**app, "status": new_status, "updatedAt": now, "decidedAt": now if new_status != "correction_requested"
               else app.get("decidedAt"), "decidedBy": v.uid, "decidedByLabel": ctx.actor_label(v),
               "decisionRemarks": remarks or None,
               "history": _history(app, ctx, v, {"approved": "approved", "rejected": "rejected",
                                                 "correction_requested": "correction_requested"}[new_status],
                                   remarks or None)}
        ctx.put("account_applications", app, uid)
        ctx.put("users", profile, uid)
        eid = ctx.event(v, f"Account application {app['id']} ({profile['displayName']}): "
                           f"{APP_LABELS[new_status]}" + (f" – {remarks}" if remarks else ""),
                        "account_application", uid, org_ids=orgs, driver_ids=drivers)
        ctx.notify(uid, msg, "/account-status" if new_status != "approved" else D_HOME.get(profile["role"], "/"))
        if new_status != "correction_requested":
            for a in ctx.data.where("alerts", "entityId", "==", uid):
                if a.get("entityType") == "account_application" and a["status"] != "resolved":
                    ctx.put("alerts", {**a, "status": "resolved", "statusChangedAt": now, "statusChangedBy": v.uid})
        return {"application": application_json(app), "user": project("users", profile), "auditEventId": eid}

    return once(ctx, "decide_application", req, body)


D_HOME = {r: f"/{r}/dashboard" for r in D.PUBLIC_ROLES}


def document_type_label(code: str) -> str:
    return DOCUMENT_TYPES[code]["label"]


__all__ = ["onboarding_view", "save_profile", "submit_application", "list_applications", "application_detail",
           "decide_application", "ensure_application", "approval_blockers", "required_types", "is_expired"]
