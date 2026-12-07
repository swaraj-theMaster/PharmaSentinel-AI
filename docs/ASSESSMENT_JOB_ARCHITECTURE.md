# Assessment job architecture (Stage 10, Module Q)

## 1. The Stage 9 problem

Stage 9 queued ML, graph and compliance work in an in-memory queue (200 entries) **after** the business
transaction had committed. Work could be lost silently in three ways:
* the process stopped between the commit and the queueing (the "crash window");
* the queue was full;
* the worker was not running.

The regulator could re-run assessments by hand, but nothing guaranteed that it happened.

## 2. Design: the job is part of the business transaction

`backend/app/jobs.py`. The business operation writes the job document into `assessment_jobs` **inside its own
Firestore transaction**:

| Business operation (transaction) | Jobs written in the same transaction |
|---|---|
| Purchase request created (`operations.create_purchase_request`) | `order__ORD-07` |
| Warehouse receipt (`operations.confirm_receipt`) | `graph__SHP-07` |
| Delivery receipt (`delivery.confirm_delivery`) | `shipment__SHP-22` (first receipt of a truck shipment only), `graph__SHP-22`, `compliance__ORG-D01@2026-12-01` |
| Dispensing (`dispensing.dispense`) | `pharmacy_week__ORG-P01@2026-12-01` (re-armed by later dispensing that day) |

**Completeness guarantee:** a committed business record always has its job (same commit), and a rolled-back
operation never leaves one. There is no crash window, because nothing has to happen after the commit except an
optional wake-up signal. OCR keeps its own Stage 9 durable workflow (`ocr_assessments` jobs bound to the file
version), which is not duplicated.

## 3. Job document

`id` (deterministic `kind__entity`), `kind`, `entityId`, `trigger`, `state`, `attempts`, `createdAt`,
`requestedAt`, `nextAttemptAt`, `leaseUntil`, `startedAt`, `completedAt`, `lastError`, `result` (assessment ID and
status, graph time, compliance score), `rearmed`, `recoveredFromAbandoned`, `manualRetryBy`.

States:

```text
pending ──claim──► processing ──ok──► completed
   ▲                   │  └──error──► retry ──(due)──► processing … ──after 5 attempts──► failed
   │                   └──lease expired (worker crashed)──► claimed again (recovered)
   └──── manual retry by the regulator (failed / retry → pending)
```

* **Claim:** a Firestore transaction changes `pending` or `retry` (when due) to `processing`, sets a lease of
  120 s and counts the attempt. A `processing` job whose lease has expired is claimed again, which is how
  abandoned jobs are recovered after a crash. Two workers can never run the same job.
* **Retry backoff:** 30 s · 2^(attempt−1), at most 30 minutes; after 5 attempts the job is `failed`, with
  `lastError` visible at `GET /assessment-jobs` (regulator) and in the surveillance centre summary.
* **No duplicates:** job IDs are deterministic, and the results are idempotent (Stage 9 assessment IDs include
  model, explanation version and feature hash; findings have deterministic IDs). Running a job twice creates
  nothing new.
* **Coalescing:** one graph recomputation completes every other waiting graph job ("coalescedInto").
* **Bounded concurrency:** one worker thread processes due jobs one at a time, at most 25 per scan.

## 4. Scheduling without heavy polling

After each commit the API calls `jobs.wake()`, which processes immediately. Otherwise the worker runs one
bounded query every **60 s** (`state in [pending, retry, processing]`, limit 200, filtered in memory). This is one
cheap read per minute when idle, which is compatible with the later Firebase Spark quotas. The worker starts with
the backend (unless `PHARMA_INTEL_AUTOSTART=0`, as in the tests) and stops on shutdown or `/internal/quiesce`.
Waiting jobs simply stay in Firestore and continue after the next start.

## 5. Business operations are never blocked

Jobs never run inside a request. If a model is missing, the job completes with `no_active_model`. If Firestore
or the model store is temporarily unavailable, the job retries with backoff. The order, receipt or dispensing
itself has already succeeded.

## 6. Tests (actually executed, isolated test emulators)

`backend/tests/test_stage10_api.py::test_durable_jobs_survive_the_crash_window_and_recover`:
* a rejected purchase request leaves **no** job; an accepted one has a `pending` job **without any worker
  running** (the crash right after the commit);
* a delivery receipt writes the shipment, graph and compliance jobs;
* a later scan completes all of them. A second scan processes nothing and creates no new assessments, and the
  processing changes **no carton state** (no automatic intervention);
* a job left `processing` with an expired lease is recovered (`recovered` counter + 1);
* a failing job goes to `retry` with a future `nextAttemptAt` and `lastError`, then to `failed` after the maximum
  attempts. It is listed for the regulator and can be retried by hand. Organisations get 403.

Unit test: deterministic job IDs.

## 7. Limitations

* One worker thread inside the backend process. With one regulator on one laptop this is enough; a deployment
  could run a separate worker process against the same collection.
* Jobs of records created **before** Stage 10 are not back-filled. Stage 9 had already assessed them, and the
  regulator can re-assess any record.
