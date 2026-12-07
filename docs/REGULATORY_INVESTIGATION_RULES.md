# Regulatory investigation rules (Stage 10) – policy `demo-investigation-1.0`

An **academic demonstration** of how a regulator could manage cases. It is not a CDSCO investigation, not an
enforcement action, and nothing in it is automatic.
Code: `backend/app/investigations.py`, `backend/app/stage10_api.py`. UI: regulator **Investigations** (list,
Stage 9 escalation queue, case page) and the **Regulator requests** inbox of organisations and drivers.

## 1. Case record (`investigation_cases/CASE-0001`)

`id` (stable, sequential), `title`, `summary`, `priority` (high / medium / low), `status`, `createdBy`,
`createdAt`, `latestActivityAt`, `deadlineAt` (demo target: high 3 days, medium 7, low 14), `assignee`,
`linkedAlertIds`, `linkedFindingIds`, `evidenceCategories`, `organizationIds`, `driverIds`, `shipmentIds`,
`packageIds`, `batchIds`, `stateCodes` (derived from the evidence), `disclosedToOrganizationIds`, `resolution`
(`outcome`, `remarks`, `at`, `by`, `official: false`), `policy`, `origin` (manual / triage / escalated_stage9).

## 2. Lifecycle

```text
open ──► under_review ──► awaiting_clarification ──► decision_pending ──► resolved ──► closed
  │           ▲  │                 │  ▲                      │  ▲            │   ▲          │
  └──────────►┘  └────────────────►┘  └──────────────────────┘  │            ▼   │          ▼
             (any active state can go to decision_pending / resolved where listed)  reopened ◄─┘
```

| From | Allowed next |
|---|---|
| open | under_review, awaiting_clarification, decision_pending, resolved |
| under_review | awaiting_clarification, decision_pending, resolved |
| awaiting_clarification | under_review, decision_pending |
| decision_pending | under_review, awaiting_clarification, resolved |
| resolved | closed, reopened |
| closed | reopened |
| reopened | under_review, awaiting_clarification, decision_pending, resolved |

* Every transition needs a **reason**. Resolving also needs an **outcome**: no further action, corrective action
  recorded, hold decision recorded, unresolved discrepancy recorded, or referred for further manual review.
* Automatic moves: a clarification request moves an active case to *awaiting clarification*; accepting the
  response moves it back to *under review*; a recorded decision moves it to *decision pending* (except
  "escalate for manual review").
* Resolving marks the linked alerts and findings as resolved and appends to their history.
  It **does not** release quality holds, **does not** free a truck that still carries unreceived cartons, and
  writes nothing off. The case page lists any remaining cargo obligations.

## 3. Opening a case without duplicates

* `POST /investigations` needs a `clientRequestId`. Repeating the same request returns the same case
  (idempotency).
* Each linked alert or finding gets a uniqueness key (`unique_keys/case_link__alert__ALT-22`). A second request,
  even with a new request ID, that names a record already in an **active** case returns that case with
  `existing: true` and opens nothing new.
* Independent cases about the same organisation are allowed (they link different records).
* Opening a case sets linked alerts to *investigating* and linked findings to *escalated_to_investigation*; their
  own histories record the case ID.

## 4. Evidence and snapshots (Module K)

When evidence is linked, the case stores a **snapshot** (`investigation_evidence/CASE__type__id`). It holds the
scrubbed copy of the record, its version (model, policy or OCR config), who and when, and a fingerprint.
Evidence types: alert, finding, ML assessment, OCR assessment, compliance assessment, ledger event, shipment,
carton (package), document.

The case page compares each snapshot with today's record:
* **current**: unchanged;
* **superseded**: the evidence changed since it was captured, for example after a re-assessment. The snapshot is
  still shown as the evidence used, and a newer ML assessment is named but never replaces it. Review-workflow
  fields (status, triage, review history) are not evidence and do not make a snapshot superseded;
* **unavailable**: the record no longer exists.

The case page also shows the ML assessment of a linked finding (model version, score, threshold, explanation)
and the OCR result (file version and SHA-256, fields, comparisons). For shipments it shows the manifest,
received and missing cartons, driver, truck, the supply-link authorisation recorded at the time, the journey
(planned and travelled km, virtual seconds, deviation episodes) and the sensor summary. It also shows carton
states and hold histories, related blockchain events (status, transaction hash, block; pending stays pending),
the last cached integrity verification, the latest compliance assessments of the involved organisations, and
the case's audit events.

**Privacy:** snapshots, triage items, drill-downs and reports remove keys about patients, prescriptions,
referrals, identity checks, biometrics, passwords, keys, tokens and raw transactions. They also replace
`PAT-…`, `RX-…`, `REF-…` and `IDC-…` identifiers inside any text with `[withheld]`. OCR text excerpts are not
copied into cases.

## 5. Timeline (`investigation_events`, append-only)

Kinds: case_opened, evidence_linked, note, assigned, status, clarification_requested, clarification_response,
clarification_reviewed, decision, reconciliation. Each event has `visibility`:
* **regulator**: notes, assignments, status changes, internal decisions. Never visible to organisations;
* **shared**: clarification requests and responses, shared review remarks, and decisions communicated to the
  organisation.

## 6. Clarification workflow (Module L)

1. The regulator sends a request (`CLR-0001`) to an organisation or driver **involved in the case**: a
   question, record references and a deadline (1–30 days). The recipient gets an in-app notification.
2. The organisation's users (or the driver) see it under **Regulator requests**, with only the question,
   references, deadline, their own answers and shared review remarks.
3. They answer with text and optionally the IDs of **their own** uploaded documents. Ownership is checked and
   each document's SHA-256 is recorded with the answer. Uploads use the existing private document storage and
   access rules; no public links are created.
4. The regulator accepts it, asks for more information (a new deadline; the recipient can answer again), or
   withdraws it. Remarks can be kept regulator-only.
5. Another organisation gets 403 for the request. The inbox never contains regulator-only notes.

## 7. Authorisation

Only the regulator role can list, open, change or report cases, use triage, send or review clarifications and
record decisions. Roles come from the server-side account, never from the client. Organisations and drivers can
only use `/clarifications/mine`, read their own requests and answer them.

## 8. Discrepancies and reconciliation (Module N)

For a partially received shipment the case keeps the original manifest, the received carton list and the missing
cartons. The missing cartons stay in the driver's custody, the allocation stays open and the truck stays assigned.
The regulator can ask for clarification and can record an *unresolved discrepancy* decision, which changes
nothing physically.

When the missing cartons are later received with the **existing authorised receipt operation**, the same receipt
transaction adds a *reconciliation* event to every active case about that shipment. Nothing is ever
"received" by the case itself. A permanent-loss write-off is **not** implemented: the blueprint defines no
quantity-accounting or blockchain reconciliation rule for it, so it is a Stage 11 decision.
