# Compliance policy `demo-compliance-1.1` (Stage 11, Modules O and P)

An academic, explainable policy – not a government assessment; a score never suspends or sanctions anyone.
Code: `backend/analytics/compliance.py` (`score_v11`, `adjust_facts_v11`, `compare`), `app/intel.py`
(`compliance(org, policy, trigger)`), triage action `classify`. Policy 1.0 is described in
`COMPLIANCE_SCORING_RULES.md` and is unchanged.

## 1. What stays the same

* The **component weights**: documents 30 %, inventory & custody 25 %, transport & storage 20 %, blockchain integrity
  15 %, role-specific 10 % – no technical reason required a change.
* Every component rule, point value, cap, the 90-day period, evidence-coverage thresholds (≥ 0.8 reliable,
  0.6–0.8 provisional, < 0.6 no overall score), role applicability and the bands.
* **Missing evidence is never 100**: insufficient components are excluded and reported.
* **Critical flags stay independent of the score** (a confirmed blockchain mismatch, a quality hold unresolved for
  7 days).

Policy 1.1 runs the **same 1.0 scoring function** on review-adjusted evidence. Without review classifications both
policies give the same result (tested).

## 2. Evidence versus review outcome

A recorded operational event (for example a temperature excursion measured by the virtual sensor) stays a historical
fact even when the regulator decides that no further action is needed. Therefore:

| Review classification (triage → *Classify for compliance*) | Effect in policy 1.1 |
|---|---|
| *(none)* / Confirmed evidence | deduction kept |
| Reviewed – no action (triage status) | **deduction kept** – a "no action" review does not erase the event |
| Resolved without a classification | deduction kept (noted) |
| False alarm established after review | deduction **removed** (alert listed under `reviewAdjustments`) |
| Duplicate of another counted incident (`duplicateOf` required) | deduction removed **only if** the other incident is still counted |
| Infrastructure interruption | removed only for sensor-not-reporting alerts; for other evidence the deduction is kept |
| Statistical anomaly with a normal explanation | findings only (not part of the compliance evidence) – no score effect |
| Confirmed violation – corrective action recorded | deduction kept (the correction is documented) |
| Insufficient evidence to decide | deduction kept |

**Correlation (double-counting):** alerts of the same category on the same shipment are one incident – counted once;
the others are listed as `correlated_duplicate`. Each incident still belongs to one component only (unchanged).

Classification rules: regulator only, reason required, audited (`review_events`, audit log), the alert or finding
itself is never edited, the previous classification is kept in the record.

## 3. Reassessment

* New assessments use 1.1 by default: durable `compliance` jobs after receipts (Stage 10) and *Assess now*. The
  regulator can still run 1.0 for comparison (`POST /intel/compliance/{org}/assess?policy=1.0`).
* **Every run is a new document**; earlier 1.0 and 1.1 assessments are never changed. Since Stage 11 a second
  assessment in the same second gets a `-2` suffix instead of overwriting the first (a bug found by the Stage 11
  tests).
* Stored: organisation, policy version, time, period, components (score, weight, weight used, deductions with
  references, notes, inputs), evidence coverage, reliability, overall score, band, priority flags,
  `reviewAdjustments`, `previousAssessmentId`, `differencesFromPrevious` (plain-language reasons: which component
  changed, which evidence is new or no longer deducted, flag changes) and `trigger` (job / manual).
* `GET /compliance/{org}/compare` returns the latest 1.0 and 1.1 assessments, the differences between them and the
  history; the compliance pages show it as *Policy 1.0 and 1.1 side by side*.
* Dashboards never recalculate scores; they read the stored assessments.

## 4. Tests and demonstration

* `test_stage11_unit.py` – weights unchanged and identical results without classifications, false alarm,
  confirmed duplicate, duplicate of something not counted, correlation, resolved-without-classification,
  corrected violation, infrastructure only for sensor alerts, critical integrity flag, missing evidence, comparison
  text.
* `test_stage11_api.py::test_compliance_policy_11_classification_history_and_compare` – policy 1.0 history kept,
  classification validation, false alarm removes the deduction, "no action" keeps it, explanation of the
  difference, history of both policies, roles.
* Demonstration: `docs/research/stage11/COMPLIANCE_DEMONSTRATION.md`.
