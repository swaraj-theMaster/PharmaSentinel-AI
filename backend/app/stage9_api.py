"""Stage 9 endpoints – intelligent surveillance (tag "R. intelligent surveillance").

Role scope: regulator – everything; manufacturer / warehouse / distributor / pharmacy – their own
organisation's assessments, findings, OCR results and compliance; driver – own OCR results only.
No endpoint trains, uploads or replaces a model (that is a local, documented research command).
Cached results (graph, integrity, compliance) always carry their assessment timestamp.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel, Field

from . import intel
from .auth import active_actor
from .errors import ApiError
from .operations import Actor

REVIEW_STATES = ("open", "acknowledged", "reviewed_no_action", "escalated_for_stage10")


class ReassessRequest(BaseModel):
    kind: str = Field(pattern="^(shipment|order|pharmacy_week)$")
    entityId: str = Field(min_length=3, max_length=60)


class ReviewRequest(BaseModel):
    reviewStatus: str = Field(pattern="^(acknowledged|reviewed_no_action|escalated_for_stage10|open)$")
    note: Optional[str] = Field(default=None, max_length=500)


def _owner(v: Actor) -> str | None:
    return v.driverId if v.role == "driver" else v.organizationId


def build_router() -> APIRouter:
    r = APIRouter(tags=["R. intelligent surveillance"])
    A = Depends(active_actor)

    def db():
        return intel.db()

    def reg_only(v: Actor):
        if not v.is_regulator:
            raise ApiError("forbidden", "Only the regulator can use this view.")

    def visible(v: Actor, x: dict) -> bool:
        return v.is_regulator or (bool(v.organizationId) and v.organizationId in (x.get("organizationIds") or []))

    # ------------------------------------------------------------------ overview + models
    @r.get("/intel/overview")
    def overview(v: Actor = A):
        reg_only(v)
        from ml import config as C
        from ml import registry as R

        def count(col, field=None, value=None):
            q = db().collection(col)
            if field:
                q = q.where(filter=FieldFilter(field, "==", value))
            return int(q.count().get()[0][0].value)

        findings = {k: count("surveillance_findings", "kind", k) for k in
                    ("ml_anomaly", "graph_flow", "ocr_registry", "compliance_warning")}
        integrity = count("alerts", "category", "blockchain_integrity")
        open_f = count("surveillance_findings", "reviewStatus", "open")
        models = {}
        for k in C.KINDS:
            act = (R.registry().get(k) or {}).get("active")
            m = R.meta_of(k, act) if act else None
            models[k] = None if not m else {"version": act, "threshold": m["threshold"], "trainedAt": m["trainedAt"],
                                            "test": m["metrics"]["test"], "label": C.KIND_LABELS[k]}
        g = db().collection("analytics_snapshots").document("graph").get()
        ocr_states = {s: count("ocr_assessments", "state", s) for s in ("waiting", "processing", "completed",
                                                                       "failed", "retry_required")}
        return {"findingsByKind": findings, "blockchainIntegrityAlerts": integrity, "openFindings": open_f,
                "assessments": count("ml_assessments"), "models": models, "ocrStates": ocr_states,
                "graphComputedAt": (g.to_dict() or {}).get("computedAt") if g.exists else None,
                "evidenceCategories": {
                    "ml_anomaly": "Statistical anomaly (Isolation Forest) – prompts human review",
                    "graph_flow": "Deterministic graph rule (NetworkX) – not machine learning",
                    "ocr_registry": "OCR + synthetic academic registry comparison",
                    "compliance_warning": "Academic compliance policy",
                    "blockchain_integrity": "Stage 8 blockchain-backed integrity verification",
                    "rule": "Existing deterministic business rules (Stages 5–8)",
                    "infrastructure": "Infrastructure problems (e.g. blockchain unavailable) – not misconduct"}}

    @r.get("/intel/models")
    def models(v: Actor = A):
        from ml import config as C
        from ml import features as F
        from ml import registry as R

        out = {}
        for k in C.KINDS:
            reg = R.registry().get(k) or {}
            act = reg.get("active")
            m = R.meta_of(k, act) if act else None
            item = {"kind": k, "label": C.KIND_LABELS[k], "active": act, "previous": reg.get("previous"),
                    "features": [{"name": n, "definition": d[0], "unit": d[1], "source": d[2], "missingPolicy": d[3],
                                  "interpretation": d[4]} for n, d in F.DOCS[k].items()]}
            if m:
                item.update({"algorithm": m["algorithm"], "params": m["params"], "threshold": m["threshold"],
                             "thresholdMethod": m["thresholdMethod"], "scoreDefinition": m["scoreDefinition"],
                             "trainedAt": m["trainedAt"], "trainingSeconds": m["trainingSeconds"],
                             "trainingDataset": m["trainingDataset"], "split": m["split"],
                             "splitPositives": m["splitPositives"], "splitMethod": m["splitMethod"],
                             "artifactSha256": m["artifactSha256"], "dependencies": m["dependencies"],
                             "featureVersion": m["featureVersion"]})
                if v.is_regulator:
                    item.update({"metrics": m["metrics"], "perScenario": m.get("perScenario"),
                                 "inference": m.get("inference"), "evaluationRun": m.get("evaluationRun")})
            out[k] = item
        return {"models": out, "note": "Synthetic-data evaluation; it does not establish real-world effectiveness and "
                                       "the models do not detect real pharmaceutical fraud."}

    # ------------------------------------------------------------------ findings
    @r.get("/intel/findings")
    def findings(kind: Optional[str] = Query(None, max_length=30), status: Optional[str] = Query(None, max_length=30),
                 org: Optional[str] = Query(None, max_length=30), limit: int = Query(25, ge=1, le=100),
                 after: Optional[str] = Query(None, max_length=40), v: Actor = A):
        q = db().collection("surveillance_findings")
        if not v.is_regulator:
            if not v.organizationId:
                return {"items": [], "next": None}
            q = q.where(filter=FieldFilter("organizationIds", "array_contains", v.organizationId))
        elif org:
            q = q.where(filter=FieldFilter("organizationIds", "array_contains", org.upper()))
        if kind:
            q = q.where(filter=FieldFilter("kind", "==", kind))
        if status:
            q = q.where(filter=FieldFilter("reviewStatus", "==", status))
        q = q.order_by("assessedAt", direction=firestore.Query.DESCENDING)
        if after:
            cur = db().collection("surveillance_findings").document(after).get()
            if cur.exists:
                q = q.start_after(cur)
        rows = [s.to_dict() for s in q.limit(limit + 1).stream()]
        nxt = rows[limit]["id"] if len(rows) > limit else None
        return {"items": [x for x in rows[:limit] if visible(v, x)], "next": nxt}

    @r.get("/intel/findings/{finding_id}")
    def finding(finding_id: str, v: Actor = A):
        s = db().collection("surveillance_findings").document(finding_id.upper()).get()
        if not s.exists:
            raise ApiError("not_found", "Finding not found.")
        x = s.to_dict()
        if not visible(v, x):
            raise ApiError("forbidden", "This finding belongs to another organisation.")
        if x.get("latestEvidence"):          # a newer assessment of the same entity refreshed this finding
            x["originalExplanation"], x["explanation"] = x["explanation"], x.get("latestExplanation") or x["explanation"]
        aid = (x.get("latestEvidence") or x.get("evidence") or {}).get("assessmentId")
        if aid and x["kind"] == "ml_anomaly":
            a = db().collection("ml_assessments").document(aid).get()
            x["assessment"] = a.to_dict() if a.exists else None
        if aid and x["kind"] == "ocr_registry":
            a = db().collection("ocr_assessments").document(aid).get()
            x["ocr"] = a.to_dict() if a.exists else None
        return x

    @r.patch("/intel/findings/{finding_id}")
    def review(finding_id: str, body: ReviewRequest, v: Actor = A):
        reg_only(v)
        ref = db().collection("surveillance_findings").document(finding_id.upper())

        @firestore.transactional
        def txn(t):
            s = ref.get(transaction=t)
            if not s.exists:
                raise ApiError("not_found", "Finding not found.")
            x = s.to_dict()
            hist = list(x.get("reviewHistory") or []) + [{"status": body.reviewStatus, "note": body.note, "by": v.uid,
                                                          "at": datetime.now(timezone.utc)}]
            t.update(ref, {"reviewStatus": body.reviewStatus, "reviewHistory": hist})
            return {**x, "reviewStatus": body.reviewStatus, "reviewHistory": hist}

        return txn(db().transaction())

    # ------------------------------------------------------------------ assessments
    @r.get("/intel/assessments")
    def assessments(entity: Optional[str] = Query(None, max_length=60), kind: Optional[str] = Query(None, max_length=20),
                    limit: int = Query(25, ge=1, le=100), v: Actor = A):
        q = db().collection("ml_assessments")
        if entity:
            q = q.where(filter=FieldFilter("entityId", "==", entity.upper() if "@" not in entity else entity))
        if kind:
            q = q.where(filter=FieldFilter("kind", "==", kind))
        if not v.is_regulator:
            q = q.where(filter=FieldFilter("organizationIds", "array_contains", v.organizationId or "-"))
        rows = [s.to_dict() for s in q.order_by("assessedAt", direction=firestore.Query.DESCENDING).limit(limit).stream()]
        return {"items": [x for x in rows if visible(v, x)]}

    @r.get("/intel/assessments/{assessment_id}")
    def assessment(assessment_id: str, v: Actor = A):
        s = db().collection("ml_assessments").document(assessment_id).get()
        if not s.exists:
            raise ApiError("not_found", "Assessment not found.")
        x = s.to_dict()
        if not visible(v, x):
            raise ApiError("forbidden", "This assessment belongs to another organisation.")
        return x

    @r.post("/intel/assessments/reassess")
    def reassess(body: ReassessRequest, v: Actor = A):
        reg_only(v)
        try:
            if body.kind == "pharmacy_week":
                return intel.assess("pharmacy_week", body.entityId.upper(), "regulator_reassessment")
            return intel.assess(body.kind, body.entityId.upper(), "regulator_reassessment")
        except LookupError as exc:
            raise ApiError("not_found", str(exc))

    # ------------------------------------------------------------------ graph
    @r.get("/intel/graph")
    def graph(scope: str = Query("operational", pattern="^(operational|research)$"), v: Actor = A):
        reg_only(v)
        if scope == "research":
            from analytics import graph as G

            g, truth = G.research_graph()
            res = G.analyse(g, "research")
            res["groundTruth"] = truth
            res["label"] = "Isolated synthetic research graph – not operational data."
            return res
        s = db().collection("analytics_snapshots").document("graph").get()
        if not s.exists:
            return intel.recompute_graph(force=True)
        return s.to_dict()

    @r.post("/intel/graph/recompute")
    def graph_recompute(v: Actor = A):
        reg_only(v)
        return intel.recompute_graph(force=True)

    # ------------------------------------------------------------------ OCR
    def _ocr_visible(v: Actor, x: dict) -> bool:
        return v.is_regulator or x.get("ownerId") in (v.organizationId, v.driverId)

    @r.get("/intel/ocr")
    def ocr_list(documentId: Optional[str] = Query(None, max_length=30), state: Optional[str] = Query(None, max_length=20),
                 limit: int = Query(25, ge=1, le=100), v: Actor = A):
        q = db().collection("ocr_assessments")
        if documentId:
            q = q.where(filter=FieldFilter("documentId", "==", documentId.upper()))
        if state:
            q = q.where(filter=FieldFilter("state", "==", state))
        if not v.is_regulator:
            q = q.where(filter=FieldFilter("ownerId", "==", _owner(v) or "-"))
        rows = [s.to_dict() for s in q.order_by("createdAt", direction=firestore.Query.DESCENDING).limit(limit).stream()]
        return {"items": [x for x in rows if _ocr_visible(v, x)]}

    @r.get("/intel/ocr/{job_id}")
    def ocr_detail(job_id: str, v: Actor = A):
        s = db().collection("ocr_assessments").document(job_id).get()
        if not s.exists:
            raise ApiError("not_found", "OCR assessment not found.")
        x = s.to_dict()
        if not _ocr_visible(v, x):
            raise ApiError("forbidden", "This document belongs to another account.")
        return x

    @r.post("/intel/ocr/{document_id}/retry")
    def ocr_retry(document_id: str, v: Actor = A):
        did = document_id.upper()
        d = db().collection("documents").document(did).get()
        if not d.exists:
            raise ApiError("not_found", "Document not found.")
        owner = d.to_dict().get("ownerId")
        if not (v.is_regulator or owner in (v.organizationId, v.driverId)):
            raise ApiError("forbidden", "Only the owner or the regulator can retry OCR.")
        jid = intel.queue_ocr(did)
        ref = db().collection("ocr_assessments").document(jid)
        x = ref.get().to_dict()
        if x["state"] in ("failed", "retry_required", "completed"):
            ref.update({"state": "retry_required", "attempts": 0})   # an authorised retry of the SAME file version
            intel.enqueue("ocr", jid)
        return {"jobId": jid, "state": "queued"}

    # ------------------------------------------------------------------ compliance
    def _org_scope(v: Actor, org_id: str):
        if not (v.is_regulator or v.organizationId == org_id):
            raise ApiError("forbidden", "Compliance assessments are visible to the organisation and the regulator.")

    @r.get("/intel/compliance")
    def compliance_list(v: Actor = A):
        reg_only(v)
        latest: dict = {}
        for s in db().collection("compliance_assessments").order_by("assessedAt", direction=firestore.Query.DESCENDING) \
                .limit(300).stream():
            x = s.to_dict()
            latest.setdefault(x["organizationId"], {k: x.get(k) for k in (
                "id", "organizationId", "role", "assessedAt", "overallScore", "band", "reliability",
                "evidenceCoverage", "priorityReview", "priorityFlags", "policyVersion")})
        return {"items": sorted(latest.values(), key=lambda x: x["organizationId"])}

    @r.get("/intel/compliance/{org_id}")
    def compliance_latest(org_id: str, v: Actor = A):
        org_id = org_id.upper()
        _org_scope(v, org_id)
        rows = [s.to_dict() for s in db().collection("compliance_assessments")
                .where(filter=FieldFilter("organizationId", "==", org_id))
                .order_by("assessedAt", direction=firestore.Query.DESCENDING).limit(1).stream()]
        if not rows:
            return intel.compliance(org_id)
        return rows[0]

    @r.post("/intel/compliance/{org_id}/assess")
    def compliance_assess(org_id: str, policy: Optional[str] = Query(None, pattern=r"^1\.[01]$"), v: Actor = A):
        """Stage 11: policy 1.1 by default; the regulator may also run 1.0 for comparison (a new document –
        historical assessments are never changed)."""
        org_id = org_id.upper()
        _org_scope(v, org_id)
        if not db().collection("organizations").document(org_id).get().exists:
            raise ApiError("not_found", "Organisation not found.")
        if policy == "1.0" and not v.is_regulator:
            raise ApiError("forbidden", "Only the regulator can run the earlier policy 1.0 for comparison.")
        return intel.compliance(org_id, f"demo-compliance-{policy}" if policy else None, trigger="manual")

    @r.get("/intel/compliance/{org_id}/history")
    def compliance_history(org_id: str, limit: int = Query(10, ge=1, le=50), v: Actor = A):
        org_id = org_id.upper()
        _org_scope(v, org_id)
        rows = [s.to_dict() for s in db().collection("compliance_assessments")
                .where(filter=FieldFilter("organizationId", "==", org_id))
                .order_by("assessedAt", direction=firestore.Query.DESCENDING).limit(limit).stream()]
        return {"items": [{k: x.get(k) for k in ("id", "assessedAt", "overallScore", "band", "reliability",
                                                 "evidenceCoverage", "priorityReview", "policyVersion")} for x in rows]}

    return r
