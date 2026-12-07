"""Stage 10 endpoints – regulatory surveillance centre (tag "S. regulatory surveillance").

Contracts: docs/DATA_API_CONTRACTS.md §17. Roles (server-side, never from the client):
* regulator – surveillance summary, India map (operational + research), state drill-down, triage, investigations,
  clarifications (send / review), decisions, reports, assessment jobs;
* organisation users / drivers – only ``/clarifications/mine`` and the requests addressed to them (read + respond).
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel, ConfigDict, Field

from . import geo
from . import investigations as INV
from . import jobs
from . import surveillance as SV
from .auth import active_actor
from .errors import ApiError
from .operations import Actor
from .records import to_wire


class Req(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TriageActionRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    source: Literal["alert", "finding"]
    id: str = Field(min_length=3, max_length=40)
    action: Literal["acknowledge", "start_review", "no_action", "resolve", "reopen", "assign", "note", "set_deadline",
                    "classify"]
    classification: Optional[str] = Field(default=None, max_length=40)       # Stage 11
    duplicateOf: Optional[str] = Field(default=None, max_length=40)
    reason: Optional[str] = Field(default=None, max_length=2000)
    text: Optional[str] = Field(default=None, max_length=2000)
    assigneeUid: Optional[str] = Field(default=None, max_length=60)
    days: Optional[int] = None


class EvidenceRef(Req):
    type: Literal["alert", "finding", "ml_assessment", "ocr_assessment", "compliance_assessment", "ledger_event",
                  "shipment", "package", "document"]
    id: str = Field(min_length=3, max_length=200)


class CreateCaseRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=140)
    summary: Optional[str] = Field(default=None, max_length=2000)
    priority: Literal["high", "medium", "low"] = "medium"
    alertIds: list[str] = Field(default_factory=list, max_length=30)
    findingIds: list[str] = Field(default_factory=list, max_length=30)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=30)
    assigneeUid: Optional[str] = Field(default=None, max_length=60)
    origin: Optional[Literal["manual", "triage", "escalated_stage9"]] = None


class LinkEvidenceRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    type: Literal["alert", "finding", "ml_assessment", "ocr_assessment", "compliance_assessment", "ledger_event",
                  "shipment", "package", "document"]
    id: str = Field(min_length=3, max_length=200)
    reason: Optional[str] = Field(default=None, max_length=300)


class NoteRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=2000)


class AssignRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    assigneeUid: str = Field(min_length=1, max_length=60)


class TransitionRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    status: Literal["open", "under_review", "awaiting_clarification", "decision_pending", "resolved", "closed",
                    "reopened"]
    reason: str = Field(min_length=1, max_length=2000)
    outcome: Optional[str] = Field(default=None, max_length=60)


class ClarificationRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    recipientType: Literal["organization", "driver"]
    recipientId: str = Field(min_length=3, max_length=30)
    question: str = Field(min_length=1, max_length=2000)
    refs: list[str] = Field(default_factory=list, max_length=20)
    dueDays: int = 5


class RespondRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=4000)
    documentIds: list[str] = Field(default_factory=list, max_length=5)


class ReviewClarificationRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    outcome: Literal["accepted", "further_information_requested", "withdrawn"]
    remarks: str = Field(min_length=1, max_length=2000)
    shareRemarks: bool = True
    dueDays: Optional[int] = None


class DecisionRequest(Req):
    clientRequestId: str = Field(min_length=1, max_length=100)
    type: Literal["no_further_action", "request_correction", "flag_for_quality_review", "apply_quality_hold",
                  "retain_hold", "release_hold", "record_unresolved_discrepancy", "escalate_manual_review",
                  "record_permanent_loss"]
    reason: str = Field(min_length=1, max_length=2000)
    confirm: bool = False
    packageIds: list[str] = Field(default_factory=list, max_length=50)
    shipmentId: Optional[str] = Field(default=None, max_length=30)
    targetOrgId: Optional[str] = Field(default=None, max_length=30)
    communicate: bool = False
    message: Optional[str] = Field(default=None, max_length=1000)
    # Stage 11: loss disposition without a clarification request needs a documented reason
    clarificationUnavailableReason: Optional[str] = Field(default=None, max_length=500)


def build_router(service) -> APIRouter:
    r = APIRouter(tags=["S. regulatory surveillance"])
    A = Depends(active_actor)

    def reg(v: Actor) -> None:
        if not v.is_regulator:
            raise ApiError("forbidden", "Only the regulator can use the surveillance centre.")

    def db():
        from .firebase import db as _db

        return _db()

    def write(v: Actor, fn, *args) -> Any:
        try:
            return to_wire(service.write(v, fn, *args))
        finally:
            SV.invalidate()

    # ------------------------------------------------------------------ surveillance centre (A–F)
    @r.get("/surveillance/summary")
    def summary(v: Actor = A):
        reg(v)
        return to_wire(SV.summary())

    @r.get("/surveillance/regions")
    def regions(v: Actor = A):
        return {"scheme": geo.SCHEME, "regions": geo.regions(), "unassigned": geo.UNASSIGNED,
                "layers": {k: x["label"] for k, x in SV.LAYERS.items()}, "researchLayers": SV.RESEARCH_LAYERS,
                "periods": list(SV.PERIODS)}

    @r.get("/surveillance/map")
    def geo_map(mode: str = Query("operational", pattern="^(operational|research)$"),
                layer: str = Query("findings", max_length=20), period: str = Query("30d", pattern="^(7d|30d|90d|all)$"),
                dataset: str = Query("full-s20261201", pattern=r"^[a-z]+-s\d+$"), v: Actor = A):
        reg(v)
        try:
            if mode == "research":
                return to_wire(SV.research_map(dataset, layer if layer in SV.RESEARCH_LAYERS else "ml"))
            return to_wire(SV.operational_map(layer, period))
        except ValueError as exc:
            raise ApiError("validation_failed", str(exc), {"layer": "unknown"})

    @r.get("/surveillance/states/{code}")
    def state(code: str, period: str = Query("30d", pattern="^(7d|30d|90d|all)$"), page: int = Query(1, ge=1),
              size: int = Query(20, ge=5, le=100), v: Actor = A):
        reg(v)
        c = code.strip().upper()
        if c != geo.UNASSIGNED and geo.normalize(c) == geo.UNASSIGNED:
            raise ApiError("not_found", "Unknown state or union territory.")
        return to_wire(SV.state_detail(c, period, page, size))

    # ------------------------------------------------------------------ triage (G / H / J)
    @r.get("/triage")
    def triage(q: Optional[str] = Query(None, max_length=80), source: Optional[str] = Query(None, max_length=10),
               type: Optional[str] = Query(None, max_length=40), severity: Optional[str] = Query(None, max_length=10),
               status: Optional[str] = Query(None, max_length=30), org: Optional[str] = Query(None, max_length=30),
               state: Optional[str] = Query(None, max_length=12), shipment: Optional[str] = Query(None, max_length=30),
               assignee: Optional[str] = Query(None, max_length=60), case: Optional[str] = Query(None, max_length=10),
               overdue: bool = False, period: str = Query("all", pattern="^(7d|30d|90d|all)$"),
               sort: str = Query("severity", pattern="^(severity|time)$"), page: int = Query(1, ge=1),
               size: int = Query(25, ge=5, le=100), v: Actor = A):
        reg(v)
        return to_wire(SV.triage(dict(q=q, source=source, type=type, severity=severity, status=status, org=org,
                                      state=state, shipment=shipment, assignee=assignee, case=case, overdue=overdue,
                                      period=period, sort=sort, page=page, size=size)))

    @r.post("/triage/action")
    def triage_action(body: TriageActionRequest, v: Actor = A):
        return write(v, INV.triage_action, body.model_dump())

    @r.get("/triage/escalated")
    def escalated(v: Actor = A):
        reg(v)
        return {"items": to_wire(SV.escalated_queue())}

    @r.get("/triage/{source}/{record_id}/history")
    def triage_history(source: str, record_id: str, v: Actor = A):
        reg(v)
        rows = [s.to_dict() for s in db().collection("review_events").where(
            filter=FieldFilter("sourceId", "==", record_id.upper())).limit(200).stream()]
        return {"items": to_wire(sorted((x for x in rows if x["source"] == source), key=lambda x: x["at"]))}

    @r.get("/regulators")
    def reviewers(v: Actor = A):
        reg(v)
        return {"items": [{"uid": s.id, "label": (s.to_dict() or {}).get("displayName")} for s in db().collection(
            "users").where(filter=FieldFilter("role", "==", "regulator")).limit(50).stream()]}

    # ------------------------------------------------------------------ investigations (I–O)
    @r.get("/investigations")
    def cases(status: str = Query("all", pattern="^(all|active|open|under_review|awaiting_clarification|"
                                                    "decision_pending|resolved|closed|reopened)$"),
              q: Optional[str] = Query(None, max_length=80), v: Actor = A):
        reg(v)
        rows = SV.load()["cases"]
        if status == "active":
            rows = [c for c in rows if c["status"] in INV.CASE_ACTIVE]
        elif status == "resolved":
            rows = [c for c in rows if c["status"] in ("resolved", "closed")]
        elif status != "all":
            rows = [c for c in rows if c["status"] == status]
        if q:
            ql = q.lower()
            rows = [c for c in rows if ql in (c["id"] + " " + c["title"] + " " + " ".join(c.get("organizationIds") or [])
                                              ).lower()]
        now = SV.now()
        out = []
        for c in rows:
            x = INV.case_out(c)
            x["overdue"] = c["status"] in INV.CASE_ACTIVE and bool(c.get("deadlineAt")) and c["deadlineAt"] < now
            out.append(x)
        return {"items": out, "total": len(out)}

    @r.post("/investigations", status_code=201)
    def create_case(body: CreateCaseRequest, v: Actor = A):
        payload = body.model_dump()
        payload["evidence"] = [e for e in payload["evidence"]]
        return write(v, INV.create_case, payload)

    @r.get("/investigations/{case_id}")
    def case_detail(case_id: str, v: Actor = A):
        reg(v)
        return to_wire(_case_detail(db(), case_id.strip().upper()))

    @r.post("/investigations/{case_id}/evidence")
    def link(case_id: str, body: LinkEvidenceRequest, v: Actor = A):
        return write(v, INV.link_evidence, case_id.upper(), body.model_dump())

    @r.post("/investigations/{case_id}/notes")
    def note(case_id: str, body: NoteRequest, v: Actor = A):
        return write(v, INV.add_note, case_id.upper(), body.model_dump())

    @r.post("/investigations/{case_id}/assign")
    def assign(case_id: str, body: AssignRequest, v: Actor = A):
        return write(v, INV.assign_case, case_id.upper(), body.model_dump())

    @r.post("/investigations/{case_id}/transition")
    def transition(case_id: str, body: TransitionRequest, v: Actor = A):
        return write(v, INV.transition_case, case_id.upper(), body.model_dump())

    @r.post("/investigations/{case_id}/clarifications", status_code=201)
    def clarify(case_id: str, body: ClarificationRequest, v: Actor = A):
        return write(v, INV.request_clarification, case_id.upper(), body.model_dump())

    @r.post("/investigations/{case_id}/decisions", status_code=201)
    def decide(case_id: str, body: DecisionRequest, v: Actor = A):
        payload = body.model_dump()
        if body.type != "record_permanent_loss" or not body.shipmentId:
            return write(v, INV.record_decision, case_id.upper(), payload)
        # Stage 11: a loss disposition may complete the journey -> same engine lock + RTDB projection as a receipt
        from .sim.engine import get_engine

        s = db().collection("shipments").document(body.shipmentId.strip().upper()).get()
        jid = (s.to_dict() or {}).get("journeyId") if s.exists else None
        eng = get_engine()
        if not jid:
            return write(v, INV.record_decision, case_id.upper(), payload)
        with eng.lock_for(jid):
            result = write(v, INV.record_decision, case_id.upper(), payload)
            rec = result.get("reconciliation") or {}
            synced = eng.complete_journey(jid, {**rec["journey"], "status": "completed"}) \
                if rec.get("journeyCompleted") and rec.get("journey") else True
        return {**result, "realtimeSync": "written" if synced else "pending"}

    # ------------------------------------------------------------------ clarifications (L)
    @r.get("/clarifications/mine")
    def mine(v: Actor = A):
        return to_wire(service.read(v, INV.my_requests))

    @r.get("/clarifications/{clr_id}")
    def clarification(clr_id: str, v: Actor = A):
        return to_wire(service.read(v, INV.clarification_detail, clr_id.upper()))

    @r.post("/clarifications/{clr_id}/respond")
    def respond(clr_id: str, body: RespondRequest, v: Actor = A):
        return write(v, INV.respond_clarification, clr_id.upper(), body.model_dump())

    @r.post("/clarifications/{clr_id}/review")
    def review(clr_id: str, body: ReviewClarificationRequest, v: Actor = A):
        return write(v, INV.review_clarification, clr_id.upper(), body.model_dump())

    # ------------------------------------------------------------------ reports (V)
    @r.get("/reports/{kind}")
    def report(kind: str, format: str = Query("json", pattern="^(json|csv|pdf)$"),
               period: str = Query("30d", pattern="^(7d|30d|90d|all)$"),
               caseId: Optional[str] = Query(None, max_length=20), v: Actor = A):
        reg(v)
        from . import reports as RP

        if kind not in RP.KINDS:
            raise ApiError("not_found", "Unknown report.")
        try:
            rep = RP.build(kind, period, caseId)
        except ValueError as exc:
            raise ApiError("validation_failed", str(exc), {"caseId": "Required for a case timeline."})
        stamp = rep["generatedAt"].strftime("%Y%m%d-%H%M")
        name = f"pharmasentinel-demo-{kind}-{period}-{stamp}"
        if format == "csv":
            return Response(RP.as_csv(rep).encode("utf-8"), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        if format == "pdf":
            return Response(RP.as_pdf(rep), media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
        return to_wire({**rep, "rows": rep["rows"][:200], "rowCount": len(rep["rows"])})

    # ------------------------------------------------------------------ assessment jobs (Q)
    @r.get("/assessment-jobs")
    def job_list(state: Optional[str] = Query(None, pattern="^(pending|processing|retry|failed|completed)$"),
                 v: Actor = A):
        reg(v)
        q = db().collection(jobs.COLLECTION)
        if state:
            q = q.where(filter=FieldFilter("state", "==", state))
        rows = [s.to_dict() for s in q.limit(100).stream()]
        rows.sort(key=lambda x: str(x.get("requestedAt")), reverse=True)
        return {"items": to_wire(rows), "counts": jobs.counts(), "workerRunning": jobs.running(),
                "stats": to_wire(jobs.STATS)}

    @r.post("/assessment-jobs/{job_id}/retry")
    def job_retry(job_id: str, v: Actor = A):
        reg(v)
        ref = db().collection(jobs.COLLECTION).document(job_id)
        s = ref.get()
        if not s.exists:
            raise ApiError("not_found", "Job not found.")
        if s.to_dict()["state"] not in ("failed", "retry"):
            raise ApiError("conflict", "Only failed or waiting jobs can be retried.")
        ref.update({"state": "pending", "attempts": 0, "nextAttemptAt": SV.now(), "manualRetryBy": v.uid})
        jobs.wake()
        return {"id": job_id, "state": "pending"}

    return r


# ====================================================================== case detail (Module K)
def _case_detail(db, case_id: str) -> dict:
    s = db.collection("investigation_cases").document(case_id).get()
    if not s.exists:
        raise ApiError("not_found", "Case not found.")
    c = s.to_dict()

    def where(col, field, op, value, limit=200):
        return [x.to_dict() | {"id": (x.to_dict() or {}).get("id") or x.id}
                for x in db.collection(col).where(filter=FieldFilter(field, op, value)).limit(limit).stream()]

    events = sorted(where("investigation_events", "caseId", "==", case_id, 500), key=lambda e: e["at"])
    evidence = []
    for e in sorted(where("investigation_evidence", "caseId", "==", case_id), key=lambda e: e["capturedAt"]):
        col = INV._COLLECTION.get(e["type"])
        cur = db.collection(col).document(e["refId"]).get() if col else None
        cur_doc = cur.to_dict() if cur is not None and cur.exists else None
        status = "unavailable" if cur_doc is None else (
            "current" if INV.fingerprint(cur_doc, e["type"]) == e["sourceFingerprint"] else "superseded")
        newer = None
        if e["type"] == "finding" and cur_doc and cur_doc.get("latestEvidence"):
            newer = (cur_doc.get("latestEvidence") or {}).get("assessmentId")
        assessment = None
        if e["type"] == "finding" and (e["snapshot"].get("kind") == "ml_anomaly"):
            aid = (e["snapshot"].get("evidence") or {}).get("assessmentId")
            a = db.collection("ml_assessments").document(aid).get() if aid else None
            assessment = INV.scrub(a.to_dict()) if a is not None and a.exists else None
        ocr = None
        if e["type"] == "finding" and e["snapshot"].get("kind") == "ocr_registry":
            jid = (e["snapshot"].get("evidence") or {}).get("assessmentId")
            j = db.collection("ocr_assessments").document(jid).get() if jid else None
            if j is not None and j.exists:
                ocr = {k: v for k, v in j.to_dict().items() if k != "textExcerpt"}
        evidence.append({**e, "currentStatus": status, "newerAssessmentId": newer, "assessment": assessment,
                         "ocr": ocr})
    clar = sorted(where("clarification_requests", "caseId", "==", case_id), key=lambda x: x["requestedAt"])
    decs = sorted(where("regulatory_decisions", "caseId", "==", case_id), key=lambda x: x["at"])
    shipments = []
    for sid in c.get("shipmentIds") or []:
        sd = db.collection("shipments").document(sid).get()
        if not sd.exists:
            continue
        x = sd.to_dict()
        j = db.collection("journeys").document(x["journeyId"]).get() if x.get("journeyId") else None
        jd = j.to_dict() if j is not None and j.exists else {}
        dev = db.collection("iot_devices").document(f"DEV-{x['journeyId']}").get() if x.get("journeyId") else None
        summ = None
        if dev is not None and dev.exists and (dev.to_dict() or {}).get("sensorSummary"):
            from ml import sensor_summary as SS

            summ = SS.derived(dev.to_dict()["sensorSummary"])
        received = set(x.get("receivedPackageIds") or [])
        shipments.append({"id": sid, "status": x.get("status"), "leg": x.get("leg"),
                          "manifest": x.get("packageIds") or [], "received": sorted(received),
                          "missing": [p for p in x.get("packageIds") or [] if p not in received],
                          "driverId": x.get("driverId"), "truckId": x.get("truckId"),
                          "supplyAuthorization": x.get("supplyAuthorization"),
                          "journey": {k: jd.get(k) for k in ("id", "status", "completedAt")} |
                          {k: (jd.get("sim") or {}).get(k) for k in ("plannedDistanceKm", "distanceKm", "simElapsedSec",
                                                                     "deviationEpisode")} if jd else None,
                          "sensorSummary": summ})
    holds = []
    for pid in (c.get("packageIds") or [])[:50]:
        p = db.collection("packages").document(pid).get()
        if p.exists:
            pd = p.to_dict()
            holds.append({"packageId": pid, "state": pd.get("state"), "holdKind": pd.get("holdKind"),
                          "holdReason": pd.get("holdReason"), "heldAt": pd.get("heldAt"),
                          "holdHistory": pd.get("holdHistory") or [], "qualityReviewFlag": pd.get("qualityReviewFlag"),
                          "ownerOrgId": pd.get("ownerOrgId"), "custodianId": pd.get("custodianId")})
    ledger, seen = [], set()
    for ref in (c.get("shipmentIds") or []) + (c.get("packageIds") or [])[:20] + [case_id]:
        for le in where("ledger_events", "refs", "array_contains", ref, 20):
            if le["id"] in seen:
                continue
            seen.add(le["id"])
            ledger.append({k: le.get(k) for k in ("id", "eventType", "entityId", "status", "payloadHash",
                                                  "operationTime")} | {"tx": {k: (le.get("tx") or {}).get(k) for k in
                                                                              ("hash", "blockNumber", "confirmedAt")}
                                                                       if le.get("tx") else None})
    integrity = db.collection("analytics_snapshots").document("integrity").get()
    audit = sorted(where("audit_logs", "entityId", "==", case_id, 100), key=lambda a: a["occurredAt"])
    compliance = {}
    for org in c.get("organizationIds") or []:
        rows = where("compliance_assessments", "organizationId", "==", org, 50)
        if rows:
            latest = max(rows, key=lambda x: x["assessedAt"])
            compliance[org] = {k: latest.get(k) for k in ("id", "overallScore", "band", "reliability",
                                                          "evidenceCoverage", "priorityFlags", "assessedAt",
                                                          "policyVersion")}
    obligations = []
    for sh in shipments:
        if sh["missing"] and sh["status"] in ("partially_received", "awaiting_receipt", "in_transit"):
            t = db.collection("trucks").document(sh["truckId"]).get() if sh.get("truckId") else None
            obligations.append({"shipmentId": sh["id"], "missingPackageIds": sh["missing"], "driverId": sh["driverId"],
                                "truckId": sh["truckId"], "truckStillAssigned":
                                    bool(t is not None and t.exists and t.to_dict().get("activeShipmentId") == sh["id"])})
    return {"case": c, "events": events, "evidence": evidence, "clarifications": clar, "decisions": decs,
            "shipments": shipments, "cartons": holds, "ledgerEvents": ledger[:60],
            "integrityVerification": {k: (integrity.to_dict() or {}).get(k) for k in ("status", "checkedAt",
                                                                                      "cartonCount")}
            if integrity.exists else None,
            "compliance": compliance, "audit": audit, "openCargoObligations": obligations,
            "labels": {"policy": INV.CASE_POLICY, "note": "Academic demonstration case – not an official CDSCO "
                                                          "investigation or enforcement action."}}
