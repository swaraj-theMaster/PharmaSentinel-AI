"""Stage 9 intelligent surveillance service: ML assessments, OCR jobs, graph + compliance snapshots, findings.

Work runs in ONE bounded background thread (queue of at most 200 jobs) AFTER the business transaction
committed – never inside a request transaction and never on simulation ticks. Every stored result has a
deterministic ID, so repeating the same work creates nothing new:

* ml_assessments/{kind}__{entity}__{model}__{featureHash}
* ocr_assessments/{documentId}__v{version}__{sha12}__{config}
* surveillance_findings/{sha of the dedupe key}  (+ one deduplicated alert in the existing alert collection)
* analytics_snapshots/graph | integrity , compliance_assessments/{org}__{timestamp}
Evidence categories stay distinct: ml_anomaly (statistical), graph_flow (rule on the graph), ocr_registry
(synthetic registry), compliance_warning (policy) and – read from Stage 8 – blockchain_integrity.
"""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import threading
import time
from datetime import date, datetime, timedelta, timezone

from google.api_core import exceptions as gexc
from google.cloud.firestore_v1.base_query import FieldFilter

log = logging.getLogger("pharmasentinel.intel")

OCR_STALE_S = 300
_q: queue.Queue = queue.Queue(maxsize=200)
_pending: set[tuple] = set()
_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_last_graph = [0.0]


def db():
    from .firebase import db as _db

    return _db()


def now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _clean(v):
    """Firestore-safe copy (NaN → None)."""
    if isinstance(v, float) and v != v:
        return None
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        # Firestore forbids arrays directly inside arrays: wrap inner lists
        return [{"values": _clean(x)} if isinstance(x, (list, tuple)) else _clean(x) for x in v]
    return v


# ============================================================================ background queue
def enqueue(job: str, *args) -> bool:
    key = (job, *args)
    with _lock:
        if key in _pending:
            return False
        try:
            _q.put_nowait(key)
        except queue.Full:
            log.warning("intel queue full – %s dropped (can be re-run by the regulator)", job)
            return False
        _pending.add(key)
    return True


def running() -> bool:
    return bool(_thread and _thread.is_alive())


def trigger(job: str, *args) -> None:
    """Post-commit hook: queue work only when the worker runs; never raises into the business request."""
    try:
        if running():
            enqueue(job, *args)
    except Exception:  # noqa: BLE001
        pass


def _run() -> None:
    from .quota import set_thread_priority

    set_thread_priority("background", "intel")   # Stage 13: OCR / assessments are deferrable
    while not _stop.is_set():
        try:
            key = _q.get(timeout=1.0)
        except queue.Empty:
            continue
        try:
            JOBS[key[0]](*key[1:])
        except Exception as exc:  # noqa: BLE001 – a failing job must never stop the worker
            log.warning("intel job %s failed: %s", key[0], type(exc).__name__)
        finally:
            with _lock:
                _pending.discard(key)


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_run, name="pharmasentinel-intel", daemon=True)
    _thread.start()
    try:
        recover_ocr_jobs()
    except Exception as exc:  # noqa: BLE001
        log.warning("OCR recovery failed: %s", exc)


def stop() -> None:
    _stop.set()


def drain(timeout: float = 120) -> None:
    """Tests / demos: wait until the queue is empty."""
    t = time.time() + timeout
    while time.time() < t:
        with _lock:
            if not _pending:
                return
        time.sleep(0.2)


# ============================================================================ findings (deduplicated)
SEVERITY_RATIONALE = {
    "ml_anomaly": "Statistical outlier compared with the training data – a prompt for human review, not evidence.",
    "graph_flow": "Deterministic graph rule on recorded transfers (authorised links / role pairs / cycles).",
    "ocr_registry": "OCR of the uploaded file disagrees with the synthetic academic registry or the upload details.",
    "compliance_warning": "Academic compliance policy: priority-review band or a separate priority flag.",
}
ALERT_CATEGORY = {"ml_anomaly": "ml_anomaly", "graph_flow": "graph_flow", "ocr_registry": "ocr_registry",
                  "compliance_warning": "compliance_warning"}


def record_finding(kind: str, dedupe_key: str, *, title: str, explanation: str, org_ids: list[str],
                   entity_type: str, entity_id: str, refs: list[str], version: str, severity: str,
                   evidence: dict) -> str | None:
    fid = "FND-" + hashlib.sha256(dedupe_key.encode()).hexdigest()[:16].upper()
    doc = {"id": fid, "kind": kind, "dedupeKey": dedupe_key, "title": title, "explanation": explanation,
           "organizationIds": sorted(set(o for o in org_ids if o)), "entityType": entity_type, "entityId": entity_id,
           "refs": sorted(set(r for r in refs if r))[:40], "version": version, "severity": severity,
           "severityRationale": SEVERITY_RATIONALE[kind], "reviewStatus": "open", "reviewHistory": [],
           "assessedAt": now(), "evidence": _clean(evidence), "automaticAction": "none (human review only)"}
    ref = db().collection("surveillance_findings").document(fid)
    try:
        ref.create(doc)
    except gexc.AlreadyExists:
        # Same finding already recorded – no duplicate. If a NEWER assessment of the same entity produced it
        # (e.g. a corrected explanation version), the finding points to it; review state and history are kept.
        cur = ref.get().to_dict() or {}
        new_id = (evidence or {}).get("assessmentId")
        if new_id and new_id not in ((cur.get("evidence") or {}).get("assessmentId"),
                                     (cur.get("latestEvidence") or {}).get("assessmentId")):
            ref.update({"latestEvidence": _clean(evidence), "latestExplanation": explanation, "updatedAt": now()})
        return None
    from .clock import SystemClock
    from .documents import raise_alert
    from .operations import Ctx
    from .store import run_transaction

    def op(data):
        ctx = Ctx(data, SystemClock())
        aid = raise_alert(ctx, dedupe_key=f"intel:{dedupe_key}", title=title, description=explanation[:900],
                          severity=severity, entity_type=entity_type, entity_id=entity_id, org_ids=org_ids,
                          driver_ids=[], state_code="NA", category=ALERT_CATEGORY[kind],
                          extra={"findingId": fid, "evidenceType": kind, "aiGenerated": kind == "ml_anomaly"})
        if aid:
            ctx.notify_regulators(f"New surveillance finding ({kind.replace('_', ' ')}): {title}",
                                  "/regulator/anomalies")
        return aid

    try:
        aid = run_transaction(db(), op)
        if aid:
            db().collection("surveillance_findings").document(fid).update({"alertId": aid})
    except Exception as exc:  # noqa: BLE001
        log.warning("alert for finding %s failed: %s", fid, type(exc).__name__)
    return fid


# ============================================================================ ML assessments
def assess(kind: str, entity_id: str, trigger: str = "operation", at: datetime | None = None) -> dict:
    from ml import inference
    from ml import operational as OP

    builder = OP.BUILDERS[kind]
    inputs, ctx = builder(db(), entity_id, at) if kind == "pharmacy_week" else builder(db(), entity_id)
    res = inference.assess(kind, inputs)
    fhash = _hash(res["features"])[:12]
    from ml import config as MC

    aid = (f"{kind}__{ctx['entityId']}__{res.get('modelVersion') or 'none'}__{MC.EXPLANATION_VERSION}__{fhash}"
           .replace("/", "_"))
    ref = db().collection("ml_assessments").document(aid)
    snap = ref.get()
    if snap.exists:
        return {**snap.to_dict(), "replayed": True}
    doc = _clean({**res, "id": aid, "entityType": ctx["entityType"], "entityId": ctx["entityId"],
                  "organizationIds": ctx["organizationIds"], "driverIds": ctx["driverIds"], "refs": ctx["refs"],
                  "notes": ctx["notes"], "trigger": trigger, "evidenceCategory": "statistical_anomaly"})
    try:
        ref.create(doc)
    except gexc.AlreadyExists:
        return {**ref.get().to_dict(), "replayed": True}
    if res["status"] == "assessed" and res["decision"] == "review_recommended":
        top = " ".join(res["reasons"][:3]) or "Several features together are unusual."
        record_finding("ml_anomaly", f"ml:{kind}:{ctx['entityId']}:{res['modelVersion']}",
                       title=f"Statistical anomaly – {kind.replace('_', ' ')} {ctx['entityId']}",
                       explanation=(f"Isolation Forest score {res['score']} ≥ threshold {res['threshold']} "
                                    f"(model {res['modelVersion']}). {top} A statistical anomaly is a reason for "
                                    "human review, not proof of misconduct."),
                       org_ids=ctx["organizationIds"], entity_type=ctx["entityType"], entity_id=ctx["entityId"],
                       refs=ctx["refs"], version=res["modelVersion"], severity="medium",
                       evidence={"assessmentId": aid, "score": res["score"], "threshold": res["threshold"],
                                 "reasons": res["reasons"], "ruleFlags": res["ruleFlags"],
                                 "evidenceCoverage": res["evidenceCoverage"]})
    return doc


def assess_pharmacy(org_id: str) -> dict:
    return assess("pharmacy_week", org_id, "dispensing")


# ============================================================================ graph snapshot
def recompute_graph(force: bool = False) -> dict:
    from analytics import graph as G

    if not force and time.time() - _last_graph[0] < 30:
        snap = db().collection("analytics_snapshots").document("graph").get()
        if snap.exists:
            return snap.to_dict()
    orgs, links, transfers = G.operational_inputs(db())
    res = G.analyse(G.build(orgs, links, transfers), "operational")
    res["computedAt"] = now()
    db().collection("analytics_snapshots").document("graph").set(_clean(res))
    _last_graph[0] = time.time()
    for f in res["findings"]:
        record_finding("graph_flow", f"graph:{f['key']}:{','.join(f['refs'])}",
                       title=f"Graph finding – {f['kind'].replace('_', ' ')} ({' → '.join(f['nodes'])})",
                       explanation=f"{f['text']} Rule: {f['rule']}.", org_ids=f["nodes"], entity_type="organization",
                       entity_id=f["nodes"][0], refs=f["refs"], version=res["ruleVersion"],
                       severity=f["severity"], evidence={k: f[k] for k in ("nodes", "edges", "refs", "units", "rule")})
    return res


# ============================================================================ OCR jobs
def ocr_job_id(doc: dict, cfg: str) -> str:
    return f"{doc['id']}__v{int(doc.get('version') or 1)}__{(doc.get('sha256') or 'nofile')[:12]}__{cfg}"


def queue_ocr(document_id: str) -> str | None:
    from ocr import engine as E

    snap = db().collection("documents").document(document_id).get()
    if not snap.exists:
        return None
    d = snap.to_dict() | {"id": document_id}
    if not d.get("storagePath"):
        return None
    jid = ocr_job_id(d, E.CONFIG_VERSION)
    try:
        db().collection("ocr_assessments").document(jid).create({
            "id": jid, "documentId": document_id, "documentVersion": int(d.get("version") or 1),
            "fileSha256": d.get("sha256"), "ownerId": d.get("ownerId"), "typeCode": d.get("typeCode"),
            "configVersion": E.CONFIG_VERSION, "state": "waiting", "attempts": 0, "createdAt": now(),
            "startedAt": None, "completedAt": None})
    except gexc.AlreadyExists:
        pass                                          # same file + version + config: never processed twice
    trigger("ocr", jid)
    return jid


def _registry_lookup():
    from ocr.fields import normalize_reference

    regs = {}
    for s in db().collection("reference_registry").limit(1000).stream():
        r = s.to_dict()
        n = normalize_reference(r.get("referenceNumber"))
        if n:
            regs[n] = {k: r.get(k) for k in ("id", "referenceNumber", "holderName", "typeCode", "issuedAt", "expiresAt",
                                            "registryStatus")}            # never groundTruth / expectedOutcome
    return regs.get


def run_ocr(job_id: str) -> dict:
    from google.cloud import firestore

    from ocr import assess as OA
    from ocr import engine as E
    from ocr import fields as FD

    from .firebase import settings
    from .storage import get_storage_client

    ref = db().collection("ocr_assessments").document(job_id)

    @firestore.transactional
    def claim(t):
        s = ref.get(transaction=t)
        if not s.exists:
            return None
        x = s.to_dict()
        stale = x.get("state") == "processing" and x.get("startedAt") and \
            (now() - x["startedAt"]).total_seconds() > OCR_STALE_S
        if x.get("state") not in ("waiting", "retry_required") and not stale:
            return None
        t.update(ref, {"state": "processing", "startedAt": now(), "attempts": int(x.get("attempts") or 0) + 1})
        return x

    job = claim(db().transaction())
    if job is None:
        return (ref.get().to_dict() or {})
    doc_snap = db().collection("documents").document(job["documentId"]).get()
    d = doc_snap.to_dict() or {}
    if int(d.get("version") or 1) != job["documentVersion"] or d.get("sha256") != job["fileSha256"]:
        ref.update({"state": "failed", "error": "document_changed", "completedAt": now(),
                    "message": "The document record no longer matches this file version – result not applied."})
        return ref.get().to_dict()
    t0 = time.perf_counter()
    try:
        s = settings()
        data = get_storage_client(s).download(d["storagePath"])
        if data is None:
            raise E.OcrError("file_missing", "The stored file is missing.")
        import hashlib as _h

        if _h.sha256(data).hexdigest() != job["fileSha256"]:
            raise E.OcrError("checksum_mismatch", "The stored file does not match its recorded SHA-256 checksum.")
        o = E.run(data)
        f = FD.extract(o)
        a = OA.assess(f, o, {"number": d.get("number"), "expiresAt": d.get("expiresAt"), "typeCode": d.get("typeCode")},
                      _registry_lookup(), date.today())
        result = {"state": "completed", "completedAt": now(), "engine": E.engine_version(),
                  "preprocessingProfile": o["preprocessing"], "steps": ["; ".join(p) for p in o["steps"]],
                  "quality": o["quality"],
                  "meanConfidence": o["meanConfidence"], "pages": o["pages"], "seconds": round(time.perf_counter() - t0, 2),
                  "textExcerpt": o["text"][:3000], "fields": f, "assessment": a, "error": None}
    except E.OcrError as exc:
        transient = exc.code in ("ocr_timeout", "ocr_engine_missing")
        result = {"state": "retry_required" if transient else "failed", "completedAt": now(), "error": exc.code,
                  "message": str(exc), "assessment": OA._result("processing_failed", [str(exc)], [], None)}
    except Exception as exc:  # noqa: BLE001
        result = {"state": "retry_required", "completedAt": now(), "error": type(exc).__name__,
                  "message": "Unexpected processing error – retry later.",
                  "assessment": OA._result("processing_failed", [type(exc).__name__], [], None)}
    ref.update(_clean(result))
    a = result.get("assessment") or {}
    if a.get("outcome") in ("registry_mismatch", "unknown_reference"):
        record_finding("ocr_registry", f"ocr:{job_id}", title=f"OCR registry mismatch – {job['documentId']}",
                       explanation=f"{a['label']} " + " ".join(a.get("reasons", [])) + " " + a["disclaimer"],
                       org_ids=[job.get("ownerId")], entity_type="document", entity_id=job["documentId"],
                       refs=[job["documentId"]], version=a["ruleVersion"], severity="medium",
                       evidence={"assessmentId": job_id, "outcome": a["outcome"], "comparisons": a["comparisons"]})
    return ref.get().to_dict()


def recover_ocr_jobs() -> int:
    """After a restart: waiting / retry-required / stale processing jobs are queued again (bounded)."""
    n = 0
    for st in ("waiting", "retry_required", "processing"):
        for s in db().collection("ocr_assessments").where(filter=FieldFilter("state", "==", st)).limit(50).stream():
            x = s.to_dict()
            if st == "processing" and x.get("startedAt") and (now() - x["startedAt"]).total_seconds() < OCR_STALE_S:
                continue
            if st == "retry_required" and int(x.get("attempts") or 0) >= 3:
                continue
            enqueue("ocr", s.id)
            n += 1
    return n


# ============================================================================ compliance
def compliance(org_id: str, policy: str | None = None, trigger: str | None = None) -> dict:
    """Stage 11: policy demo-compliance-1.1 by default (durable jobs + "assess now"); 1.0 can still be run for
    comparison. Historical assessments are never changed – each run is a new document."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    from analytics import compliance as CP

    policy = policy or CP.POLICY_11
    res = CP.score_policy(CP.collect_facts(db(), org_id), policy)
    suffix = "" if policy == CP.POLICY else "__p11"
    aid = f"{org_id}__{res['assessedAt'].strftime('%Y%m%d%H%M%S')}{suffix}"
    prev = [s.to_dict() for s in db().collection("compliance_assessments")
            .where(filter=FieldFilter("organizationId", "==", org_id)).limit(300).stream()]
    prev = sorted([x for x in prev if x.get("policyVersion") == policy and x.get("assessedAt")],
                  key=lambda x: x["assessedAt"])
    res["previousAssessmentId"] = prev[-1]["id"] if prev else None
    res["differencesFromPrevious"] = CP.compare(prev[-1] if prev else None, res)
    res["trigger"] = trigger
    col = db().collection("compliance_assessments")
    base_id, n = aid, 1
    while col.document(aid).get().exists:          # Stage 11: never overwrite an assessment of the same second
        n += 1
        aid = f"{base_id}-{n}"
    doc = _clean({**res, "id": aid})
    col.document(aid).set(doc)
    if res["priorityReview"]:
        key = f"compliance:{org_id}:{res['policyVersion']}:{res['band']}:" + ",".join(f["flag"] for f in
                                                                                       res["priorityFlags"])
        record_finding("compliance_warning", key, title=f"Compliance priority review – {org_id}",
                       explanation=("Overall " + (f"{res['overallScore']} ({res['band']})" if res["overallScore"] is not None
                                                  else "not scored") + ". " +
                                    " ".join(f["text"] for f in res["priorityFlags"]) + " " + res["disclaimer"]),
                       org_ids=[org_id], entity_type="organization", entity_id=org_id,
                       refs=[r for f in res["priorityFlags"] for r in f["refs"]], version=res["policyVersion"],
                       severity="high" if res["priorityFlags"] else "medium",
                       evidence={"assessmentId": aid, "overallScore": res["overallScore"],
                                 "flags": res["priorityFlags"]})
    return doc


def save_integrity_snapshot(report: dict) -> None:
    db().collection("analytics_snapshots").document("integrity").set(_clean({
        "status": report["status"], "cartonCount": report["cartonCount"], "eventCount": report["eventCount"],
        "counts": report.get("counts"), "checkedAt": now(), "durationMs": report.get("durationMs")}))


JOBS = {"assess": assess, "assess_pharmacy": assess_pharmacy, "ocr": run_ocr, "graph": recompute_graph}
