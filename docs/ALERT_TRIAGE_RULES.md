# Alert triage rules (Stage 10) – policy `demo-triage-1.0`

The regulator's **Alerts & findings triage** page brings every existing alert (`alerts`) and every Stage 9
finding (`surveillance_findings`) into one list. **No new duplicate evidence is created.** Each item points to
its original record, and the original ID, history and evidence stay unchanged.
Code: `backend/app/surveillance.py` (`triage`, `triage_item`, `correlate`), `backend/app/investigations.py`
(`triage_action`). API: `GET /triage`, `POST /triage/action`, `GET /triage/{source}/{id}/history`, `GET /triage/escalated`.

## 1. Evidence types stay separate

| Evidence type | Source | What it is **not** |
|---|---|---|
| Route deviation, delivery delay, temperature / humidity excursion, sensor offline | Stage 6 rule-based alerts | not misconduct by themselves |
| Delivery discrepancy / driver-reported problem | Stage 5/7 scan and receipt alerts | not a confirmed loss |
| Quality hold | Stage 7 holds (cartons) | not a medical judgement |
| Blockchain integrity discrepancy | Stage 8 verification | a confirmed data mismatch, which needs review |
| Blockchain infrastructure warning | Stage 8 | **not** a fraud finding (the chain was unavailable) |
| Statistical ML anomaly (marked "AI") | Stage 9 Isolation Forest | **not** proof; a statistical outlier |
| Graph flow finding | Stage 9 NetworkX rules | not proof of diversion |
| OCR registry mismatch | Stage 9 OCR | **not** proof of a forged document |
| Compliance warning | Stage 9 academic policy | **not** an official regulatory violation |
| Refused dispensing attempt | Stage 7 prescription rules | prescription and patient IDs are withheld |

## 2. Statuses (canonical, re-used)

Alerts keep their existing status machine (`open`, `acknowledged`, `investigating`, `resolved`, `reopened`).
Findings keep `reviewStatus`, extended in Stage 10 with `under_review`, `escalated_to_investigation`, `resolved`
and `reopened`; the Stage 9 values `escalated_for_stage10` and `reviewed_no_action` stay valid. The page shows
**one triage status** derived from them; no second status field is stored:

| Triage status | Alert status | Finding reviewStatus |
|---|---|---|
| New | open, reopened | open, reopened |
| Acknowledged | acknowledged | acknowledged |
| Under review | investigating (no case) | under_review |
| Escalated | investigating (linked to a case) | escalated_for_stage10, escalated_to_investigation |
| Reviewed – no action | resolved with `triage.resolution = no_action` | reviewed_no_action |
| Resolved | resolved | resolved |

## 3. Actions (regulator only, server-side)

| Action | Allowed from | Needs |
|---|---|---|
| Acknowledge | New | – |
| Start review | New, Acknowledged (finding: also escalated-for-Stage-10) | – |
| Reviewed – no action | any active status | **reason** (≥ 5 characters) |
| Resolve | any active status | **reason** |
| Reopen | Reviewed – no action, Resolved | **reason** |
| Assign reviewer | any | a regulator account |
| Add note | any | text (regulator-only) |
| Set review target | any | 1–60 days + reason |
| Open investigation | not yet linked | creates a case (`REGULATORY_INVESTIGATION_RULES.md`) |

* A record that belongs to an **active case** cannot be resolved or set to no action from triage. The outcome
  is recorded in the case.
* Acknowledging or resolving never deletes or changes the evidence (title, description, entity, refs).
  Resolving never releases a physical quality hold.
* Every action is idempotent (`clientRequestId`) and writes an append-only `review_events` entry
  (action, from → to, reason, who, when) plus an `audit_logs` event, in one transaction. Review notes are
  visible to the regulator only.

## 4. Review targets (demo only)

Default internal targets from the time a record was raised: **high 2 days, medium 5 days, low 10 days**. They
can be changed per record. An item past its target shows "overdue (demo target)". These are prototype workflow
targets, **not** official CDSCO service levels. Nothing happens automatically when a target is missed.

## 5. Correlation (one incident, several records)

Records are linked when they share a shipment, an entity (shipment / carton / document) or reference each other's
IDs. For example, a temperature excursion alert on `SHP-14`, the quality hold of its cartons and a compliance
warning that cites the alert all form one **correlation group** (union-find over the shared keys). The list
shows "N linked records" and the total "N records · M correlated incident groups". Linked records are shown as
one underlying incident, not as independent incidents. The originals keep their own IDs.

## 6. Filters, sorting, paging

Search (ID, title, evidence label, shipment, organisation), evidence type, severity, triage status ("needs
review" = all active), organisation, state (attribution as in `GEOGRAPHIC_SURVEILLANCE_SPEC.md` §4), shipment,
assigned reviewer, case link (linked / not linked), overdue, period. Sorting is by severity then newest, or
newest first. Pages hold 25 items (5–100).
Summary cards on the surveillance centre open this page with the matching filter, for example `?type=ml_anomaly`.

## 7. Stage 9 escalation queue (Module J)

`GET /triage/escalated` lists findings with `reviewStatus = escalated_for_stage10` that have no case yet.
**Nothing is opened automatically.** The regulator opens or links a case per finding. The original escalation
entry in `reviewHistory` is kept, and the finding moves to `escalated_to_investigation` when a case links it.
The migration is additive and repeat-safe: it only reads, and a uniqueness key per linked record prevents a
second active case.
