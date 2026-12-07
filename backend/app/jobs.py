"""Durable, recoverable assessment jobs (Stage 10, Module Q). docs/ASSESSMENT_JOB_ARCHITECTURE.md.

Stage 9 queued ML / graph work in memory AFTER the commit, so a crash between the commit and the queueing, a full
queue or a stopped worker could lose work silently. Now:

* the job document is written INSIDE the business transaction (``add_in_txn``) – a committed purchase request,
  delivery receipt or dispensing ALWAYS has its job; a failed transaction leaves none;
* job IDs are deterministic (``order__ORD-07``, ``shipment__SHP-22``, ``pharmacy_week__ORG-P01@2026-12-01``,
  ``graph__SHP-22``, ``compliance__ORG-D01@2026-12-01``), so retries never create duplicates; the results
  themselves stay idempotent (Stage 9 IDs), so re-running a job never duplicates an assessment or finding;
* states: pending → processing → completed | retry → … → failed (after ``MAX_ATTEMPTS``); ``processing`` has a
  lease – a job abandoned by a crash is claimed again after ``LEASE_S``;
* ONE worker thread (bounded concurrency 1) claims a job in a Firestore transaction, so two workers can never
  run the same job; failures back off exponentially (30 s · 2^n, ≤ 30 min) and stay visible (``lastError``);
* no busy polling: after each commit the API wakes the worker; otherwise it scans every ``SCAN_S`` seconds with
  ONE bounded query (``state in [pending, retry, processing]``, limit 25);
* graph jobs are coalesced (one recomputation completes every waiting graph job); OCR keeps its own durable
  Stage 9 workflow (``ocr_assessments``) and is not duplicated here.
Business operations never wait for these jobs and never fail because analytics are unavailable.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

log = logging.getLogger("pharmasentinel.jobs")

COLLECTION = "assessment_jobs"
KINDS = ("order", "shipment", "pharmacy_week", "graph", "compliance")
REARM = {"pharmacy_week"}        # same-day dispensing re-arms the day's job (compliance: once per org per day)
MAX_ATTEMPTS = 5
LEASE_S = 120
SCAN_S = 300
BATCH = 25

_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None
STATS = {"processed": 0, "failed": 0, "retried": 0, "recovered": 0, "lastScanAt": None}


def now() -> datetime:
    return datetime.now(timezone.utc)


def db():
    from .firebase import db as _db

    return _db()


def job_id(kind: str, entity: str) -> str:
    return f"{kind}__{entity}".replace("/", "_")


def add_in_txn(ctx, kind: str, entity: str, trigger: str, *, ref: str | None = None) -> str:
    """Creates (or re-arms) the job inside the CALLER's business transaction."""
    if kind not in KINDS or not entity:
        raise ValueError(f"bad job {kind}/{entity}")
    jid = job_id(kind, entity)
    cur = ctx.data.get(COLLECTION, jid)
    t = ctx.now()
    if cur is None:
        ctx.data.put(COLLECTION, jid, {"id": jid, "kind": kind, "entityId": entity, "trigger": trigger,
                                       "ref": ref or entity, "state": "pending", "attempts": 0, "createdAt": t,
                                       "requestedAt": t, "nextAttemptAt": t, "leaseUntil": None,
                                       "completedAt": None, "lastError": None, "result": None, "rearmed": 0})
    elif kind in REARM and cur.get("state") in ("completed", "failed"):
        ctx.data.put(COLLECTION, jid, {**cur, "state": "pending", "attempts": 0, "requestedAt": t, "nextAttemptAt": t,
                                       "lastError": None, "rearmed": int(cur.get("rearmed") or 0) + 1,
                                       "trigger": trigger})
    return jid


def wake() -> None:
    """Post-commit hint: process now instead of at the next scan (never raises)."""
    _wake.set()


# ------------------------------------------------------------------ processing
def _run_job(job: dict) -> dict:
    from . import intel

    kind, ent = job["kind"], job["entityId"]
    if kind in ("order", "shipment"):
        r = intel.assess(kind, ent, f"job:{job.get('trigger')}")
        return {"assessmentId": r.get("id"), "status": r.get("status"), "decision": r.get("decision")}
    if kind == "pharmacy_week":
        org, _, day = ent.partition("@")
        at = None
        if day and day != now().date().isoformat():
            at = datetime.fromisoformat(day).replace(tzinfo=timezone.utc) + timedelta(days=1) - timedelta(seconds=1)
        r = intel.assess("pharmacy_week", org, f"job:{job.get('trigger')}", at=at)
        return {"assessmentId": r.get("id"), "status": r.get("status"), "decision": r.get("decision")}
    if kind == "graph":
        g = intel.recompute_graph(force=True)
        return {"computedAt": str(g.get("computedAt")), "findings": len(g.get("findings") or [])}
    if kind == "compliance":
        org = ent.partition("@")[0]
        c = intel.compliance(org, trigger="job")    # Stage 11: policy demo-compliance-1.1
        return {"assessmentId": c.get("id"), "overallScore": c.get("overallScore")}
    raise ValueError(f"unknown job kind {kind}")


def claim(jid: str) -> dict | None:
    """pending / retry (due) or an expired processing lease → processing, in a transaction."""
    from google.cloud import firestore

    ref = db().collection(COLLECTION).document(jid)

    @firestore.transactional
    def txn(t):
        s = ref.get(transaction=t)
        if not s.exists:
            return None
        x = s.to_dict()
        n = now()
        due = x["state"] in ("pending", "retry") and (x.get("nextAttemptAt") or n) <= n
        abandoned = x["state"] == "processing" and x.get("leaseUntil") and x["leaseUntil"] < n
        if not (due or abandoned):
            return None
        upd = {"state": "processing", "attempts": int(x.get("attempts") or 0) + 1, "startedAt": n,
               "leaseUntil": n + timedelta(seconds=LEASE_S), **({"recoveredFromAbandoned": True} if abandoned else {})}
        t.update(ref, upd)
        return {**x, **upd, "abandoned": bool(abandoned)}

    return txn(db().transaction())


def process(jid: str) -> dict | None:
    job = claim(jid)
    if job is None:
        return None
    ref = db().collection(COLLECTION).document(jid)
    if job.get("abandoned"):
        STATS["recovered"] += 1
    try:
        result = _run_job(job)
        upd = {"state": "completed", "completedAt": now(), "leaseUntil": None, "result": result, "lastError": None}
        STATS["processed"] += 1
        if job["kind"] == "graph":          # coalesce: one recomputation answers every waiting graph job
            _coalesce_graph(jid, result)
    except Exception as exc:  # noqa: BLE001 – failures are recorded, never raised into the worker
        n = int(job.get("attempts") or 1)
        failed = n >= MAX_ATTEMPTS
        upd = {"state": "failed" if failed else "retry", "leaseUntil": None,
               "lastError": f"{type(exc).__name__}: {str(exc)[:200]}",
               "nextAttemptAt": now() + timedelta(seconds=min(1800, 30 * 2 ** (n - 1)))}
        STATS["failed" if failed else "retried"] += 1
        log.warning("assessment job %s attempt %s failed: %s", jid, n, type(exc).__name__)
    ref.update(upd)
    return {**job, **upd}


def _coalesce_graph(done_id: str, result: dict) -> None:
    from google.cloud.firestore_v1.base_query import FieldFilter

    for s in db().collection(COLLECTION).where(filter=FieldFilter("kind", "==", "graph")) \
            .where(filter=FieldFilter("state", "in", ["pending", "retry"])).limit(50).stream():
        if s.id != done_id:
            s.reference.update({"state": "completed", "completedAt": now(), "result": {**result, "coalescedInto":
                                                                                         done_id}})


def due_ids(limit: int = BATCH) -> list[str]:
    from google.cloud.firestore_v1.base_query import FieldFilter

    n = now()
    out = []
    for s in db().collection(COLLECTION).where(filter=FieldFilter("state", "in", ["pending", "retry", "processing"])) \
            .limit(200).stream():
        x = s.to_dict()
        if x["state"] == "processing":
            if x.get("leaseUntil") and x["leaseUntil"] < n:
                out.append(s.id)
        elif (x.get("nextAttemptAt") or n) <= n:
            out.append(s.id)
    out.sort(key=lambda i: (not i.startswith(("order__", "shipment__", "pharmacy_week__")), i))
    return out[:limit]


def process_due(limit: int = BATCH) -> int:
    """One scan: process every due job (sequentially = bounded concurrency 1). Returns the number processed."""
    STATS["lastScanAt"] = now()
    done = 0
    for jid in due_ids(limit):
        if _stop.is_set():
            break
        if process(jid) is not None:
            done += 1
    return done


def _loop() -> None:
    from .quota import quota, set_thread_priority

    set_thread_priority("background", "jobs")   # Stage 13: first to be deferred under quota pressure

    while not _stop.is_set():
        deferred = quota.should_defer_nonessential()
        if not deferred:
            try:
                while process_due() and not _stop.is_set():
                    if quota.should_defer_nonessential():
                        deferred = True
                        break
            except Exception as exc:  # noqa: BLE001 – e.g. emulator restarting: try again at the next scan
                log.warning("assessment job scan failed: %s", type(exc).__name__)
        _wake.wait(SCAN_S * 4 if deferred else SCAN_S)
        _wake.clear()


def running() -> bool:
    return bool(_thread and _thread.is_alive())


def start() -> None:
    global _thread
    if running():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="pharmasentinel-jobs", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    _wake.set()


def counts() -> dict:
    from google.cloud.firestore_v1.base_query import FieldFilter

    out = {}
    for st in ("pending", "processing", "retry", "failed", "completed"):
        q = db().collection(COLLECTION).where(filter=FieldFilter("state", "==", st))
        try:
            out[st] = int(q.count().get()[0][0].value)
        except Exception:  # noqa: BLE001 – older SDK: bounded fallback
            out[st] = sum(1 for _ in q.limit(1000).stream())
    return out
