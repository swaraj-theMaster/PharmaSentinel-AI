# Feature engineering (Stage 9) – `features-1.0`

**One definition, used twice.** `backend/ml/features.py` defines every feature exactly once. The same
function, `features.compute(kind, inputs)`, builds the features for the synthetic training data (in
`ml.generator`, which calls `F.compute` for every observation) and for real operations (in
`ml.operational` → `ml.inference`). There is no second implementation that could drift. A training/serving
mismatch, where the model learns one formula and is served another, would make the scores meaningless.
The unit tests check that the computation is deterministic, that missing values stay missing, and that
order features use no future information. The integration test runs the operational path on a real
delivery made through the API.

The tables below are **generated from the code** (`features.DOCS`), so the documentation cannot drift from
the implementation. "Core" features count towards evidence coverage. If fewer than 60 % of the core
features are available, the result is "Insufficient data for reliable assessment." and no score is shown.

## Rules that apply to every feature

* **No personal data.** There are no patient, prescription, referral, identity-check, biometric, name,
  address, phone, e-mail or free-text fields. Pharmacy features are counts and units per week.
* **No identifiers as features.** Organisation, batch, carton and shipment IDs are never features.
  Organisation IDs are used only to keep each organisation's observations in a single partition of the
  train / validation / test split.
* **No future information.** Order history features use only orders created *before* the order being
  assessed, and only the buyer's outflow *before* it. A test checks this.
* **Missing stays missing.** A missing value is `NaN` and is never turned into 0 when 0 would mean
  something. Inside the pipeline the imputer fills it with the training median so that the forest can run,
  but evidence coverage and the explanation table still report the feature as *unavailable*.
* **Server time only.** All durations use server timestamps. Client clocks are never used.
* **Bounded values.** Ratios that can explode, such as `dispensed_vs_received_28d`, are capped (at 10) and
  the cap is documented below.

## Sensor summaries (compact, shared with the simulator)

The model never reads raw sensor rows at inference time. While a truck is moving, the Stage 6 simulator
updates a small **sensor summary** on the device record (`iot_devices/DEV-<journey>.sensorSummary`) inside
the write it already makes for every reading (`ml/sensor_summary.py`). The summary holds:
the number of readings; the minimum, maximum and sum of temperature and humidity; out-of-range counts; the
current and longest consecutive out-of-range run; the number of excursion **episodes** (the existing
Stage 6 rule: 3 consecutive readings); and the number and seconds of offline periods. The largest distance
outside the range is derived from the minimum and maximum. Reading intervals come from
the simulator (one reading every 5 simulated seconds). Offline time is the gap between readings beyond the
expected interval. The synthetic generator builds the same summary with the same function, so training and
serving use identical arithmetic.

**Planned time** for `delay_ratio` = planned route distance ÷ the simulator's default speed (40 km/h,
`app.sim.motion.DEFAULT_SPEED`). The existing delay rule fires when the actual time exceeds 1.5 × the
planned time.

### Completed delivery leg (truck journey) (`shipment`)

| Feature | Definition | Unit | Source | Missing value policy | Interpretation | Core |
|---|---|---|---|---|---|---|
| `delay_ratio` | actual simulated travel time ÷ planned time at the default speed | ratio | journey.sim.simElapsedSec, plannedDistanceKm | missing if no journey timing | 1.0 = on plan; the existing delay rule fires above ≈1.5 | yes |
| `route_deviation_episodes` | number of separate off-route episodes | count | journey.sim.deviationEpisode | missing if the journey has no simulation state | 0–1 is common | yes |
| `temp_out_fraction` | share of truck sensor readings outside the product temperature range | fraction | sensor summary | missing if no sensor summary | 0 = always in range | yes |
| `temp_max_run` | longest run of consecutive out-of-range temperature readings | readings | sensor summary | missing if no sensor summary | ≥3 = the existing excursion rule |  |
| `temp_peak_excess` | largest distance outside the temperature range ÷ range width | fraction of range | sensor summary + storage profile | missing if no sensor summary | how far, not only how long |  |
| `hum_out_fraction` | share of readings outside the humidity range | fraction | sensor summary | missing if no sensor summary |  | yes |
| `hum_max_run` | longest run of consecutive out-of-range humidity readings | readings | sensor summary | missing if no sensor summary | ≥3 = excursion rule |  |
| `sensor_offline_fraction` | offline seconds ÷ (observed + offline seconds) | fraction | sensor summary | missing if no sensor summary | data completeness of the trip |  |
| `rejected_scan_ratio` | rejected scan attempts ÷ all scan attempts (pickup + delivery) | fraction | scan_events | missing if no scan records | wrong / foreign codes scanned | yes |
| `missing_carton_ratio` | cartons not received at the first receipt ÷ cartons shipped | fraction | shipment.receivedPackageIds | always available after a receipt |  | yes |
| `cold_chain` | 1 if any carton needs the cold-chain profile | 0/1 | product.storageProfileId | missing if the product is unknown | separates ambient and cold-chain patterns |  |
| `log_cartons` | log(1 + cartons in the shipment) | log count | shipment.packageIds | always available | size of the delivery |  |

### Purchase request (`order`)

| Feature | Definition | Unit | Source | Missing value policy | Interpretation | Core |
|---|---|---|---|---|---|---|
| `log_units` | log(1 + units requested) | log units | order_items | always available | size | yes |
| `relative_units` | units ÷ median units of the same buyer's orders in the previous 90 days | ratio | orders (history before this order) | missing if fewer than 3 earlier orders | compares a buyer with its own normal volume | yes |
| `orders_30d` | number of the buyer's orders in the previous 30 days | count | orders | 0 is a real value | frequency | yes |
| `days_since_prev` | days since the buyer's previous order | days | orders | missing for the first order | very small values = bursts | yes |
| `items` | number of product lines | count | order_items | always available |  |  |
| `units_vs_outflow` | units ÷ units the buyer passed on (sold / dispensed) in the previous 30 days | ratio | dispensing / onward shipments | missing if no outflow is recorded | buying far more than one passes on | yes |
| `buyer_is_pharmacy` | 1 for a pharmacy buyer, 0 for a distributor | 0/1 | organization.type | always available | role context, not an identity |  |

### Pharmacy dispensing activity (trailing 7 days) (`pharmacy_week`)

| Feature | Definition | Unit | Source | Missing value policy | Interpretation | Core |
|---|---|---|---|---|---|---|
| `log_units_7d` | log(1 + units dispensed in the last 7 days) | log units | dispensing | 0 is a real value | volume | yes |
| `tx_7d` | dispensing transactions in the last 7 days | count | dispensing | 0 is a real value |  | yes |
| `mean_units_tx` | mean units per transaction in the last 7 days | units | dispensing | missing if no transaction |  |  |
| `max_units_tx` | largest single transaction in the last 7 days | units | dispensing | missing if no transaction |  |  |
| `relative_week` | units in the last 7 days ÷ mean weekly units of the 4 weeks before | ratio | dispensing | missing without earlier activity | compares a pharmacy with itself | yes |
| `dispensed_vs_received_28d` | units dispensed ÷ units received in the last 28 days (capped at 10) | ratio | dispensing + receipts | missing if nothing was received or dispensed | dispensing more than was delivered | yes |
| `blocked_attempts_7d` | dispensing attempts refused by the prescription rules in the last 7 days | count | alerts (category prescription) | missing if not recorded |  |  |
| `stock_discrepancy_ratio` | cartons whose original ≠ remaining + dispensed ÷ cartons held | fraction | packages | missing if no cartons held | quantity conservation | yes |
| `holds_28d` | cartons put on quality hold in the last 28 days | count | packages | 0 is a real value |  |  |
## The existing deterministic rules (baseline, kept separate)

`features.rule_flags(kind, f)` re-implements the rules the application already had before Stage 9, using
the same features. These rules are the **baseline** in `MODEL_EVALUATION.md`, and they are shown next to
model results as *separate evidence*:

| Kind | Rule | Origin |
|---|---|---|
| shipment | delay ratio > 1.5 | Stage 6 delay alert |
| shipment | route deviation episodes ≥ 1 | Stage 6 route-deviation alert |
| shipment | temperature or humidity run ≥ 3 consecutive readings | Stage 6 excursion rule |
| shipment | sensor offline fraction > 0 (any offline period) | Stage 6 sensor-offline rule |
| shipment | any carton missing at the first receipt | Stage 7 partial-receipt rule |
| order | units > 3 × the buyer's own median order of the previous 90 days (`relative_units` > 3; needs ≥ 3 earlier orders) | **new documented comparison rule.** No order rule existed before Stage 9, so one simple, explainable threshold serves as the baseline |
| pharmacy week | any dispensing attempt refused by the prescription rules | Stage 7 blocked-dispensing rule |
| pharmacy week | stock discrepancy ratio > 0 | Stage 7/8 quantity-conservation rule |

## Stage 10: short-window purchase features (`features-1.1`)

Seven order features were **added** (none changed). "Previous" means strictly earlier orders of the same buyer.
The current order is excluded unless the definition says it is included. No future information is used, and a
unit test checks this.

| Feature | Definition | Unit | Missing value policy | Why it helps |
|---|---|---|---|---|
| `orders_1h` | previous orders in the hour before this order | count | 0 is a real value | several orders within an hour |
| `orders_24h` | previous orders in the 24 hours before | count | 0 is a real value | short-window burst |
| `orders_7d` | previous orders in the 7 days before | count | 0 is a real value | |
| `units_24h_rel` | (units of this order + units of the previous orders in the last 24 h) ÷ the buyer's median order units of the previous 90 days | ratio | missing if fewer than 3 earlier orders in 90 days | volume requested within one day vs. the buyer's normal single order |
| `min_gap_hours` | smallest gap between consecutive orders among this order and the buyer's 3 previous orders | hours | missing for the first order | very small = rapid repeats |
| `recent_vs_normal` | (previous orders in the last 7 days + 1) ÷ the buyer's mean weekly orders in days 8–90 before | ratio | missing if fewer than 3 orders in days 8–90 | recent activity vs. the buyer's own normal |
| `normal_weekly_orders` | the buyer's mean weekly orders in days 8–90 before | orders / week | 0 is a real value | context: legitimately busy buyers order often |

**Informational burst rule** (`features.burst_rule`, shown next to the existing rules in `ruleFlags`, never a
finding): `orders_24h ≥ 2` AND `min_gap_hours ≤ 1.5` AND `units_24h_rel ≥ 2`. The thresholds were chosen on the
training dataset and measured once on fresh data: 45.5 % of observable bursts caught at a 5.9 % false-alarm rate
(`ML_STAGE10_IMPROVEMENT_REPORT.md`).

**Where they are used:** the candidate order model trained on features-1.1 was *not* better on independent data
and is not active. The active Stage 9 order model still uses features-1.0. Every order assessment nevertheless
stores the seven values as `shortWindowContext`, so that the reviewer can see recent activity.

## Versioning

`FEATURE_SETS = {"features-1.0": …, "features-1.1": …}` (`ml/features.py`). Every model's `meta.json` records
its `featureVersion`, and inference computes **the version of the model that is loaded**. A Stage 9 model keeps
receiving exactly its 1.0 features. An unknown version, or a model whose feature list differs from its
declared set, is refused at activation and at load (unit test). New training runs use `FEATURE_VERSION =
"features-1.1"`. A changed definition always needs a new version, a new training run and an explicit activation.
