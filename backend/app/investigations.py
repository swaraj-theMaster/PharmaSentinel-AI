"""Alert triage, investigation cases, clarification requests and authorised DEMO regulatory decisions
(Stage 10, Modules G–O). Rules: docs/ALERT_TRIAGE_RULES.md, docs/REGULATORY_INVESTIGATION_RULES.md,
docs/REGULATORY_INTERVENTION_POLICY.md.

Principles (enforced here, server-side):
* everything that changes state runs in ONE Firestore transaction with its audit event, notifications and
  (where supported) blockchain outbox event; idempotency via ``once`` (clientRequestId) + uniqueness keys;
* only the regulator administers cases, triage and decisions; organisations / drivers see only clarification
  requests addressed to them and decisions communicated to them – never regulator-only notes;
* original evidence is never changed or deleted: cases keep versioned snapshots (``investigation_evidence``),
  histories are append-only (``investigation_events``, ``review_events``, ``audit_logs``);
* nothing happens automatically: no hold, release, suspension or write-off without an explicit regulator
  decision with reason + confirmation; resolving a case never clears a hold and never frees a truck;
* academic prototype – "demo" decisions, not CDSCO actions; no patient / prescription data is copied anywhere.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

from .errors import ApiError
from .operations import Ctx, once
from .records import project, to_wire

POLICY = "demo-intervention-1.0"
CASE_POLICY = "demo-investigation-1.0"
TRIAGE_POLICY = "demo-triage-1.0"
# internal demo review targets (days) – prototype workflow targets, NOT official service levels
REVIEW_DAYS = {"high": 2, "medium": 5, "low": 10}
CASE_DAYS = {"high": 3, "medium": 7, "low": 14}
PRIORITIES = ("high", "medium", "low")

CASE_NEXT = {
    "open": {"under_review", "awaiting_clarification", "decision_pending", "resolved"},
    "under_review": {"awaiting_clarification", "decision_pending", "resolved"},
    "awaiting_clarification": {"under_review", "decision_pending"},
    "decision_pending": {"under_review", "awaiting_clarification", "resolved"},
    "resolved": {"closed", "reopened"},
    "closed": {"reopened"},
    "reopened": {"under_review", "awaiting_clarification", "decision_pending", "resolved"},
}
CASE_ACTIVE = {"open", "under_review", "awaiting_clarification", "decision_pending", "reopened"}
CASE_LABELS = {"open": "Open", "under_review": "Under review", "awaiting_clarification": "Awaiting clarification",
               "decision_pending": "Decision pending", "resolved": "Resolved", "closed": "Closed",
               "reopened": "Reopened"}
RESOLUTION_OUTCOMES = ("no_further_action", "corrective_action_recorded", "hold_decision_recorded",
                       "unresolved_discrepancy_recorded", "referred_for_manual_review",
                       "loss_disposition_recorded")      # Stage 11
DECISIONS = {
    "no_further_action": "Record: no further action required",
    "request_correction": "Request correction from the organisation",
    "flag_for_quality_review": "Flag cartons for demo quality review",
    "apply_quality_hold": "Apply an authorised demo quality hold",
    "retain_hold": "Retain an existing quality hold",
    "release_hold": "Release held cartons after documented review",
    "record_unresolved_discrepancy": "Record an unresolved discrepancy",
    "escalate_manual_review": "Escalate for further manual review",
    # Stage 11 (Module J): separate authorised accounting disposition – docs/INVENTORY_RECONCILIATION_POLICY.md
    "record_permanent_loss": "Record outstanding carton(s) as permanently unaccounted for (loss disposition)",
}
EVIDENCE_TYPES = ("alert", "finding", "ml_assessment", "ocr_assessment", "compliance_assessment", "ledger_event",
                  "shipment", "package", "document")
_COLLECTION = {"alert": "alerts", "finding": "surveillance_findings", "ml_assessment": "ml_assessments",
               "ocr_assessment": "ocr_assessments", "compliance_assessment": "compliance_assessments",
               "ledger_event": "ledger_events", "shipment": "shipments", "package": "packages",
               "document": "documents"}
_PRIVATE = ("patient", "prescription", "referral", "identity", "biometric", "password", "privatekey", "secret",
            "token", "rawtx")

# alert status (existing Stage 2 machine) / finding reviewStatus (Stage 9) → canonical triage status
FINDING_STATES = ("open", "acknowledged", "under_review", "escalated_for_stage10", "escalated_to_investigation",
                  "reviewed_no_action", "resolved", "reopened")


# ===================================================================== helpers
def _require_regulator(ctx: Ctx, what: str) -> None:
    if not ctx.actor or not ctx.actor.is_regulator:
        raise ApiError("forbidden", f"Only the regulator can {what}.")


def _reason(req: dict, field: str = "reason", minimum: int = 5) -> str:
    r = str(req.get(field) or "").strip()
    if len(r) < minimum:
        raise ApiError("validation_failed", f"Give a reason (at least {minimum} characters).", {field: "Required."})
    if len(r) > 2000:
        raise ApiError("validation_failed", "Keep the text under 2,000 characters.", {field: "Too long."})
    return r


_PERSONAL_ID = re.compile(r"(?<![A-Z0-9])(PAT|RX|REF|IDC)-[A-Z0-9-]+", re.IGNORECASE)


def scrub(value: Any) -> Any:
    """Removes personal / secret keys AND patient / prescription / referral / identity-check identifiers (also
    inside text) from a record copied into analytics, triage, case evidence or reports."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()
                if not any(p in k.lower().replace("_", "") for p in _PRIVATE)}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, str):
        return _PERSONAL_ID.sub("[withheld]", value)
    return value


# review-workflow metadata is not evidence: changing a review status never makes a snapshot "superseded"
_WORKFLOW = {"triage", "reviewStatus", "reviewHistory", "statusChangedAt", "statusChangedBy", "updatedAt"}


def fingerprint(doc: dict | None, kind: str | None = None) -> str | None:
    if doc is None:
        return None
    body = {k: v for k, v in scrub(doc).items() if k not in _WORKFLOW and not (kind == "alert" and k == "status")}
    return hashlib.sha256(json.dumps(to_wire(body), sort_keys=True, default=str).encode()).hexdigest()


def triage_status(source: str, rec: dict) -> str:
    t = rec.get("triage") or {}
    if source == "alert":
        st = rec.get("status")
        if st in ("open", "reopened"):
            return "new"
        if st == "acknowledged":
            return "acknowledged"
        if st == "investigating":
            return "escalated" if t.get("caseIds") else "under_review"
        return "reviewed_no_action" if t.get("resolution") == "no_action" else "resolved"
    st = rec.get("reviewStatus") or "open"
    return {"open": "new", "reopened": "new", "acknowledged": "acknowledged", "under_review": "under_review",
            "escalated_for_stage10": "escalated", "escalated_to_investigation": "escalated",
            "reviewed_no_action": "reviewed_no_action", "resolved": "resolved"}.get(st, "new")


def deadline(source: str, rec: dict) -> Any:
    t = (rec.get("triage") or {}).get("deadlineAt")
    if t:
        return t
    start = rec.get("raisedAt") if source == "alert" else rec.get("assessedAt")
    if not start:
        return None
    return start + timedelta(days=REVIEW_DAYS.get(rec.get("severity") or "medium", 5))


def _review_event(ctx: Ctx, source: str, source_id: str, action: str, frm: str | None, to: str | None,
                  reason: str | None, extra: dict | None = None) -> str:
    eid = ctx.data.next_id("REV", 4)
    ctx.put("review_events", {"id": eid, "source": source, "sourceId": source_id, "action": action, "fromStatus": frm,
                              "toStatus": to, "reason": reason, "by": ctx.actor.uid,
                              "byLabel": ctx.actor_label(ctx.actor), "at": ctx.now(), "visibility": "regulator",
                              **(extra or {})})
    return eid


def _source(ctx: Ctx, source: str, sid: str) -> tuple[str, dict]:
    col = {"alert": "alerts", "finding": "surveillance_findings"}.get(source)
    if col is None:
        raise ApiError("validation_failed", "source must be alert or finding.", {"source": "alert or finding"})
    rec = ctx.get(col, sid.strip().upper())
    if rec is None:
        raise ApiError("not_found", "Record not found.")
    return col, rec


def _active_cases(ctx: Ctx, case_ids) -> list[dict]:
    out = []
    for cid in case_ids or []:
        c = ctx.get("investigation_cases", cid)
        if c and c["status"] in CASE_ACTIVE:
            out.append(c)
    return out


def regulators(ctx: Ctx) -> list[dict]:
    return sorted(ctx.data.where("users", "role", "==", "regulator"), key=lambda u: u["uid"])


def _assignee(ctx: Ctx, uid: str | None) -> dict | None:
    if not uid:
        return None
    u = next((x for x in regulators(ctx) if x["uid"] == uid), None)
    if u is None:
        raise ApiError("validation_failed", "Choose a regulator account as reviewer.", {"assigneeUid": "Regulator only."})
    return {"uid": u["uid"], "label": u.get("displayName") or u["uid"]}


# ===================================================================== triage actions (Module H)
TRIAGE_ACTIONS = ("acknowledge", "start_review", "no_action", "resolve", "reopen", "assign", "note", "set_deadline",
                  "classify")      # Stage 11: audited review classification (used by compliance policy 1.1)


def triage_action(ctx: Ctx, req: dict) -> dict:
    _require_regulator(ctx, "review alerts and findings")

    def body():
        source, sid, action = req.get("source"), str(req.get("id") or ""), req.get("action")
        if action not in TRIAGE_ACTIONS:
            raise ApiError("validation_failed", "Unknown action.", {"action": ", ".join(TRIAGE_ACTIONS)})
        col, rec = _source(ctx, source, sid)
        now = ctx.now()
        tri = dict(rec.get("triage") or {})
        before = triage_status(source, rec)
        upd = dict(rec)
        reason = None
        if action == "note":
            reason = _reason(req, "text", 3)
            _review_event(ctx, source, rec["id"], "note", before, before, reason)
            ctx.event(ctx.actor, f"Review note on {rec['id']} (regulator-only)", source, rec["id"],
                      org_ids=[], driver_ids=[])
            return {"id": rec["id"], "triageStatus": before}
        if action == "classify":
            from analytics.compliance import CLASSIFICATIONS

            value = req.get("classification")
            if value not in CLASSIFICATIONS:
                raise ApiError("validation_failed", "Choose a review classification.",
                               {"classification": ", ".join(CLASSIFICATIONS)})
            reason = _reason(req)
            dup = str(req.get("duplicateOf") or "").strip().upper() or None
            if value == "duplicate_incident":
                other = ctx.get(col, dup) if dup else None
                if other is None or dup == rec["id"]:
                    raise ApiError("validation_failed", "Name the other record of the same incident.",
                                   {"duplicateOf": "An existing alert / finding ID."})
            if value == "normal_explanation" and source != "finding":
                raise ApiError("validation_failed", "'Normal explanation' applies to statistical findings only.",
                               {"classification": "Use another classification for operational alerts."})
            if value == "infrastructure_interruption" and rec.get("category") not in ("device",
                                                                                      "blockchain_infrastructure"):
                raise ApiError("validation_failed", "'Infrastructure interruption' applies to sensor / blockchain "
                                                    "infrastructure alerts only.", {"classification": "?"})
            prev = tri.get("classification")
            tri["classification"] = {"value": value, "label": CLASSIFICATIONS[value]["label"], "reason": reason,
                                     "duplicateOf": dup, "by": ctx.actor.uid, "at": now,
                                     "previous": (prev or {}).get("value")}
            tri["lastActionAt"] = now
            upd = {**rec, "triage": tri, "updatedAt": now}
            ctx.put(col, upd)
            _review_event(ctx, source, rec["id"], "classify", before, before, reason,
                          {"classification": value, "duplicateOf": dup, "previousClassification":
                           (prev or {}).get("value")})
            ctx.event(ctx.actor, f"Review classification of {rec['id']}: {CLASSIFICATIONS[value]['label']} – {reason}",
                      source, rec["id"], org_ids=[], driver_ids=[])
            return {"id": rec["id"], "triageStatus": before, "triage": to_wire(tri)}
        if action == "assign":
            a = _assignee(ctx, req.get("assigneeUid"))
            tri.update({"assignee": a, "assignedAt": now})
        elif action == "set_deadline":
            days = int(req.get("days") or 0)
            if not 1 <= days <= 60:
                raise ApiError("validation_failed", "Choose 1–60 days.", {"days": "1–60"})
            reason = _reason(req)
            tri["deadlineAt"] = now + timedelta(days=days)
        else:
            if action in ("no_action", "resolve", "reopen"):
                reason = _reason(req)
            if action in ("no_action", "resolve") and _active_cases(ctx, tri.get("caseIds")):
                raise ApiError("linked_to_active_case", "This record belongs to an open investigation case – record "
                                                        "the outcome in the case.")
            st_field = "status" if source == "alert" else "reviewStatus"
            cur = rec.get(st_field) or "open"
            if source == "alert":
                nxt = {"acknowledge": {"open": "acknowledged", "reopened": "acknowledged"},
                       "start_review": {"open": "investigating", "reopened": "investigating",
                                        "acknowledged": "investigating"},
                       "no_action": {s: "resolved" for s in ("open", "reopened", "acknowledged", "investigating")},
                       "resolve": {s: "resolved" for s in ("open", "reopened", "acknowledged", "investigating")},
                       "reopen": {"resolved": "reopened"}}[action].get(cur)
            else:
                active = ("open", "reopened", "acknowledged", "under_review", "escalated_for_stage10")
                nxt = {"acknowledge": {"open": "acknowledged", "reopened": "acknowledged"},
                       "start_review": {s: "under_review" for s in ("open", "reopened", "acknowledged",
                                                                     "escalated_for_stage10")},
                       "no_action": {s: "reviewed_no_action" for s in active},
                       "resolve": {s: "resolved" for s in active + ("escalated_to_investigation",)},
                       "reopen": {"reviewed_no_action": "reopened", "resolved": "reopened"}}[action].get(cur)
            if nxt is None:
                raise ApiError("conflict", f"This record cannot be changed with '{action}' while it is '{before}'.")
            upd[st_field] = nxt
            if action == "no_action":
                tri["resolution"] = "no_action"
            elif action == "resolve":
                tri["resolution"] = "resolved"
            elif action == "reopen":
                tri.pop("resolution", None)
                tri["reopenedAt"] = now
            if source == "alert":
                upd.update({"statusChangedAt": now, "statusChangedBy": ctx.actor.uid})
            else:
                upd["reviewHistory"] = list(rec.get("reviewHistory") or []) + [
                    {"status": nxt, "note": reason, "by": ctx.actor.uid, "at": now}]
        tri["lastActionAt"] = now
        upd["triage"] = tri
        ctx.put(col, upd)
        after = triage_status(source, upd)
        _review_event(ctx, source, rec["id"], action, before, after, reason,
                      {"assignee": tri.get("assignee")} if action == "assign" else None)
        ctx.event(ctx.actor, f"Triage {action.replace('_', ' ')} on {rec['id']}: {before} → {after}"
                             + (f" – {reason}" if reason else ""), source, rec["id"],
                  org_ids=[], driver_ids=[])
        return {"id": rec["id"], "triageStatus": after, "triage": to_wire(tri)}

    return once(ctx, "triage_action", req, body)


# ===================================================================== evidence snapshots (Module K)
def _evidence_doc(ctx: Ctx, kind: str, ref_id: str) -> dict | None:
    col = _COLLECTION.get(kind)
    if col is None:
        raise ApiError("validation_failed", "Unknown evidence type.", {"type": ", ".join(EVIDENCE_TYPES)})
    return ctx.get(col, ref_id)


def _capture(ctx: Ctx, case_id: str, kind: str, ref_id: str, why: str) -> dict:
    doc = _evidence_doc(ctx, kind, ref_id)
    if doc is None:
        raise ApiError("not_found", f"{kind} {ref_id} not found.")
    eid = f"{case_id}__{kind}__{ref_id}".replace("/", "_")
    if ctx.data.get("investigation_evidence", eid) is not None:
        return ctx.data.get("investigation_evidence", eid)
    snap = scrub(doc)
    if kind == "ledger_event":                         # canonical text is enough: hash + tx refs stay
        snap = {k: snap.get(k) for k in ("id", "eventKey", "eventType", "entityType", "entityId", "refs",
                                          "cartonIds", "status", "payloadHash", "tx", "operationTime")}
    if kind == "ocr_assessment":
        snap.pop("textExcerpt", None)
    rec = {"id": eid, "caseId": case_id, "type": kind, "refId": ref_id, "capturedAt": ctx.now(),
           "capturedBy": ctx.actor.uid, "reason": why, "sourceFingerprint": fingerprint(doc, kind),
           "snapshot": snap, "version": doc.get("modelVersion") or doc.get("version") or doc.get("policyVersion")
           or doc.get("configVersion")}
    ctx.put("investigation_evidence", rec)
    return rec


def _related(ctx: Ctx, kind: str, doc: dict) -> dict:
    """Organisations, drivers, shipments, cartons, batches, states that a piece of evidence refers to."""
    out = {"organizationIds": set(doc.get("organizationIds") or []), "driverIds": set(doc.get("driverIds") or []),
           "shipmentIds": set(), "packageIds": set(doc.get("packageIds") or []), "batchIds": set()}
    for key, field in (("shipmentIds", "shipmentId"), ("batchIds", "batchId")):
        if doc.get(field):
            out[key].add(doc[field])
    et, ei = (doc.get("entityType") or "").lower(), doc.get("entityId")
    if et == "shipment" and ei:
        out["shipmentIds"].add(ei)
    if et in ("package", "carton") and ei:
        out["packageIds"].add(ei)
    if kind == "shipment":
        out["shipmentIds"].add(doc["id"])
    if kind == "package":
        out["packageIds"].add(doc["id"])
        out["organizationIds"].add(doc.get("ownerOrgId"))
    if kind == "document" and doc.get("ownerId", "").startswith("ORG-"):
        out["organizationIds"].add(doc["ownerId"])
    for r in doc.get("refs") or []:
        if isinstance(r, str) and r.startswith("SHP-"):
            out["shipmentIds"].add(r)
        if isinstance(r, str) and r.startswith("PKG-"):
            out["packageIds"].add(r)
    for sid in list(out["shipmentIds"]):
        s = ctx.get("shipments", sid)
        if s:
            for f in (s.get("sourceFacilityId"), s.get("destinationFacilityId")):
                fac = ctx.facility(f) if f else None
                if fac:
                    out["organizationIds"].add(fac["organizationId"])
            if s.get("driverId"):
                out["driverIds"].add(s["driverId"])
    for pid in list(out["packageIds"]):
        p = ctx.package(pid)
        if p:
            out["batchIds"].add(p["batchId"])
    return {k: sorted(x for x in v if x) for k, v in out.items()}


def _merge(case: dict, rel: dict) -> None:
    for k, v in rel.items():
        case[k] = sorted(set(case.get(k) or []) | set(v))


def _states(ctx: Ctx, org_ids) -> list[str]:
    from . import geo

    return sorted({geo.normalize((ctx.org(o) or {}).get("stateCode")) for o in org_ids})


def _event(ctx: Ctx, case_id: str, kind: str, text: str, *, visibility: str = "regulator", refs=(), extra=None):
    eid = ctx.data.next_id("IEV", 5)
    ctx.put("investigation_events", {"id": eid, "caseId": case_id, "kind": kind, "text": text, "at": ctx.now(),
                                     "by": ctx.actor.uid if ctx.actor else "system",
                                     "byLabel": ctx.actor_label(ctx.actor) if ctx.actor else "System",
                                     "visibility": visibility, "refs": list(refs), **(extra or {})})
    return eid


def _link_primary(ctx: Ctx, case: dict, kind: str, ref_id: str) -> None:
    """Alert / finding: mark escalation, keep its own history; the case records the link."""
    col = "alerts" if kind == "alert" else "surveillance_findings"
    rec = ctx.get(col, ref_id)
    tri = dict(rec.get("triage") or {})
    tri["caseIds"] = sorted(set(tri.get("caseIds") or []) | {case["id"]})
    tri["lastActionAt"] = ctx.now()
    upd = {**rec, "triage": tri}
    if kind == "alert":
        if rec.get("status") in ("open", "reopened", "acknowledged"):
            upd.update({"status": "investigating", "statusChangedAt": ctx.now(), "statusChangedBy": ctx.actor.uid})
    elif rec.get("reviewStatus") not in ("resolved",):
        upd["reviewStatus"] = "escalated_to_investigation"
        upd["reviewHistory"] = list(rec.get("reviewHistory") or []) + [
            {"status": "escalated_to_investigation", "note": f"Linked to {case['id']}", "by": ctx.actor.uid,
             "at": ctx.now()}]
    ctx.put(col, upd)
    ctx.put("unique_keys", {"id": f"case_link__{kind}__{ref_id}", "kind": "case_link", "caseId": case["id"],
                            "createdAt": ctx.now()}, f"case_link__{kind}__{ref_id}")
    _review_event(ctx, kind, ref_id, "escalate", triage_status(kind, rec), triage_status(kind, upd),
                  f"Linked to investigation {case['id']}", {"caseId": case["id"]})


# ===================================================================== cases (Module I / J)
def create_case(ctx: Ctx, req: dict) -> dict:
    _require_regulator(ctx, "open investigations")

    def body():
        title = str(req.get("title") or "").strip()
        if not 5 <= len(title) <= 140:
            raise ApiError("validation_failed", "Give the case a title (5–140 characters).", {"title": "5–140"})
        summary = str(req.get("summary") or "").strip()[:2000]
        priority = req.get("priority") or "medium"
        if priority not in PRIORITIES:
            raise ApiError("validation_failed", "Priority: high, medium or low.", {"priority": "high/medium/low"})
        links = [("alert", str(x).strip().upper()) for x in req.get("alertIds") or []] + \
                [("finding", str(x).strip().upper()) for x in req.get("findingIds") or []]
        extra = [(str(x.get("type")), str(x.get("id") or "").strip().upper()) for x in req.get("evidence") or []]
        if not links and not extra:
            raise ApiError("validation_failed", "Link at least one alert, finding or record.",
                           {"alertIds": "At least one piece of evidence."})
        # duplicate prevention: the same alert / finding is never the trigger of two ACTIVE cases
        for kind, rid in links:
            key = ctx.data.get("unique_keys", f"case_link__{kind}__{rid}")
            if key is not None:
                existing = ctx.get("investigation_cases", key["caseId"])
                if existing and existing["status"] in CASE_ACTIVE:
                    return {"case": case_out(existing), "existing": True,
                            "message": f"{rid} is already part of active case {existing['id']} – no new case."}
        now = ctx.now()
        cid = ctx.data.next_id("CASE", 4)
        case = {"id": cid, "title": title, "summary": summary, "priority": priority, "status": "open",
                "createdBy": ctx.actor.uid, "createdByLabel": ctx.actor_label(ctx.actor), "createdAt": now,
                "latestActivityAt": now, "deadlineAt": now + timedelta(days=CASE_DAYS[priority]),
                "assignee": _assignee(ctx, req.get("assigneeUid")) if req.get("assigneeUid") else None,
                "linkedAlertIds": [], "linkedFindingIds": [], "evidenceCategories": [], "organizationIds": [],
                "driverIds": [], "shipmentIds": [], "packageIds": [], "batchIds": [], "stateCodes": [],
                "disclosedToOrganizationIds": [], "resolution": None, "policy": CASE_POLICY, "official": False,
                "origin": req.get("origin") or "manual"}
        cats = set()
        for kind, rid in links + extra:
            doc = _evidence_doc(ctx, kind, rid)
            if doc is None:
                raise ApiError("not_found", f"{kind} {rid} not found.")
            cats.add(doc.get("category") if kind == "alert" else doc.get("kind") if kind == "finding" else kind)
            _merge(case, _related(ctx, kind, doc))
            _capture(ctx, cid, kind, rid, "evidence used to open the case")
            if kind == "alert":
                case["linkedAlertIds"].append(rid)
            elif kind == "finding":
                case["linkedFindingIds"].append(rid)
        case["evidenceCategories"] = sorted(c for c in cats if c)
        case["stateCodes"] = _states(ctx, case["organizationIds"])
        ctx.put("investigation_cases", case)
        for kind, rid in links:
            _link_primary(ctx, case, kind, rid)
        _event(ctx, cid, "case_opened", f"Case opened: {title}", refs=[r for _, r in links + extra])
        ctx.event(ctx.actor, f"Opened investigation {cid}: {title}", "investigation", cid,
                  org_ids=case["organizationIds"], driver_ids=[])
        return {"case": case_out(case), "existing": False}

    return once(ctx, "create_case", req, body)


def case_out(c: dict) -> dict:
    return to_wire({k: v for k, v in c.items()})


def _case(ctx: Ctx, case_id: str) -> dict:
    c = ctx.get("investigation_cases", str(case_id).strip().upper())
    if c is None:
        raise ApiError("not_found", "Case not found.")
    return c


def _touch(ctx: Ctx, c: dict, **changes) -> dict:
    upd = {**c, **changes, "latestActivityAt": ctx.now()}
    ctx.put("investigation_cases", upd)
    return upd


def link_evidence(ctx: Ctx, case_id: str, req: dict) -> dict:
    _require_regulator(ctx, "link evidence")

    def body():
        c = _case(ctx, case_id)
        if c["status"] not in CASE_ACTIVE:
            raise ApiError("case_not_active", "Reopen the case before adding evidence.")
        kind, rid = str(req.get("type") or ""), str(req.get("id") or "").strip().upper()
        if kind not in EVIDENCE_TYPES:
            raise ApiError("validation_failed", "Unknown evidence type.", {"type": ", ".join(EVIDENCE_TYPES)})
        doc = _evidence_doc(ctx, kind, rid)
        if doc is None:
            raise ApiError("not_found", f"{kind} {rid} not found.")
        if kind in ("alert", "finding"):
            key = ctx.data.get("unique_keys", f"case_link__{kind}__{rid}")
            if key and key["caseId"] != c["id"]:
                other = ctx.get("investigation_cases", key["caseId"])
                if other and other["status"] in CASE_ACTIVE:
                    raise ApiError("already_linked", f"{rid} already belongs to active case {other['id']}.")
        ev = _capture(ctx, c["id"], kind, rid, str(req.get("reason") or "linked during the investigation")[:300])
        upd = dict(c)
        _merge(upd, _related(ctx, kind, doc))
        if kind == "alert" and rid not in upd["linkedAlertIds"]:
            upd["linkedAlertIds"] = upd["linkedAlertIds"] + [rid]
        if kind == "finding" and rid not in upd["linkedFindingIds"]:
            upd["linkedFindingIds"] = upd["linkedFindingIds"] + [rid]
        cat = doc.get("category") if kind == "alert" else doc.get("kind") if kind == "finding" else kind
        upd["evidenceCategories"] = sorted(set(upd["evidenceCategories"]) | ({cat} if cat else set()))
        upd["stateCodes"] = _states(ctx, upd["organizationIds"])
        upd = _touch(ctx, upd)
        if kind in ("alert", "finding") and ctx.data.get("unique_keys", f"case_link__{kind}__{rid}") is None:
            _link_primary(ctx, upd, kind, rid)
        _event(ctx, c["id"], "evidence_linked", f"Evidence linked: {kind} {rid}", refs=[rid])
        ctx.event(ctx.actor, f"Linked {kind} {rid} to {c['id']}", "investigation", c["id"],
                  org_ids=upd["organizationIds"], driver_ids=[])
        return {"case": case_out(upd), "evidence": to_wire(ev)}

    return once(ctx, "case_link_evidence", {**req, "caseId": case_id}, body)


def add_note(ctx: Ctx, case_id: str, req: dict) -> dict:
    _require_regulator(ctx, "write case notes")

    def body():
        c = _case(ctx, case_id)
        text = _reason(req, "text", 3)
        _touch(ctx, c)
        eid = _event(ctx, c["id"], "note", text)                 # regulator-only (visibility="regulator")
        ctx.event(ctx.actor, f"Case note on {c['id']} (regulator-only)", "investigation", c["id"], org_ids=[],
                  driver_ids=[])
        return {"eventId": eid}

    return once(ctx, "case_note", {**req, "caseId": case_id}, body)


def assign_case(ctx: Ctx, case_id: str, req: dict) -> dict:
    _require_regulator(ctx, "assign reviewers")

    def body():
        c = _case(ctx, case_id)
        a = _assignee(ctx, req.get("assigneeUid"))
        prev = (c.get("assignee") or {}).get("label")
        upd = _touch(ctx, c, assignee=a)
        _event(ctx, c["id"], "assigned", f"Reviewer {'changed from ' + prev + ' to ' if prev else 'set to '}"
                                         f"{a['label']}")
        ctx.event(ctx.actor, f"Assigned {c['id']} to {a['label']}", "investigation", c["id"], org_ids=[],
                  driver_ids=[])
        return {"case": case_out(upd)}

    return once(ctx, "case_assign", {**req, "caseId": case_id}, body)


def transition_case(ctx: Ctx, case_id: str, req: dict) -> dict:
    _require_regulator(ctx, "change case status")

    def body():
        c = _case(ctx, case_id)
        nxt = req.get("status")
        if nxt not in CASE_NEXT.get(c["status"], set()):
            raise ApiError("conflict", f'A case that is "{CASE_LABELS.get(c["status"])}" cannot become '
                                       f'"{CASE_LABELS.get(nxt, nxt)}".')
        reason = _reason(req)
        changes: dict = {"status": nxt}
        if nxt == "resolved":
            outcome = req.get("outcome")
            if outcome not in RESOLUTION_OUTCOMES:
                raise ApiError("validation_failed", "Choose the resolution outcome.",
                               {"outcome": ", ".join(RESOLUTION_OUTCOMES)})
            changes["resolution"] = {"outcome": outcome, "remarks": reason, "at": ctx.now(), "by": ctx.actor.uid,
                                     "official": False}
        if nxt == "reopened":
            changes["reopenedAt"] = ctx.now()
        upd = _touch(ctx, c, **changes)
        if nxt == "resolved":
            _settle_links(ctx, upd, reason)
        _event(ctx, c["id"], "status", f"{CASE_LABELS[c['status']]} → {CASE_LABELS[nxt]}: {reason}",
               extra={"fromStatus": c["status"], "toStatus": nxt})
        ctx.event(ctx.actor, f"Case {c['id']} {CASE_LABELS[c['status']]} → {CASE_LABELS[nxt]} – {reason}",
                  "investigation", c["id"], org_ids=upd["organizationIds"], driver_ids=[])
        if nxt == "resolved":
            for org in upd.get("disclosedToOrganizationIds") or []:
                ctx.notify_org(org, f"The regulator closed its review {c['id']} (academic demo).",
                               _org_route(ctx, org))
        return {"case": case_out(upd), "openCargoObligations": cargo_obligations(ctx, upd)}

    return once(ctx, "case_transition", {**req, "caseId": case_id}, body)


def _settle_links(ctx: Ctx, case: dict, reason: str) -> None:
    """Resolving the case resolves its linked review records (never holds, never trucks)."""
    for aid in case.get("linkedAlertIds") or []:
        a = ctx.get("alerts", aid)
        if a and a.get("status") in ("acknowledged", "investigating"):
            ctx.put("alerts", {**a, "status": "resolved", "statusChangedAt": ctx.now(),
                               "statusChangedBy": ctx.actor.uid,
                               "triage": {**(a.get("triage") or {}), "resolution": "case_resolved"}})
    for fid in case.get("linkedFindingIds") or []:
        f = ctx.get("surveillance_findings", fid)
        if f and f.get("reviewStatus") not in ("resolved",):
            ctx.put("surveillance_findings", {**f, "reviewStatus": "resolved", "reviewHistory": list(
                f.get("reviewHistory") or []) + [{"status": "resolved", "note": f"Case {case['id']} resolved: {reason}",
                                                   "by": ctx.actor.uid, "at": ctx.now()}]})


def cargo_obligations(ctx: Ctx, case: dict) -> list[dict]:
    """Cartons of linked shipments that are still not received – they stay with the driver / truck."""
    out = []
    for sid in case.get("shipmentIds") or []:
        s = ctx.get("shipments", sid)
        if not s:
            continue
        done = set(s.get("receivedPackageIds") or []) | set(s.get("writtenOffPackageIds") or [])
        missing = [p for p in s.get("packageIds") or [] if p not in done]
        if missing and s.get("status") in ("partially_received", "awaiting_receipt", "in_transit"):
            truck = ctx.truck(s.get("truckId")) if s.get("truckId") else None
            out.append({"shipmentId": sid, "status": s.get("status"), "missingPackageIds": missing,
                        "driverId": s.get("driverId"), "truckId": s.get("truckId"),
                        "truckStillAssigned": bool(truck and truck.get("activeShipmentId") == sid)})
    return out


def note_reconciliation(ctx: Ctx, shipment_id: str, received: list[str], missing: list[str]) -> None:
    """Called inside the delivery receipt transaction: active cases about this shipment get a timeline entry."""
    for c in ctx.data.where("investigation_cases", "shipmentIds", "array_contains", shipment_id):
        if c.get("status") not in CASE_ACTIVE:
            continue
        txt = (f"Reconciliation: {len(received)} carton(s) of {shipment_id} received by the authorised receipt "
               f"operation ({', '.join(received)})" + (f"; still missing: {', '.join(missing)}" if missing else
                                                      "; nothing outstanding any more."))
        _event(ctx, c["id"], "reconciliation", txt, refs=[shipment_id, *received])
        ctx.put("investigation_cases", {**c, "latestActivityAt": ctx.now()})


# ===================================================================== clarifications (Module L)
def _org_route(ctx: Ctx, org_id: str) -> str:
    t = (ctx.org(org_id) or {}).get("type", "")
    return f"/{t}/regulator-requests" if t else "/"


def request_clarification(ctx: Ctx, case_id: str, req: dict) -> dict:
    _require_regulator(ctx, "request clarification")

    def body():
        c = _case(ctx, case_id)
        if c["status"] not in CASE_ACTIVE:
            raise ApiError("case_not_active", "Reopen the case first.")
        rtype, rid = req.get("recipientType"), str(req.get("recipientId") or "").strip().upper()
        if rtype == "organization" and rid not in (c.get("organizationIds") or []):
            raise ApiError("validation_failed", "The recipient must be an organisation involved in this case.",
                           {"recipientId": "Involved organisation."})
        if rtype == "driver" and rid not in (c.get("driverIds") or []):
            raise ApiError("validation_failed", "The recipient must be a driver involved in this case.",
                           {"recipientId": "Involved driver."})
        if rtype not in ("organization", "driver"):
            raise ApiError("validation_failed", "Recipient: organisation or driver.", {"recipientType": "?"})
        question = _reason(req, "question", 10)
        days = int(req.get("dueDays") or 5)
        if not 1 <= days <= 30:
            raise ApiError("validation_failed", "Response deadline: 1–30 days.", {"dueDays": "1–30"})
        refs = [str(r).strip().upper() for r in req.get("refs") or [] if str(r).strip()][:20]
        now = ctx.now()
        rq = {"id": ctx.data.next_id("CLR", 4), "caseId": c["id"], "recipientType": rtype, "recipientId": rid,
              "question": question, "refs": refs, "requestedAt": now, "dueAt": now + timedelta(days=days),
              "status": "requested", "requestedBy": ctx.actor.uid, "responses": [], "reviews": [],
              "respondedAt": None}
        ctx.put("clarification_requests", rq)
        disclosed = sorted(set(c.get("disclosedToOrganizationIds") or []) | ({rid} if rtype == "organization" else
                                                                             set()))
        changes = {"disclosedToOrganizationIds": disclosed}
        if "awaiting_clarification" in CASE_NEXT.get(c["status"], set()):
            changes["status"] = "awaiting_clarification"
        upd = _touch(ctx, c, **changes)
        _event(ctx, c["id"], "clarification_requested", f"Clarification {rq['id']} requested from {rid}: {question}",
               visibility="shared", refs=[rq["id"], *refs], extra={"clarificationId": rq["id"]})
        ctx.event(ctx.actor, f"Requested clarification {rq['id']} from {rid} ({c['id']})", "clarification", rq["id"],
                  org_ids=[rid] if rtype == "organization" else [], driver_ids=[rid] if rtype == "driver" else [])
        msg = (f"The regulator (academic demo) asks for a clarification ({rq['id']}) – reply by "
               f"{rq['dueAt'].date().isoformat()}.")
        if rtype == "organization":
            ctx.notify_org(rid, msg, _org_route(ctx, rid))
        else:
            ctx.notify_driver(rid, msg, "/driver/regulator-requests")
        return {"clarification": clarification_out(rq, for_regulator=True), "case": case_out(upd)}

    return once(ctx, "clarification_request", {**req, "caseId": case_id}, body)


def _clarification(ctx: Ctx, clr_id: str) -> dict:
    r = ctx.get("clarification_requests", str(clr_id).strip().upper())
    if r is None:
        raise ApiError("not_found", "Clarification request not found.")
    return r


def _is_recipient(ctx: Ctx, r: dict) -> bool:
    v = ctx.actor
    return (r["recipientType"] == "organization" and v.organizationId == r["recipientId"]) or \
           (r["recipientType"] == "driver" and v.driverId == r["recipientId"])


def clarification_out(r: dict, *, for_regulator: bool) -> dict:
    out = {k: r.get(k) for k in ("id", "caseId", "recipientType", "recipientId", "question", "refs", "requestedAt",
                                 "dueAt", "status", "respondedAt", "responses")}
    out["reviews"] = [x for x in r.get("reviews") or [] if for_regulator or x.get("shared")]
    out["overdue"] = r.get("status") in ("requested", "further_information_requested")
    return to_wire(out)


def respond_clarification(ctx: Ctx, clr_id: str, req: dict) -> dict:
    def body():
        r = _clarification(ctx, clr_id)
        if not _is_recipient(ctx, r):
            raise ApiError("forbidden", "This request is addressed to another organisation.")
        if r["status"] not in ("requested", "further_information_requested"):
            raise ApiError("conflict", "This request is not waiting for a response.")
        text = _reason(req, "text", 10)
        docs = [str(d).strip().upper() for d in req.get("documentIds") or []][:5]
        owner = ctx.actor.organizationId or ctx.actor.driverId
        for d in docs:
            doc = ctx.get("documents", d)
            if doc is None or doc.get("ownerId") != owner:
                raise ApiError("validation_failed", f"{d} is not one of your uploaded documents.",
                               {"documentIds": "Own uploaded documents only."})
        now = ctx.now()
        resp = {"n": len(r.get("responses") or []) + 1, "text": text, "documentIds": docs,
                "documentChecksums": {d: ctx.get("documents", d).get("sha256") for d in docs}, "by": ctx.actor.uid,
                "byLabel": ctx.actor_label(ctx.actor), "at": now}
        upd = {**r, "responses": list(r.get("responses") or []) + [resp], "status": "responded", "respondedAt": now}
        ctx.put("clarification_requests", upd)
        c = _case(ctx, r["caseId"])
        _touch(ctx, c)
        _event(ctx, c["id"], "clarification_response", f"{resp['byLabel']} responded to {r['id']}"
                                                         + (f" with {len(docs)} document(s)" if docs else ""),
               visibility="shared", refs=[r["id"], *docs], extra={"clarificationId": r["id"]})
        ctx.event(ctx.actor, f"Responded to clarification {r['id']}", "clarification", r["id"],
                  org_ids=[ctx.actor.organizationId] if ctx.actor.organizationId else [],
                  driver_ids=[ctx.actor.driverId] if ctx.actor.driverId else [])
        ctx.notify_regulators(f"Clarification {r['id']} answered by {resp['byLabel']} (case {c['id']}).",
                              f"/regulator/investigations/{c['id']}")
        return {"clarification": clarification_out(upd, for_regulator=False)}

    return once(ctx, "clarification_respond", {**req, "clarificationId": clr_id}, body)


def review_clarification(ctx: Ctx, clr_id: str, req: dict) -> dict:
    _require_regulator(ctx, "review clarifications")

    def body():
        r = _clarification(ctx, clr_id)
        outcome = req.get("outcome")
        if outcome not in ("accepted", "further_information_requested", "withdrawn"):
            raise ApiError("validation_failed", "Outcome: accepted, further_information_requested or withdrawn.",
                           {"outcome": "?"})
        if outcome in ("accepted", "further_information_requested") and r["status"] != "responded":
            raise ApiError("conflict", "There is no new response to review.")
        remarks = _reason(req, "remarks", 5)
        shared = bool(req.get("shareRemarks", True))
        rev = {"outcome": outcome, "remarks": remarks, "shared": shared, "by": ctx.actor.uid, "at": ctx.now()}
        upd = {**r, "status": outcome, "reviews": list(r.get("reviews") or []) + [rev]}
        if outcome == "further_information_requested":
            upd["dueAt"] = ctx.now() + timedelta(days=int(req.get("dueDays") or 5))
        ctx.put("clarification_requests", upd)
        c = _case(ctx, r["caseId"])
        changes = {}
        if outcome == "accepted" and c["status"] == "awaiting_clarification":
            changes["status"] = "under_review"
        _touch(ctx, c, **changes)
        _event(ctx, c["id"], "clarification_reviewed", f"Clarification {r['id']}: {outcome.replace('_', ' ')} – "
                                                       f"{remarks if shared else '(remarks regulator-only)'}",
               visibility="shared" if shared else "regulator", refs=[r["id"]], extra={"clarificationId": r["id"]})
        ctx.event(ctx.actor, f"Reviewed clarification {r['id']}: {outcome}", "clarification", r["id"], org_ids=[],
                  driver_ids=[])
        msg = {"accepted": f"Your clarification {r['id']} was accepted by the regulator (academic demo).",
               "further_information_requested": f"The regulator asks for more information on {r['id']}: {remarks}"
               if shared else f"The regulator asks for more information on {r['id']}.",
               "withdrawn": f"The clarification request {r['id']} was withdrawn."}[outcome]
        if r["recipientType"] == "organization":
            ctx.notify_org(r["recipientId"], msg, _org_route(ctx, r["recipientId"]))
        else:
            ctx.notify_driver(r["recipientId"], msg, "/driver/regulator-requests")
        return {"clarification": clarification_out(upd, for_regulator=True)}

    return once(ctx, "clarification_review", {**req, "clarificationId": clr_id}, body)


def my_requests(ctx: Ctx) -> dict:
    """Organisation / driver inbox: clarification requests addressed to me + decisions communicated to me."""
    v = ctx.actor
    if v.is_regulator:
        raise ApiError("forbidden", "The regulator uses the investigations pages.")
    rtype, rid = ("organization", v.organizationId) if v.organizationId else ("driver", v.driverId)
    reqs = [clarification_out(r, for_regulator=False)
            for r in ctx.data.where("clarification_requests", "recipientId", "==", rid or "-")
            if r["recipientType"] == rtype]
    decs = [decision_out(d) for d in ctx.data.where("regulatory_decisions", "communicatedTo", "array_contains",
                                                    rid or "-")]
    return {"requests": sorted(reqs, key=lambda x: x["requestedAt"], reverse=True),
            "decisions": sorted(decs, key=lambda x: x["at"], reverse=True)}


def clarification_detail(ctx: Ctx, clr_id: str) -> dict:
    r = _clarification(ctx, clr_id)
    if ctx.actor.is_regulator:
        return clarification_out(r, for_regulator=True)
    if not _is_recipient(ctx, r):
        raise ApiError("forbidden", "This request is addressed to another organisation.")
    return clarification_out(r, for_regulator=False)


# ===================================================================== decisions / interventions (Module M)
def decision_out(d: dict) -> dict:
    return to_wire({k: d.get(k) for k in ("id", "caseId", "type", "label", "reason", "message", "packageIds",
                                          "shipmentId", "targetOrgId", "at", "official", "policy", "ledgerEventIds",
                                          "communicatedTo", "effects")})


def _pkgs(ctx: Ctx, case: dict, req: dict, *, must_be_linked: bool = True) -> list[dict]:
    ids = sorted({str(p).strip().upper() for p in req.get("packageIds") or [] if str(p).strip()})
    if not ids:
        raise ApiError("validation_failed", "Choose the cartons.", {"packageIds": "At least one carton."})
    out = []
    for pid in ids:
        p = ctx.package(pid)
        if p is None:
            raise ApiError("not_found", f"Carton {pid} not found.")
        if must_be_linked and pid not in set(case.get("packageIds") or []) and \
                p.get("lastReceivedShipmentId") not in set(case.get("shipmentIds") or []) and \
                p.get("holdShipmentId") not in set(case.get("shipmentIds") or []) and \
                p.get("batchId") not in set(case.get("batchIds") or []):
            raise ApiError("not_in_case", f"Carton {pid} is not part of the evidence of {case['id']}. Link it first.")
        out.append(p)
    return out


def record_decision(ctx: Ctx, case_id: str, req: dict) -> dict:
    _require_regulator(ctx, "record regulatory decisions")

    def body():
        from . import delivery as DV
        from . import domain as D
        from .chain import events as L

        c = _case(ctx, case_id)
        if c["status"] not in CASE_ACTIVE:
            raise ApiError("case_not_active", "Reopen the case before recording a decision.")
        dtype = req.get("type")
        if dtype not in DECISIONS:
            raise ApiError("validation_failed", "Unknown decision type.", {"type": ", ".join(DECISIONS)})
        reason = _reason(req, "reason", 10)
        if req.get("confirm") is not True:
            raise ApiError("confirmation_required", "Tick the confirmation box first.")
        now = ctx.now()
        did = ctx.data.next_id("RDC", 4)
        effects, ledger_ids, pids, communicated = [], [], [], []
        recon_result = None
        target = str(req.get("targetOrgId") or "").strip().upper() or None
        if target and target not in (c.get("organizationIds") or []):
            raise ApiError("validation_failed", "The organisation must be involved in the case.", {"targetOrgId": "?"})
        if dtype == "apply_quality_hold":
            pkgs = _pkgs(ctx, c, req)
            for p in pkgs:
                if p.get("state") != "available":
                    raise ApiError("not_eligible", f"{p['id']} is '{p.get('state')}' – only available stock can be "
                                                   "put on a demo quality hold.")
                if p.get("custodianType") != "facility":
                    raise ApiError("not_eligible", f"{p['id']} is in transit with a driver – hold it after receipt.")
            audit = ctx.event(ctx.actor, f"Authorised demo quality hold on {len(pkgs)} carton(s) – case {c['id']}: "
                                         f"{reason} (simulated, not an official decision)", "investigation", c["id"],
                              org_ids=sorted({p['ownerOrgId'] for p in pkgs}))
            held = []
            for p in pkgs:
                upd = {**p, "state": "held", "holdKind": "regulatory_review",
                       "holdReason": f"Authorised demo quality hold – investigation {c['id']}: {reason}",
                       "heldAt": now, "holdCaseId": c["id"], "holdDecisionId": did, "holdDecision": None,
                       "holdAlertIds": list(c.get("linkedAlertIds") or [])}
                ctx.put("packages", upd)
                held.append(upd)
                DV.refresh_batch(ctx, p["batchId"])
            ledger_ids.append(L.record_regulatory_hold(ctx, c["id"], held, did, audit))
            pids = [p["id"] for p in pkgs]
            effects.append(f"{len(pids)} carton(s) now on demo quality hold – counted in inventory, excluded from "
                           "reservation and dispensing.")
            communicated = sorted({p["ownerOrgId"] for p in pkgs})
        elif dtype in ("retain_hold", "release_hold"):
            pkgs = _pkgs(ctx, c, req)
            for p in pkgs:
                if p.get("state") != "held":
                    raise ApiError("not_held", f"{p['id']} is not on quality hold.")
            for p in pkgs:
                res = DV.apply_hold_decision(ctx, p, "release" if dtype == "release_hold" else "keep_hold",
                                             f"{reason} (case {c['id']})", case_id=c["id"])
                ledger_ids.append(res["ledgerEventId"])
            pids = [p["id"] for p in pkgs]
            effects.append(f"{len(pids)} carton(s) " + ("released to stock (demo – not a medical safety judgement)."
                                                        if dtype == "release_hold" else "kept on quality hold."))
            communicated = sorted({p["ownerOrgId"] for p in pkgs})
        elif dtype == "flag_for_quality_review":
            pkgs = _pkgs(ctx, c, req)
            for p in pkgs:
                ctx.put("packages", {**p, "qualityReviewFlag": {"caseId": c["id"], "decisionId": did, "at": now,
                                                               "note": "Flag only – stock eligibility unchanged."}})
            pids = [p["id"] for p in pkgs]
            effects.append(f"{len(pids)} carton(s) flagged for demo quality review (eligibility unchanged).")
        elif dtype == "record_unresolved_discrepancy":
            sid = str(req.get("shipmentId") or "").strip().upper()
            if sid not in (c.get("shipmentIds") or []):
                raise ApiError("validation_failed", "Choose a shipment of this case.", {"shipmentId": "?"})
            obligations = [o for o in cargo_obligations(ctx, c) if o["shipmentId"] == sid]
            if not obligations:
                raise ApiError("conflict", f"{sid} has no unreceived cartons.")
            pids = obligations[0]["missingPackageIds"]
            effects.append(f"Unresolved discrepancy recorded: {', '.join(pids)} – custody stays with driver "
                           f"{obligations[0]['driverId']}, the truck stays assigned, nothing is written off.")
        elif dtype == "record_permanent_loss":
            from . import reconciliation as RC

            res = RC.record_permanent_loss(ctx, c, req, did, reason)
            effects += res["effects"]
            ledger_ids += res["ledgerIds"]
            pids = res["packageIds"]
            communicated = res["communicated"]
            recon_result = res["reconciliation"]
        elif dtype == "request_correction":
            if not target:
                raise ApiError("validation_failed", "Choose the organisation.", {"targetOrgId": "Required."})
            communicated = [target]
            effects.append(f"Correction requested from {target}.")
        else:
            effects.append(DECISIONS[dtype] + ".")
        if req.get("communicate") and target and target not in communicated:
            communicated.append(target)
        message = str(req.get("message") or "").strip()[:1000] or None
        dec = {"id": did, "caseId": c["id"], "type": dtype, "label": DECISIONS[dtype], "reason": reason,
               "message": message, "packageIds": pids, "shipmentId": req.get("shipmentId"), "targetOrgId": target,
               "by": ctx.actor.uid, "at": now, "official": False, "policy": POLICY,
               "ledgerEventIds": [x for x in ledger_ids if x], "communicatedTo": communicated, "effects": effects}
        ctx.put("regulatory_decisions", dec)
        changes = {"disclosedToOrganizationIds": sorted(set(c.get("disclosedToOrganizationIds") or []) |
                                                        set(communicated))}
        if c["status"] in ("open", "under_review", "reopened", "awaiting_clarification") and \
                "decision_pending" in CASE_NEXT.get(c["status"], set()) and dtype != "escalate_manual_review":
            changes["status"] = "decision_pending"
        upd = _touch(ctx, c, **changes)
        _event(ctx, c["id"], "decision", f"Decision {did}: {DECISIONS[dtype]} – {reason}. " + " ".join(effects),
               visibility="shared" if communicated else "regulator", refs=[did, *pids],
               extra={"decisionId": did, "ledgerEventIds": dec["ledgerEventIds"]})
        for org in communicated:
            ctx.notify_org(org, f"Regulator decision {did} (academic demo): {DECISIONS[dtype]}. "
                                + (message or reason), _org_route(ctx, org))
        _ = D  # (domain rules are applied inside the reused hold operations)
        out = {"decision": decision_out(dec), "case": case_out(upd)}
        if recon_result is not None:
            out["reconciliation"] = to_wire(recon_result)
        return out

    return once(ctx, "case_decision", {**req, "caseId": case_id}, body)
