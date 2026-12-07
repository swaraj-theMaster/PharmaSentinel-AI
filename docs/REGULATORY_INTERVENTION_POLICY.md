# Regulatory intervention policy (Stage 10) – `demo-intervention-1.0`

Simulated decisions an authorised demo regulator can record inside an investigation case. These are **not**
official regulatory actions, and a release is **not** a medical judgement that a medicine is safe.

## 1. Rules for every decision

* Only the regulator role can record decisions, and only in an active case.
* Each decision needs an explicit choice, a **reason** of at least 10 characters (the evidence considered), the
  **confirmation box**, and a `clientRequestId`. A repeated request returns the same decision.
* Server-side validation re-checks every carton's current state inside the transaction.
* One Firestore transaction writes the decision (`regulatory_decisions/RDC-0001`), the stock changes, the audit
  event, the notifications, the case timeline entry and, where supported, the blockchain outbox event.
* **Nothing is automatic.** No model score, OCR mismatch, graph finding, compliance score or missed review target
  ever triggers a hold, release, suspension or write-off. Tests check that assessments never change cartons.

## 2. Decisions

| Decision | Effect | Re-used operation | Blockchain |
|---|---|---|---|
| No further action | recorded only | – | – (database + audit) |
| Request correction | the organisation is notified with the message | notifications | – |
| Flag cartons for demo quality review | `qualityReviewFlag` on the cartons; **stock eligibility unchanged** | – | – |
| Apply an authorised demo quality hold | each carton → `held` (`holdKind = regulatory_review`, `holdCaseId`, reason). Only `available` cartons in a facility, and only cartons that belong to the case (linked carton, carton of a linked shipment or batch) | the Stage 7 hold state used by inventory, FEFO and dispensing | **QUALITY_HOLD_CREATED** (type 10) with entity `CASE`, carton IDs, case and decision IDs only |
| Retain an existing hold | hold history entry | Stage 7 `apply_hold_decision` (keep_hold) | **QUALITY_HOLD_DECISION** (type 11) |
| Release held cartons after documented review | carton → available (or expired if past expiry) | Stage 7 `apply_hold_decision` (release) | **QUALITY_HOLD_DECISION** (type 11) |
| Record an unresolved discrepancy | recorded only: custody stays with the driver, the truck stays assigned, nothing written off | – | – |
| Escalate for further manual review | recorded only | – | – |

Held cartons **stay counted in inventory**. They are excluded from FEFO reservation (`exclusion_for` → "held")
and therefore from orders, and from dispensing. The Stage 7 hold-decision page and case decisions use the
**same** function (`delivery.apply_hold_decision`), so there is one hold system, not two.

## 3. Blockchain use

* The deployed Stage 8 contract (`PharmaSentinelLedger`, chain 2026118) accepts event types 1–13 only and was
  **not** redeployed. Regulator holds re-use type 10 and hold decisions type 11. The Stage 8 integrity verifier
  already treats both correctly (held state per carton).
* Case-level decisions without a carton effect (no further action, correction request, discrepancy record,
  escalation) and case resolutions are **not anchored**. The contract has no event type for them, and adding one
  would require a redeployment. They are kept in the audited database (append-only timeline + audit log). This
  is a documented limitation for Stage 11.
* Payloads contain only non-personal references (case ID, decision ID, carton / batch / facility / organisation
  IDs, policy). Notes, clarification text, reasons and document contents never go on-chain.
* A new outbox event stays **pending** until the worker confirms it on Besu. The case page shows "pending – no
  transaction yet" until then. No transaction hash is ever invented.

## 4. Notifications (in-app only, no SMS or e-mail)

Holds, releases and retained holds notify the owning organisation (existing Stage 7 message). Decisions
marked "share with the organisation" notify the target organisation and appear in its inbox. Clarification
requests, responses and reviews notify the other side. Resolving a case notifies the organisations to whom it was
disclosed. Retries never duplicate notifications (idempotency inside the same transaction).
