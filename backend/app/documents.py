"""Stage 4 – document management and demo document review.

Statuses (docs/DATA_API_CONTRACTS.md §11):

* ``status`` keeps the canonical **verification** lifecycle of blueprint §14
  (``submitted``, ``under_review``, ``rejected``, ``expired``; ``processing``
  and ``verified`` stay reserved for the Stage 9 OCR/registry module). Stage 4
  **never** writes ``verified``.
* ``reviewDecision`` records the human demo review separately:
  ``accepted_for_demo`` (status stays ``under_review`` – real verification is
  still outstanding), ``correction_requested`` (status ``rejected``) or
  ``rejected`` (status ``rejected``).
* ``displayStatus`` (computed, read-only) is what the screens show:
  submitted, under_review, accepted_for_demo, correction_requested, rejected,
  expired, replaced.

Uploads are two steps because Firestore transactions cannot include Storage:
(1) the validated bytes are written to a server-named object; (2) one
Firestore transaction creates the metadata, audit event, notifications and the
idempotency record. If (2) fails the object is deleted again (unless a
document already references it). ``python -m seed storage-check`` reports and
removes leftovers from interrupted uploads.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import domain as D
from .clock import date_only
from .errors import ApiError
from .operations import POLICY_ID, Actor, Ctx, once, require_role
from .records import project

ORG_ROLES = ("manufacturer", "warehouse", "distributor", "pharmacy")

# code -> (label, roles that may upload it, roles for which it is required)
# Labels of the first six match the Stage 1–3 seed exactly. This is the
# academic prototype policy, not a statement of real legal requirements.
DOCUMENT_TYPES: dict[str, dict] = {
    "gmp_certificate": {"label": "GMP certificate", "roles": ["manufacturer"], "required": ["manufacturer"]},
    "manufacturing_licence": {"label": "Manufacturing licence", "roles": ["manufacturer"], "required": ["manufacturer"]},
    "warehouse_licence": {"label": "Storage / wholesale licence", "roles": ["warehouse"], "required": ["warehouse"]},
    "wholesale_licence": {"label": "Wholesale drug licence", "roles": ["distributor"], "required": ["distributor"]},
    "retail_licence": {"label": "Retail drug licence", "roles": ["pharmacy"], "required": ["pharmacy"]},
    "driving_licence": {"label": "Driving licence (demo reference)", "roles": ["driver"], "required": ["driver"]},
    "facility_document": {"label": "Facility / organisation document", "roles": list(ORG_ROLES), "required": []},
    "vehicle_document": {"label": "Vehicle registration (demo reference)", "roles": ["driver"], "required": []},
}
LABEL_TO_CODE = {t["label"].lower(): code for code, t in DOCUMENT_TYPES.items()}

DECISIONS = {"accept_for_demo": ("accepted_for_demo", "under_review"),
             "request_correction": ("correction_requested", "rejected"),
             "reject": ("rejected", "rejected")}
DISPLAY_LABELS = {
    "submitted": "Submitted – waiting for review",
    "under_review": "Under review",
    "accepted_for_demo": "Accepted for demo (not verified)",
    "correction_requested": "Correction requested",
    "rejected": "Rejected",
    "expired": "Expired",
    "replaced": "Replaced by a newer version",
}
EXPIRY_WARNING = timedelta(days=30)
VERIFICATION_NOTE = ("Not verified. OCR extraction and registry matching are not implemented yet (planned for "
                     "Stage 9). A demo acceptance only means a person looked at the sample file for the academic "
                     "prototype – it is not GMP, licence or government verification.")


def type_code_of(d: dict) -> str | None:
    return d.get("typeCode") or LABEL_TO_CODE.get(str(d.get("type", "")).lower())


def types_for_role(role: str) -> list[dict]:
    return [{"code": c, "label": t["label"], "required": role in t["required"]}
            for c, t in DOCUMENT_TYPES.items() if role in t["roles"]]


def required_types(role: str) -> list[str]:
    return [c for c, t in DOCUMENT_TYPES.items() if role in t["required"]]


def is_current(d: dict) -> bool:
    return not d.get("replacedByDocumentId")


def is_expired(d: dict, today: datetime) -> bool:
    return d.get("status") == "expired" or d["expiresAt"] <= today


def display_status(d: dict, today: datetime) -> str:
    if not is_current(d):
        return "replaced"
    if is_expired(d, today):
        return "expired"
    decision = d.get("reviewDecision")
    if decision in ("accepted_for_demo", "correction_requested", "rejected"):
        return decision
    if d.get("status") == "rejected":
        return "rejected"
    if d.get("status") == "under_review":
        return "under_review"
    return "submitted"


def satisfies_demo_policy(d: dict, today: datetime) -> bool:
    """demo_policy_v1 (unchanged rule + the Stage 4 replacement note): on file, current,
    not rejected (incl. correction requested) and not expired."""
    return is_current(d) and d.get("status") not in ("rejected", "expired") and d["expiresAt"] > today


def document_json(ctx: Ctx, d: dict) -> dict:
    out = project("documents", d)
    out["typeCode"] = type_code_of(d)
    out["displayStatus"] = display_status(d, ctx.today)
    out["displayLabel"] = DISPLAY_LABELS[out["displayStatus"]]
    out["hasFile"] = bool(d.get("storagePath"))
    out["version"] = int(d.get("version") or 1)
    out["verified"] = False
    out["verificationPolicy"] = d.get("verificationPolicy", POLICY_ID)
    return out


def can_view(v: Actor, d: dict) -> bool:
    if v.is_regulator:
        return True
    return d["ownerId"] in {x for x in (v.organizationId, v.driverId) if x}


def owner_of(ctx: Ctx, v: Actor) -> tuple[str, str, dict]:
    """(ownerId, ownerType, owner record) of the signed-in user. Pending users must
    have saved their organisation / driver details first."""
    if v.role == "driver":
        rec = ctx.driver(v.driverId)
        kind = "driver"
    elif v.role in ORG_ROLES:
        rec = ctx.org(v.organizationId)
        kind = "organization"
    else:
        raise ApiError("forbidden", "Only manufacturer, warehouse, distributor, pharmacy and driver accounts upload "
                                    "documents.")
    if rec is None:
        raise ApiError("application_incomplete", "Save your organisation or driver details first (step 1 of the "
                                                 "account application). Documents are attached to them.")
    if v.status == "pending" and rec.get("applicantUid", rec.get("userId")) != v.uid:
        raise ApiError("forbidden", "This record does not belong to your application.")
    return rec["id"], kind, rec


def owner_info(ctx: Ctx, owner_id: str) -> dict:
    o = ctx.org(owner_id)
    if o:
        return {"id": o["id"], "type": "organization", "name": o["name"], "role": o["type"], "status": o["status"],
                "stateCode": o.get("stateCode")}
    d = ctx.driver(owner_id)
    if d:
        return {"id": d["id"], "type": "driver", "name": d["displayName"], "role": "driver",
                "status": d.get("verificationStatus"), "stateCode": d.get("stateCode") or _driver_state(ctx, d)}
    return {"id": owner_id, "type": "unknown", "name": owner_id, "role": None, "status": None, "stateCode": None}


def _driver_state(ctx: Ctx, d: dict) -> str | None:
    t = ctx.truck(d.get("truckId"))
    prefix = (t or {}).get("registrationNo", "")[:2].upper()
    return prefix if prefix in D.STATE_NAMES else None


def owner_user_ids(ctx: Ctx, owner_id: str) -> list[str]:
    users = ctx.data.where("users", "organizationId", "==", owner_id) + ctx.data.where("users", "driverId", "==", owner_id)
    return sorted({u["uid"] for u in users})


def owner_route(ctx: Ctx, owner_id: str, doc_id: str) -> str:
    users = [ctx.get("users", u) for u in owner_user_ids(ctx, owner_id)]
    u = next((x for x in users if x), None)
    if u is None or u.get("status") != "active":
        return "/account-status"
    return f"/{u['role']}/documents/{doc_id}"


def fresh_id(ctx: Ctx, col: str, counter: str, prefix: str, width: int) -> str:
    """Next free ID of a sequence. Skips IDs that already exist, so databases seeded
    before this counter existed (Stage 3) can never get a duplicate."""
    c = ctx.data.get("counters", counter) or {"prefix": counter, "last": 0}
    n = int(c.get("last", 0))
    while True:
        n += 1
        candidate = f"{prefix}{str(n).zfill(width)}"
        if ctx.data.get(col, candidate) is None:
            break
    ctx.data.put("counters", counter, {**c, "prefix": counter, "last": n, "width": width})
    return candidate


def raise_alert(ctx: Ctx, *, dedupe_key: str, title: str, description: str, severity: str, entity_type: str,
                entity_id: str, org_ids: list[str], driver_ids: list[str], state_code: str | None,
                category: str = "certificate", extra: dict | None = None) -> str | None:
    """Creates an alert once per dedupe key (a uniqueness document in the same
    transaction), so retries and repeated checks never duplicate it."""
    key_id = "alert__" + dedupe_key.replace("/", "_")
    if ctx.data.get("unique_keys", key_id) is not None:
        return None
    aid = fresh_id(ctx, "alerts", "ALT", "ALT-", 2)
    ctx.put("alerts", {**(extra or {}), "id": aid, "title": title, "description": description, "category": category,
                       "severity": severity, "status": "open", "entityType": entity_type, "entityId": entity_id,
                       "organizationIds": [o for o in org_ids if o], "driverIds": [d for d in driver_ids if d],
                       "stateCode": state_code or "NA", "raisedAt": ctx.now(), "dedupeKey": dedupe_key})
    ctx.put("unique_keys", {"id": key_id, "kind": "alert", "dedupeKey": dedupe_key, "alertId": aid,
                            "createdAt": ctx.now()}, key_id)
    return aid


def _owner_ids(info: dict) -> tuple[list[str], list[str]]:
    return ([info["id"]], []) if info["type"] == "organization" else ([], [info["id"]])


# ===================================================================== validation


def _day(value, field: str, errors: dict) -> datetime | None:
    from .operations import _parse_day

    if value in (None, ""):
        errors[field] = "Required."
        return None
    d = _parse_day(value)
    if d is None:
        errors[field] = "Use the format YYYY-MM-DD."
    return d


def validate_metadata(ctx: Ctx, v: Actor, req: dict) -> dict:
    """Checks the typed form fields. Returns the cleaned values or raises validation_failed."""
    import re

    errors: dict[str, str] = {}
    code = str(req.get("typeCode") or "").strip()
    t = DOCUMENT_TYPES.get(code)
    if t is None or v.role not in t["roles"]:
        errors["typeCode"] = "Choose one of the document types listed for your role."
    number = str(req.get("number") or "").strip().upper()
    if not 3 <= len(number) <= 40 or not re.fullmatch(r"[A-Z0-9][A-Z0-9\-/ ]*", number):
        errors["number"] = "3–40 letters, digits, '-' or '/' (fictional reference, e.g. DEMO-GMP-0101)."
    authority = re.sub(r"\s+", " ", str(req.get("issuingAuthority") or "")).strip()
    if not 3 <= len(authority) <= 80:
        errors["issuingAuthority"] = "Enter the (fictional) issuing authority, 3–80 characters."
    issued = _day(req.get("issuedOn"), "issuedOn", errors)
    expires = _day(req.get("expiresOn"), "expiresOn", errors)
    today = date_only(ctx.today)
    if issued and issued > today:
        errors["issuedOn"] = "The issue date cannot be in the future."
    if issued and expires and expires <= issued:
        errors["expiresOn"] = "The expiry date must be after the issue date."
    if errors:
        raise ApiError("validation_failed", next(iter(errors.values())), errors)
    if expires and expires <= today:
        raise ApiError("document_expired", "This document has already expired. Upload a valid (unexpired) document.",
                       {"expiresOn": "Already expired."})
    return {"typeCode": code, "type": t["label"], "number": number, "issuingAuthority": authority,
            "issuedAt": issued, "expiresAt": expires}


def check_can_upload(ctx: Ctx, v: Actor) -> None:
    if v.status == "active":
        return
    if v.status != "pending":
        raise ApiError("account_suspended", "This account cannot upload documents.")
    app = ctx.get("account_applications", v.uid)
    status = (app or {}).get("status", "draft")
    if status == "submitted":
        raise ApiError("application_locked", "Your application is with the reviewer. You can change documents again "
                                             "if a correction is requested.")
    if status not in ("draft", "correction_requested"):
        raise ApiError("application_locked", "This application is closed.")


# ===================================================================== upload (metadata step)


def create_document(ctx: Ctx, req: dict, meta: dict, file: dict, replaces_id: str | None = None) -> dict:
    """Step 2 of an upload, inside one Firestore transaction (the object already exists).

    ``req`` is the fingerprinted payload (form fields + file checksum + clientRequestId)."""
    v = ctx.actor

    def body():
        check_can_upload(ctx, v)
        owner_id, owner_type, _ = owner_of(ctx, v)
        version, old = 1, None
        if replaces_id:
            old = ctx.get("documents", replaces_id)
            if old is None or old["ownerId"] != owner_id:
                raise ApiError("not_found", "Document not found.")
            if not is_current(old):
                raise ApiError("document_replaced", f"{old['id']} was already replaced by "
                                                    f"{old['replacedByDocumentId']}. Replace the newest version.")
            if type_code_of(old) != meta["typeCode"]:
                raise ApiError("validation_failed", "A replacement must be the same document type.",
                               {"typeCode": f"Must be {old['type']}."})
            version = int(old.get("version") or 1) + 1
        now = ctx.now()
        did = fresh_id(ctx, "documents", "DOC", "DOC-", 2)
        doc = {"id": did, "ownerId": owner_id, "ownerType": owner_type, **meta, "status": "submitted",
               "submittedAt": now, "uploadedAt": now, "uploadedBy": v.uid, "uploadedByLabel": v.displayName,
               "storagePath": file["storagePath"], "fileName": file["fileName"], "mimeType": file["mimeType"],
               "sizeBytes": file["sizeBytes"], "sha256": file["sha256"], "pages": file.get("pages"),
               "reviewDecision": None, "reviewRemarks": None, "reviewedBy": None, "reviewedByLabel": None,
               "reviewedAt": None, "reviewStartedAt": None, "version": version,
               "replacesDocumentId": old["id"] if old else None, "replacedByDocumentId": None,
               "verificationPolicy": POLICY_ID, "verified": False, "seq": 10**6 + int(did.split("-")[1])}
        ctx.put("documents", doc)
        if old:
            ctx.put("documents", {**old, "replacedByDocumentId": did, "supersededAt": now})
        info = owner_info(ctx, owner_id)
        orgs, drivers = _owner_ids(info)
        what = f"version {version} of {meta['type']}" if old else meta["type"]
        eid = ctx.event(v, f"Uploaded {what} {did} ({meta['number']})" + (f", replacing {old['id']}" if old else ""),
                        "document", did, org_ids=orgs, driver_ids=drivers)
        ctx.notify(v.uid, f"{meta['type']} {did} uploaded. It is waiting for review (demo review, not verification).",
                   owner_route(ctx, owner_id, did))
        if v.status == "active":
            ctx.notify_regulators(f"New document to review: {meta['type']} {did} from {info['name']}.",
                                  f"/regulator/documents/{did}")
        return {"document": document_json(ctx, doc), "auditEventId": eid,
                "replacedDocumentId": old["id"] if old else None}

    return once(ctx, "upload_document", req, body)


# ===================================================================== review (regulator)


def start_review(ctx: Ctx, doc_id: str) -> dict:
    v = ctx.actor
    require_role(v, "regulator", "review documents")
    d = ctx.get("documents", doc_id)
    if d is None:
        raise ApiError("not_found", "Document not found.")
    if d.get("status") == "submitted" and not d.get("reviewDecision") and is_current(d):
        d = {**d, "status": "under_review", "reviewStartedAt": ctx.now(), "reviewStartedBy": v.uid}
        ctx.put("documents", d)
        info = owner_info(ctx, d["ownerId"])
        orgs, drivers = _owner_ids(info)
        ctx.event(v, f"Started the demo review of {d['type']} {d['id']}", "document", d["id"],
                  org_ids=orgs, driver_ids=drivers)
        _sync_driver(ctx, d)
    return document_json(ctx, d)


def review_document(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "regulator", "review documents")

    def body():
        d = ctx.get("documents", req.get("documentId"))
        if d is None:
            raise ApiError("not_found", "Document not found.")
        if not is_current(d):
            raise ApiError("document_replaced", f"{d['id']} was replaced by {d['replacedByDocumentId']}. Review the "
                                                "newest version instead.")
        if d.get("reviewDecision"):
            raise ApiError("already_reviewed", f"{d['id']} already has a review decision "
                                               f"({DISPLAY_LABELS[d['reviewDecision']]}, by "
                                               f"{d.get('reviewedByLabel') or 'a reviewer'}).")
        decision = req.get("decision")
        if decision not in DECISIONS:
            raise ApiError("validation_failed", "Choose a decision.", {"decision": "accept_for_demo, "
                                                                                 "request_correction or reject."})
        remarks = " ".join(str(req.get("remarks") or "").split())
        if decision != "accept_for_demo" and len(remarks) < 5:
            raise ApiError("validation_failed", "Explain what is wrong so the owner can fix it (at least 5 "
                                                "characters).", {"remarks": "Required for this decision."})
        if len(remarks) > 500:
            raise ApiError("validation_failed", "Remarks can be at most 500 characters.", {"remarks": "Too long."})
        if decision == "accept_for_demo" and is_expired(d, ctx.today):
            raise ApiError("cannot_accept_expired", f"{d['id']} has expired, so it cannot be accepted. Request a "
                                                    "correction (a renewed document) instead.")
        result, status = DECISIONS[decision]
        now = ctx.now()
        reviewer = ctx.actor_label(v)
        d = {**d, "status": status, "reviewDecision": result, "reviewRemarks": remarks or None, "reviewedBy": v.uid,
             "reviewedByLabel": reviewer, "reviewedAt": now, "reviewStartedAt": d.get("reviewStartedAt") or now}
        ctx.put("documents", d)
        _sync_driver(ctx, d)
        info = owner_info(ctx, d["ownerId"])
        orgs, drivers = _owner_ids(info)
        label = DISPLAY_LABELS[result]
        eid = ctx.event(v, f"Review decision for {d['type']} {d['id']}: {label}" + (f" – {remarks}" if remarks else ""),
                        "document", d["id"], org_ids=orgs, driver_ids=drivers)
        msg = {"accepted_for_demo": f"{d['type']} {d['id']} was accepted for the demo (this is not real verification).",
               "correction_requested": f"Correction requested for {d['type']} {d['id']}: {remarks}",
               "rejected": f"{d['type']} {d['id']} was rejected: {remarks}"}[result]
        route = owner_route(ctx, d["ownerId"], d["id"])
        for uid in owner_user_ids(ctx, d["ownerId"]):
            ctx.notify(uid, msg, route)
        alert_id = None
        if result != "accepted_for_demo" and info.get("status") == "active":
            alert_id = raise_alert(
                ctx, dedupe_key=f"document_review:{d['id']}", title=f"{d['type']} {label.lower()}",
                description=f"{info['name']}: {d['type']} {d['number']} – {remarks}", severity="medium",
                entity_type="document", entity_id=d["id"], org_ids=orgs, driver_ids=drivers,
                state_code=info.get("stateCode"))
        return {"document": document_json(ctx, d), "auditEventId": eid, "alertId": alert_id}

    return once(ctx, "review_document", req, body)


def _sync_driver(ctx: Ctx, d: dict) -> None:
    """A driver's verificationStatus mirrors their current driving licence document."""
    if type_code_of(d) != "driving_licence" or d.get("ownerType", "driver") != "driver":
        return
    drv = ctx.driver(d["ownerId"])
    if drv is None:
        return
    status = d["status"] if d["status"] in ("submitted", "under_review", "rejected", "expired") else "submitted"
    if drv.get("verificationStatus") != status:
        ctx.put("drivers", {**drv, "verificationStatus": status})


def run_expiry_check(ctx: Ctx) -> dict:
    """Deterministic expiry check. Runs ONLY when a regulator presses "Run expiry
    check" (POST /documents/expiry-check) or a developer runs
    ``python -m seed expiry-check`` – there is no background scheduler.

    * current documents whose expiry date has passed become ``expired`` (+ alert + notification);
    * current documents expiring within 30 days get one "expiring soon" alert.
    Dedupe keys make repeated runs harmless."""
    v = ctx.actor
    require_role(v, "regulator", "run the document expiry check")
    today = ctx.today
    expired, expiring, alerts = [], [], []
    existing = {(a.get("entityId"), a.get("category")) for a in ctx.data.all("alerts")
                if a.get("status") != "resolved"}
    for d in sorted(ctx.data.all("documents"), key=lambda x: x["id"]):
        if not is_current(d):
            continue
        info = owner_info(ctx, d["ownerId"])
        orgs, drivers = _owner_ids(info)
        if d["expiresAt"] <= today:
            if d.get("status") != "expired":
                d = {**d, "status": "expired", "expiredAt": ctx.now()}
                ctx.put("documents", d)
                _sync_driver(ctx, d)
                ctx.event(v, f"Expiry check: {d['type']} {d['id']} has expired", "document", d["id"],
                          org_ids=orgs, driver_ids=drivers)
                for uid in owner_user_ids(ctx, d["ownerId"]):
                    ctx.notify(uid, f"{d['type']} {d['id']} has expired. Upload a renewed document.",
                               owner_route(ctx, d["ownerId"], d["id"]))
                expired.append(d["id"])
            aid = raise_alert(ctx, dedupe_key=f"document_expired:{d['id']}", title=f"{d['type']} expired",
                              description=f"{info['name']}: {d['number']} expired on {D.format_date(d['expiresAt'])}.",
                              severity="high", entity_type="document", entity_id=d["id"], org_ids=orgs,
                              driver_ids=drivers, state_code=info.get("stateCode"))
            if aid:
                alerts.append(aid)
        elif d["expiresAt"] <= today + EXPIRY_WARNING:
            expiring.append(d["id"])
            if (d["id"], "certificate") in existing:
                continue  # an open alert about this document already exists (e.g. the seeded ALT-03)
            aid = raise_alert(ctx, dedupe_key=f"document_expiring:{d['id']}", title=f"{d['type']} expires soon",
                              description=f"{info['name']}: {d['number']} expires on {D.format_date(d['expiresAt'])}.",
                              severity="medium", entity_type="document", entity_id=d["id"], org_ids=orgs,
                              driver_ids=drivers, state_code=info.get("stateCode"))
            if aid:
                alerts.append(aid)
                for uid in owner_user_ids(ctx, d["ownerId"]):
                    ctx.notify(uid, f"{d['type']} {d['id']} expires on {D.format_date(d['expiresAt'])}. "
                                    "Plan a renewal.", owner_route(ctx, d["ownerId"], d["id"]))
    return {"checkedAt": ctx.now(), "expired": expired, "expiringSoon": expiring, "alertsCreated": alerts,
            "rule": "expired: expiry date <= server time; expiring soon: within 30 days. Runs only on request."}


# ===================================================================== reads


def list_documents(ctx: Ctx, *, status: str | None = None, type_code: str | None = None, owner_id: str | None = None,
                   q: str | None = None, include_replaced: bool = False) -> list[dict]:
    from .reads import ordered

    v = ctx.actor
    out = []
    for d in ordered(ctx.data.all("documents")):
        if not can_view(v, d):
            continue
        j = document_json(ctx, d)
        if not include_replaced and j["displayStatus"] == "replaced":
            continue
        if status and j["displayStatus"] != status:
            continue
        if type_code and j["typeCode"] != type_code:
            continue
        if owner_id and d["ownerId"] != owner_id:
            continue
        if q:
            needle = q.strip().lower()
            hay = " ".join([d["id"], d["number"], d["type"], owner_info(ctx, d["ownerId"])["name"],
                            d.get("issuingAuthority") or ""]).lower()
            if needle not in hay:
                continue
        if v.is_regulator:
            j["owner"] = owner_info(ctx, d["ownerId"])
        out.append(j)
    return out


def version_chain(ctx: Ctx, d: dict) -> list[dict]:
    first = d
    seen = {d["id"]}
    while first.get("replacesDocumentId") and first["replacesDocumentId"] not in seen:
        prev = ctx.get("documents", first["replacesDocumentId"])
        if prev is None:
            break
        seen.add(prev["id"])
        first = prev
    chain = [first]
    while chain[-1].get("replacedByDocumentId"):
        nxt = ctx.get("documents", chain[-1]["replacedByDocumentId"])
        if nxt is None or nxt["id"] in {c["id"] for c in chain}:
            break
        chain.append(nxt)
    return chain


def document_detail(ctx: Ctx, doc_id: str) -> dict | None:
    d = ctx.get("documents", doc_id)
    if d is None or not can_view(ctx.actor, d):
        return None
    chain = version_chain(ctx, d)
    ids = {c["id"] for c in chain}
    events = [e for e in ctx.data.all("audit_logs") if e.get("entityType") == "document" and e.get("entityId") in ids]
    events.sort(key=lambda e: (e["occurredAt"], e["id"]))
    return {"document": document_json(ctx, d), "owner": owner_info(ctx, d["ownerId"]),
            "versions": [document_json(ctx, c) for c in chain],
            "history": [project("audit_logs", e) for e in events],
            "verification": {"policyId": POLICY_ID, "ocr": "not_implemented", "registry": "not_implemented",
                             "verified": False, "note": VERIFICATION_NOTE},
            "canReview": ctx.actor.is_regulator and is_current(d) and not d.get("reviewDecision"),
            "canReplace": (not ctx.actor.is_regulator) and is_current(d)}


def document_types(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    if v.is_regulator:
        return [{"code": c, "label": t["label"], "required": False, "roles": t["roles"]}
                for c, t in DOCUMENT_TYPES.items()]
    return types_for_role(v.role)
