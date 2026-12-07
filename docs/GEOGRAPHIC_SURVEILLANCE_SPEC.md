# Geographic surveillance specification (Stage 10)

The regulator's **India map** shows *recorded review activity* per state and union territory. It is an academic
demonstration on fictional records. It never says that a real state is dangerous or fraudulent.
Code: `backend/app/geo.py`, `backend/app/surveillance.py`, `frontend/lib/features/surveillance/`.
API: `GET /surveillance/map`, `GET /surveillance/states/{code}`, `GET /surveillance/regions` (`DATA_API_CONTRACTS.md` §17).

## 1. Two separate modes

| Mode | Data | Label |
|---|---|---|
| **Operational demo** | the local application's fictional organisations, facilities, shipments, alerts, Stage 9 findings, compliance assessments, investigation cases and held cartons (bounded reads, ≤ 2,000 per collection) | "Operational demo data – fictional organisations of this local application. Recorded review activity, not a statement about any real state." |
| **Synthetic research** | the local research dataset files (default `full-s20261201`, the Stage 9 dataset), scored with the active models; aggregated into a local cache file `backend/exports/research_geo/` | "Isolated synthetic research dataset — not operational data and not real pharmaceutical activity." |

The modes never mix. Research results are never written to Firestore and never create alerts, findings or cases.
No organisations are invented to colour the map: states without organisations show **No observed records**.

## 2. Canonical identifiers (scheme `psc-1`)

36 two-letter codes based on ISO 3166-2:IN, listed in `app/geo.py` with names and kind (28 states, 8 union
territories). Sources disagree about the 2023 ISO revision, so the codes are our own documented choice, and
every known variant is an **explicit alias**: OR→OD, TS→TG, UT/UL→UK, CT→CG, DN/DD→DH (the merged UT),
NCT→DL, plus name variants (Orissa, Pondicherry, Uttaranchal, "Jammu & Kashmir", …).

`normalize()` maps a code, name or alias to the canonical code. **Anything else becomes `UNASSIGNED`**: an
unknown or missing state is never silently put into Maharashtra or any default. The map shows `UNASSIGNED` as a
separate row ("Unassigned / unknown location").

Locations are the fictional `stateCode` of organisations and facilities. No device location is read, and the
fictional road-network coordinates of the simulator are **not** used to derive states.

## 3. Existing data (operational)

All 7 baseline organisations and facilities, plus those approved later, carry valid codes (MH, KA, GJ, TN, DL),
so nothing in the development data is unassigned. The research generator wrote `TS` for Telangana in
Stage 9; it is normalised to `TG` (generator 1.1 writes `TG`).

## 4. Attribution policy

| Record | State(s) it counts in |
|---|---|
| Organisation finding (ML, compliance warning, OCR registry) | the state of each organisation named in `organizationIds` |
| Document issue (OCR finding, certificate alert) | the document owner's organisation state. Driver documents → `UNASSIGNED` (drivers have no state) |
| Facility sensor alert (`DEV-FAC…`, facility entity) | the facility's state (or its organisation's) |
| Shipment alert / finding (delay, route deviation, excursion on a truck, delivery discrepancy, ML shipment assessment) | **source state AND destination state**, with the role kept (`source`, `destination`) |
| Driver-only event | `UNASSIGNED` (not attributed) |
| Blockchain discrepancy | the states of the organisations named in the integrity alert |
| Compliance assessment | the assessed organisation's state |
| Investigation case | the states of the organisations involved (`case.stateCodes`) |
| Explicit event location | used only when no organisation, facility or shipment link exists and the code is valid |

**No double counting nationally:** a shipment alert is drawn in two states, but national totals
(`national.distinctRecords`) count each record once. The response also reports `stateAttributions` (the sum
over states) so the difference is visible. The map caption explains this.

## 5. Layers, metrics and denominators

| Layer | Counted records (in the period) | Denominator for the rate |
|---|---|---|
| Open surveillance findings | Stage 9 findings with an open review status | observed organisations in the state |
| Statistical ML anomalies | `ml_anomaly` findings (open count shown separately) | observed organisations |
| Blockchain integrity discrepancies | `blockchain_integrity` alerts | observed organisations |
| OCR and document issues | `ocr_registry` findings + certificate alerts | observed organisations |
| Transport and sensor alerts | storage, delay, route-deviation, device, scan-mismatch alerts | **observed shipments** touching the state (source or destination, in the period) |
| Compliance assessments | latest assessment per organisation (not period-filtered) | assessed organisations |
| Open / resolved investigations | cases active / resolved or closed in the period | observed organisations |

Rate = 100 × count ÷ denominator ("per 100 observed organisations" or "per 100 observed shipments"). Rates
with different denominators are never shown on one scale. The layer label names the denominator.
Periods: last 7, 30 or 90 days, or all history (by `raisedAt`, `assessedAt`, `createdAt` or resolution time).

**Research mode** uses flagged **observations per 100 observations** of the state's synthetic organisations.
Each synthetic organisation has dozens of observations over 180 days, so a per-organisation rate would not be
comparable.

## 6. Classes and colours (documented thresholds)

| Class | Rule | Colour |
|---|---|---|
| No observed records | no organisations (or observations) and no records | grey |
| Observed, zero recorded | organisations observed, count 0 | very light green |
| Too little evidence for a rate | count > 0 but fewer than **2** observed organisations (or **5** shipments / **50** research observations) – the count is shown, the rate is not | white with **hatching** |
| Low / moderate / high recorded activity | organisation layers: < 25, 25–75, ≥ 75 per 100 organisations · shipment layer: < 5, 5–15, ≥ 15 per 100 shipments · research: < 5, 5–10, ≥ 10 per 100 observations | three blues (light → dark) |

Compliance layer: *high* = at least one organisation in priority review; *moderate* = at least one "needs
attention"; *low* = reliable assessments only in the higher band; *insufficient* = nothing assessed or only
insufficient-evidence assessments. Blue, not red, is used deliberately: the map shows how much review activity
was recorded, not danger.

**Critical concerns are shown separately:** open blockchain integrity discrepancies and cartons on quality hold
are reported per state as separate numbers (`openIntegrityDiscrepancies`, `heldCartons`) and in the drill-down.
They never disappear into an "overall" score, and **no overall risk score is computed** for any state.

## 7. State drill-down

State name; observed organisations with their latest compliance score, band, reliability and coverage;
observed shipments (with source / destination role); open alerts; findings by evidence category; compliance
distribution; priority-review organisations; open investigations (with links); held cartons; recent activity
(paginated, 20 per page, each item opens the triage dialog); coverage and computation time.
**Privacy:** organisation-level records only. Patient, prescription, referral and identity-check identifiers are
redacted (`[withheld]`) by `investigations.scrub()`, which every triage item, drill-down and report passes
through.

## 8. Freshness and cost

The operational data is read with bounded queries and cached for 20 s in the backend process, and invalidated by
every Stage 10 change. Every response carries `computedAt` and `dataLoadedAt`. Research aggregations are cached in
a file per dataset and model set. The frontend loads the map once per page visit and on filter changes; there is
no polling.
