# Compliance scoring rules (Stage 9) – policy `demo-compliance-1.0`

> **Academic prototype.** The weights are illustrative. This is **not** a government compliance
> assessment, and it uses no real legal criteria. A low score **never suspends, blocks or reports** an
> organisation automatically; a regulator decides what to do.

Code: `backend/analytics/compliance.py` (`score(facts)` is a pure function; `collect_facts(db, org)` reads
the facts). API: `GET /intel/compliance` (regulator: latest per organisation), `GET /intel/compliance/{org}`
(the organisation itself or the regulator), `POST /intel/compliance/{org}/assess`, `GET …/history`. UI: the
regulator's **Compliance** page and each organisation's **My compliance** page.

## 1. Components and weights

| Component | Weight | Applies to | Evidence it looks at |
|---|---|---|---|
| Document compliance | 30 % | every organisation role | required document types for the role (Stage 4 rules); the current version of each; its review status, expiry and latest OCR outcome |
| Inventory & custody | 25 % | all except the regulator | cartons held at own facilities; receipts; quantity conservation (initial = remaining + dispensed); open blockchain-backed state mismatches |
| Transportation & storage | 20 % | organisations that send or receive journeys or have facility sensors | storage-excursion, delay and sensor-offline alerts in the last 90 days |
| Blockchain integrity | 15 % | all | own Stage 8 ledger events (confirmed / pending / failed / mismatch); the cached "verify everything" result |
| Role-specific transactions | 10 % | pharmacy: dispensing; others: shipments sent / received | pharmacy: refused dispensing attempts; others: graph findings as sender, receipts left open > 3 days after arrival |

Period: the **last 90 days** for alerts and dispensing. Documents and ledger events: their current state.

## 2. How a component is scored

* Every component **starts at 100** and loses points only for **confirmed, listed incidents**. Each
  deduction states its reason and evidence references (alert, document, shipment or event IDs).
* Each component has a **cap of 100 points** of deductions. Capped deductions are marked `capped`.
* **Status** of a component:
  * `not_applicable`: the component does not apply to the role (e.g. transport for an organisation without
    journeys or sensors);
  * `insufficient_data`: it applies, but there is not enough evidence (fewer than 1 evidence item). It is
    **not scored and never counted as 100**;
  * `confirmed_compliant`: evidence exists and nothing was deducted;
  * `violations_found`: evidence exists and deductions were made.

**Deductions**

| Component | Incident | Points |
|---|---|---|
| Documents | a required type missing | its share (100 ÷ number of required types) |
| Documents | current version expired | its share |
| Documents | current version rejected in review | its share |
| Documents | latest OCR outcome `registry_mismatch` or `unknown_reference` | 40 % of its share |
| Documents | no OCR result yet | none – a note that it is judged on its review status only |
| Inventory & custody | quantity-conservation failure on a carton | 25 each |
| Inventory & custody | open blockchain-backed state mismatch | 50 each |
| Transportation & storage | storage excursion alert | 15 each |
| Transportation & storage | delivery delay on a shipment the organisation sent | 5 each |
| Transportation & storage | sensor not reporting | 5 each |
| Transportation & storage | route deviation | **none**: attributed to the driver, not the organisation (note) |
| Blockchain integrity | event refused by the contract (`failed`) | 20 each |
| Blockchain integrity | event with a different hash on the chain (`integrity_mismatch`) | 50 |
| Blockchain integrity | event pending > 1 hour | **none**: infrastructure, not tampering (note) |
| Role-specific (pharmacy) | dispensing attempt refused by the prescription rules | 10 each |
| Role-specific (others) | graph finding with the organisation as sender | 30 each |
| Role-specific (others) | arrived shipment not received within 3 days | 5 each |

**No double counting:** each incident is counted in **one** component only. For example, a storage
excursion counts under transport & storage, and the quality hold it causes raises a *flag* (§4) rather than
a second deduction.

## 3. Overall score, evidence coverage, reliability, bands

* **Overall score** = the weighted mean of the **assessed** applicable components. The weights of
  components that are not applicable or have insufficient data are redistributed proportionally over the
  assessed ones, and each component shows the weight it effectively received (`weightUsed`).
* **Evidence coverage** = assessed weight ÷ applicable weight.

| Coverage | Reliability | What is shown |
|---|---|---|
| ≥ 0.8 | `reliable` | overall score + band |
| 0.6 – 0.8 | `provisional` | overall score + band, marked provisional |
| < 0.6 | `insufficient` | **no overall score** ("No reliable overall score") |

| Band | Score |
|---|---|
| `higher_demo_compliance` | ≥ 80 |
| `needs_attention` | 60 – 79.99 |
| `priority_review` | < 60 |

**Always read the score together with the coverage.** Removing evidence never raises a component to 100,
but it can remove a component from the average. The sensitivity check below shows this happening.

## 4. Priority-review flags (separate from the score)

These raise `priorityReview = true` **whatever the score is**:
* `confirmed_integrity_mismatch`: an open blockchain-backed integrity alert, or an event with a different
  hash on the chain;
* `unresolved_quality_hold`: a carton on quality hold for **more than 7 days** without a decision.

A `compliance_warning` finding and a deduplicated regulator alert are created when the band is
`priority_review` or a flag is raised.

## 5. Measured examples (development data, 1 Dec 2026)

| Organisation | Score | Band | Coverage | Notes |
|---|---|---|---|---|
| ORG-M01 (manufacturer) | 100 → **92.5** after the Stage 9 demo | higher demo compliance | 1.0 | documents dropped to 80 when the OCR demo uploaded a licence whose printed holder differs from the synthetic registry (−40 % of that type's share); transport not applicable |
| ORG-W01 (warehouse) | 88.0 | higher demo compliance | 1.0 | transport & storage 40: four storage alerts × 15 (one facility humidity alert ALT-02, three temperature excursions on SHP-09 / SHP-14 from the Stage 6 demonstrations) |
| ORG-D01 (distributor) | 99.0 | higher demo compliance | 1.0 | one delay alert (−5 in transport) |
| ORG-P01 (pharmacy) | 98.75 | higher demo compliance | 0.8 | transport insufficient data (only receives); one refused dispensing attempt (−10 role-specific) |

**Sensitivity check on real facts, changed in memory only** (nothing was written;
`docs/research/stage9/compliance_sensitivity.json`):

| Change applied to a copy of ORG-D01's facts | Score | Band | Coverage | Flags |
|---|---|---|---|---|
| as recorded | 99.0 | higher demo compliance | 1.0 | – |
| a required document expired 10 days ago | **69.0** | **needs attention** | 1.0 | – |
| a quality hold unresolved for 10 days | 99.0 | higher demo compliance | 1.0 | **unresolved_quality_hold** |
| one blockchain hash mismatch | 91.5 | higher demo compliance | 1.0 | **confirmed_integrity_mismatch** |
| all transport and custody evidence removed | 100.0 | higher demo compliance (**provisional**) | **0.688** | – |

The last row shows why coverage is displayed next to the score: with less evidence the score can look
better, but coverage and reliability fall, and the UI states this.

## 6. Limitations

* The weights and point values are the author's illustrative choices.
* Alerts are taken as recorded. *Correction (Stage 10 review of the code):* the Stage 9 text said a wrongly
  raised alert lowers the score "until it is resolved". In fact policy `demo-compliance-1.0` counts every
  alert raised in the 90-day period, whatever its review status, so a wrongly raised alert keeps lowering the
  score until it leaves the period. Discounting alerts that a regulator reviewed as "no action" would be a
  policy change (`demo-compliance-1.1`) and is recommended for Stage 11.
* The 90-day period and the thresholds (1 hour pending, 3 days late receipt, 7 days hold) are policy
  parameters for the demo.
* The score describes records in this prototype, not the real-world conduct of a company.

## 7. Stage 10 integration (Module P)

The policy itself is unchanged (`demo-compliance-1.0`). Stage 10 uses its results:
* **Durable recomputation:** a delivery receipt writes a `compliance__<receiving org>@<day>` job in the same
  transaction (`ASSESSMENT_JOB_ARCHITECTURE.md`). The regulator can still assess any organisation by hand.
* **Surveillance centre:** the card "priority-review organisations" and the India map layer *Compliance
  assessments* (assessed organisations, priority review count and mean reliable score per state). The state
  drill-down shows each organisation's latest score, band, reliability and coverage, plus the band distribution.
* **Investigations:** a case shows the latest compliance assessments of its organisations. A compliance
  assessment can be linked as evidence (snapshot with policy version). The *Compliance* report lists the
  latest assessment per organisation.
* **Regulator holds:** a carton held by a case decision counts as held. After 7 days unresolved, the existing
  `unresolved_quality_hold` priority-review **flag** appears. It is a flag for human review, not a score
  deduction and not a sanction.
* A compliance score or flag never opens a case, applies a hold or restricts an account by itself.

## 8. Stage 11

Policy `demo-compliance-1.1` (`COMPLIANCE_POLICY_1_1.md`) is now the default for new assessments; this document still
describes policy 1.0, whose rules and results are unchanged. Written-off cartons (Stage 11) are never counted as
conservation failures (fact collection, both policies).
