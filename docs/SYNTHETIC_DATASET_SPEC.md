# Synthetic research dataset specification (Stage 9)

The models in PharmaSentinel AI are trained and evaluated **only on synthetic data** made by
`backend/ml/generator.py`. Every organisation, product, batch, order, journey, sensor reading, dispensing
record and document in it is invented. There is no real patient, prescription, company, licence,
government seal or signature. The labels mark **injected synthetic scenarios**, not real fraud.

## 1. Where the data lives

| Item | Location |
|---|---|
| Dataset | `backend/exports/research_datasets/<mode>-s<seed>/` (CSV + `manifest.json` + `validation.json` + `eda/`) |
| Evaluation runs | `backend/exports/evaluation_reports/<dataset>-<timestamp>/` |
| Curated copy for the report | `docs/research/stage9/` |

Research data is **never written to Firestore** and never anchored on the blockchain; the generator does
not create transaction hashes at all. It does not touch the development or test emulators. `backend/exports/`
is excluded from version control.

## 2. Commands

```powershell
scripts\ml-generate.ps1                  # full size, seed 20261201 (≈ 18 s) + validation + EDA
scripts\ml-generate.ps1 -Mode small      # quick (40 organisations, 90 days)
# equivalent:  backend\.venv\Scripts\python -m ml generate --mode full --seed 20261201
#              backend\.venv\Scripts\python -m ml check --dataset full-s20261201
```

The same mode and seed always produce **byte-identical** CSV files (unit test
`test_generation_is_reproducible`). A different seed gives different data.

## 3. Sizes

| Mode | Organisations | Products | Batches | Days | Orders (target) | Journeys | Dispensing (target) | Documents |
|---|---|---|---|---|---|---|---|---|
| small | 40 | 12 | 150 | 90 | 500 | 300 | 1,200 | 40 |
| medium | 90 | 20 | 600 | 150 | 2,000 | 1,200 | 4,500 | 120 |
| full | 150 | 30 | 1,500 | 180 | 5,000 | 3,000 | 10,000 | 300 |

**What the full run actually produced** (seed 20261201, 17.6 s, `manifest.json`):

| Table | Rows | Table | Rows |
|---|---|---|---|
| organizations / facilities | 150 / 150 | products / storage_profiles | 30 / 3 |
| supply_links | 276 | batches | 1,500 |
| cartons | 14,401 | orders (= reservations = allocations) | **3,590** |
| shipments / journeys / scan_stats | 3,000 each | sensor_readings | 149,530 |
| dispensing | 11,074 | quality_holds | 61 |
| inventory_inconsistencies | 23 | documents | 300 |
| features_shipment / order / pharmacy_week | 3,000 / 3,590 / 1,680 | labels_* (separate) | same counts |

**Honest note:** the order target of 5,000 was **not** reached. Orders are generated as a random process
that depends on stock being available. In the early simulated days distributors and pharmacies have no
stock yet, so many potential orders do not happen. The order rate was already raised (× 2.2). Raising it
further would distort the purchase-frequency patterns, so the realistic 3,590 orders were kept and are
reported as they are.

## 4. How the data is generated

* **One timeline** of `days` days starting 5 Jan 2026. 150 organisations are spread over the four supply
  roles and Indian state codes. Names are clearly fictional and marked "(synthetic)", for example
  "Dhar Pharma Labs (synthetic)".
* **Hidden size factor.** Each organisation has a log-normal size factor that is *not* written to any
  table. Some buyers are therefore legitimately large, so a model cannot simply learn "large = suspicious".
* **Authorised supply links** (276) connect manufacturer → warehouse → distributor → pharmacy. Every
  transfer in the dataset follows an active link. The graph rules are evaluated separately on the research
  graph in `GRAPH_ANALYSIS_SPEC.md`.
* **Batches and cartons.** Cartons hold whole-carton quantities, flow downstream with **FEFO** (first
  expiry, first out) and are **conserved**: initial units = remaining + dispensed, except where an
  inventory inconsistency is injected deliberately.
* **Orders → reservation → allocation → shipment → journey.** Each journey has a planned distance, a
  planned time at 40 km/h, an actual time, route-deviation episodes, scan attempts and rejections, and a
  temperature/humidity series of about 50 readings at 5-second intervals. The series follows the product's
  storage profile (2–8 °C cold chain, 15–25 °C, or 15–30 °C).
* **Dispensing** at pharmacies is recorded as non-personal statistics only (date, product, units,
  blocked attempts). Pharmacy weeks are aggregated into `features_pharmacy_week`.
* **Ordinary exceptions that are NOT anomalies** overlap with the anomalies on purpose: a flu-season surge
  (+60 % pharmacy demand for a period), single sensor spikes, normal delays, an occasional missing carton
  that turns up later, and one-off route deviations. Without them the task would be unrealistically easy.
* **300 fictional documents** (licences, GMP certificates, etc.) with a fictional registry. They feed the
  OCR evaluation (`OCR_ARCHITECTURE.md`).

## 5. Injected anomaly scenarios (subtle and obvious)

Rates are per observation. "Subtle" scenarios are deliberately close to normal behaviour.

| Kind | Scenario | Rate | Subtle? | Observations (full run) |
|---|---|---|---|---|
| shipment | delay_obvious | 1.0 % | no | 28 |
| shipment | delay_subtle | 1.0 % | **yes** | 30 |
| shipment | route_deviation_frequent | 1.0 % | no | 35 |
| shipment | temperature_excursion_extended | 1.0 % | no | 31 |
| shipment | temperature_drift_subtle | 1.2 % | **yes** | 38 |
| shipment | humidity_excursion_extended | 0.8 % | no | 29 |
| shipment | missing_cartons_repeated | 0.8 % | no | 21 |
| shipment | rejected_scans_burst | 1.0 % | **yes** | 39 |
| shipment | sensor_offline_long | 0.6 % | no | 20 |
| order | large_purchase_obvious | 1.2 % | no | 42 |
| order | large_purchase_subtle | 1.5 % | **yes** | 49 |
| order | purchase_frequency_burst | 1.0 % | **yes** | 137 (each burst spans several orders) |
| order | purchase_exceeds_outflow | 1.2 % | **yes** | 51 |
| pharmacy_week | dispensing_volume_obvious | 1.5 % | no | 23 |
| pharmacy_week | dispensing_volume_subtle | 1.8 % | **yes** | 33 |
| pharmacy_week | dispensing_without_receipts | 1.0 % | no | 21 |
| pharmacy_week | inventory_inconsistency | 1.0 % | **yes** | 25 |
| pharmacy_week | blocked_attempts_burst | 1.0 % | no | 13 |

Anomalous share: shipment 9.0 % (271 / 3,000), order 7.8 % (279 / 3,590), pharmacy week 6.8 % (115 / 1,680).

**Labels are stored separately** in `labels_shipment.csv`, `labels_order.csv` and
`labels_pharmacy_week.csv` (`obs_id, is_anomaly, scenario`). The feature tables contain no label, scenario
or "injected" column. A validation check and a unit test assert this. Labels are used only for threshold
selection (validation partition) and evaluation (test partition), never for training. Isolation Forest is
unsupervised.

## 6. Validation (39 checks, all passed for the full run)

`python -m ml check` writes `validation.json`. The 39 checks:

* **uniqueness (11):** the IDs of organisations, facilities, products, batches, cartons, orders, shipments,
  journeys, dispensing records, supply links and documents;
* **relationships (8):** facilities → organisations, batches → products, cartons → batches, orders →
  organisations, shipments → orders, journeys → shipments, sensor readings → journeys, carton dispensing →
  cartons;
* **time order (2):** received after dispatch; batch expiry after manufacture;
* **quantities (4):** carton conservation (initial = remaining + dispensed); batch total = sum of its
  cartons; dispensing per carton = the carton's dispensed units; dispensing without a carton occurs only in
  the documented injected scenario;
* **supply chain (2):** every shipment follows an authorised supply link; seller/buyer role pairs are valid;
* **other (2):** storage ranges have min < max; no duplicate rows;
* **features and labels (9, three per kind):** features and labels align one-to-one; no label column among
  the features; feature columns equal the shared definition in `features.py`;
* **privacy (1):** no column whose name suggests personal or secret data.

## 7. Exploratory data analysis (`eda/`)

Record counts, schema, per-feature summaries (missing share, quantiles), feature medians by class,
scenario counts and charts, correlation heat maps, the order-quantity distribution, shipment delay
distribution and example sensor series. `eda_summary.json` collects the key numbers. A curated copy is in
`docs/research/stage9/dataset/`.

## 7a. Stage 10: generator version 1.1 and a reproducibility fix

**Versions** (`ml/config.py`): `synth-gen-1.0` = the Stage 9 algorithm (features-1.0); `synth-gen-1.1` = the
Stage 10 default (features-1.1). `python -m ml generate --mode full --seed <n>` uses 1.1. Version 1.0 is
available through `ml.generator.generate(mode, seed, version="synth-gen-1.0")`. Each dataset manifest records
its generator and feature versions. Version 1.1 makes its extra random draws only on its own code paths:

* **Driver speed choice.** The simulator lets drivers pick 10–80 km/h, while the planned time assumes 40 km/h.
  1.1 samples a chosen speed of 30 / 40 / 50 / 60 / 70 / 80 km/h (5 / 45 / 17 / 13 / 10 / 10 %) and divides the
  normal delay ratio by speed ÷ 40. `chosen_speed_kph` is stored with each shipment.
* **Realistic purchase bursts.** `purchase_frequency_burst` now places several moderate orders within hours
  (each order looks ordinary on its own: 0.5–1.1 × normal units). The label `observable` is 0 for the first
  order of a burst, because nothing earlier can show it yet. Evaluations report detection on observable orders.
* **Decoys.** About 4 % of normal buyers place a legitimate same-day restock order (not an anomaly), so that a
  rule cannot simply flag "two orders in one day".
* **Canonical state codes.** Telangana is written as `TG` (`psc-1`, `app/geo.py`), not `TS`.

Stage 10 datasets (all passed 39 / 39 checks): `full-s20261210` (training), `full-s20261231` and
`full-s20261299` (independent evaluations). Manifests and validation results: `docs/research/stage10/datasets/`.

**Reproducibility defect found and fixed.** Stage 9's generator iterated a Python `set` of (seller, buyer)
links. Its order depends on the per-process hash seed (`PYTHONHASHSEED`), so two *processes* with the same seed
could make different supplier choices. The Stage 9 test generated twice in the same process and could not see
this. The links are now iterated in sorted order, and a unit test generates in two Python processes with
different hash seeds and compares the files byte for byte (both versions). The stored Stage 9 dataset
`full-s20261201` stays the checksum-verified original used for the Stage 9 evaluation. It cannot be regenerated
exactly by today's code, and the Stage 9 evaluation was not changed.

## 8. Limitations

* The scenarios come from the author's assumptions about what unusual supply-chain behaviour looks like.
  A model that finds them shows that the pipeline works. It does **not** show that the model would detect
  real pharmaceutical fraud.
* The timeline, distances, speeds and sensor behaviour are simplified. The real development data differs:
  for example, simulated journeys in the app run faster than planned (see `MODEL_EVALUATION.md` §6).
* The organisation population is small (150), so the per-scenario test counts are small (2–13 per
  scenario), and per-scenario rates have wide uncertainty.
