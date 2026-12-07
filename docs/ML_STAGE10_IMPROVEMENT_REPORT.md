# ML improvement report (Stage 10) – purchase bursts, timing domain shift, honest re-evaluation

All numbers below were **measured** on synthetic data. They show how well each method finds the author's
injected scenarios; they say nothing about real pharmaceutical fraud. Files: `docs/research/stage10/`.
The Stage 9 dataset, models and evaluation (`docs/research/stage9/`, `full-s20261201`) are **unchanged**.

## 1. Summary for decision-makers

| Question | Answer |
|---|---|
| Did the new order model (short-window features) beat the Stage 9 model? | **No.** On two independent evaluation datasets its F1 was 0.111 and 0.216 vs 0.193 and 0.254 for the Stage 9 model. **Not activated.** |
| Can purchase bursts be detected? | Partly. A transparent short-window rule (thresholds chosen on training data) caught **45.5 % of observable bursts** at a 5.9 % false-alarm rate (fresh data). The models caught 0–14 %. Overall F1 did not improve, so the rule is shown as an **informational flag only** (never a finding). |
| Why did real deliveries look "too fast"? | Not a bug: drivers chose 60–80 km/h in the simulator while "planned time" assumes 40 km/h. Generator 1.1 now samples realistic speed choices. |
| Did a speed-aware shipment model help? | It removed the misleading "short travel time" explanation for 4 of the 7 deliveries where the Stage 9 model gave it, but scored lower on independent data (F1 0.515 / 0.537 vs 0.636 / 0.594). **Not activated.** |
| What is active now? | The same three Stage 9 models. Plus: features-1.1 context for order assessments, the informational burst flag, generator 1.1, and deterministic dataset generation. |

## 2. A reproducibility defect found and fixed

While trying to reproduce the Stage 9 dataset, the **unchanged Stage 9 code** produced different files (3,243
orders instead of 3,590). Root cause: the generator iterated a Python `set` of (seller, buyer) links. The order of
a set of strings depends on Python's per-process hash seed (`PYTHONHASHSEED`), so supplier choices differed
between processes. The Stage 9 unit test generated twice **in the same process** and therefore could not see it.

Fix: iterate the links in sorted order. Generator versions 1.0 and 1.1 now produce byte-identical files across
processes with different hash seeds, which a new test runs as two separate Python processes. The stored Stage 9
files stay the evaluated, checksum-verified originals, but they cannot be regenerated exactly; this is stated
here and in `SYNTHETIC_DATASET_SPEC.md`.

## 3. Timing domain shift (Module T)

Measured on the 8 completed development journeys (read-only):

| Journey | Planned km | Driven km | Virtual seconds | Average speed | Target speed set by the driver | Delay ratio |
|---|---|---|---|---|---|---|
| JRN-04 | 12.2 | 14.46 (deviation) | 877 | 59.4 km/h | 60 | 0.80 |
| JRN-05 | 12.2 | 12.2 | 696 | 63.1 | 70 | 0.63 |
| JRN-06 | 12.2 | 12.2 | 1,091 | 40.2 | 40 | 0.99 |
| JRN-07 | 12.2 | 12.2 | 599 | 73.3 | 70 | 0.55 |
| JRN-08 | 12.2 | 12.2 | 568 | 77.3 | 80 | 0.52 |
| JRN-09 | 5.8 | 5.8 | 270 | 77.3 | 80 | 0.52 |
| JRN-10 | 12.2 | 12.2 | 553 | 79.5 | 80 | 0.50 |
| JRN-11 | 5.8 | 5.8 | 277 | 75.5 | 80 | 0.53 |

Formulas checked in `app/sim/motion.py` and `ml/operational.py`:
* `simElapsedSec` adds **virtual** seconds, including paused time, while the truck is moving or paused;
* the truck advances `speedKph / 3600 × virtual seconds`;
* planned time = planned route km ÷ 40 km/h; delay ratio = virtual seconds ÷ planned seconds.

The time multiplier (fast-forward) only changes how many virtual seconds pass per real second; it does **not**
change the ratio. The ratio therefore equals roughly 40 ÷ the chosen speed, plus pauses and deviations, and
the journeys driven at 80 km/h correctly give about 0.5. This is **not an implementation error**: it is
legitimate driver behaviour that the Stage 9 generator did not model (it assumed 40 km/h for everyone). The
existing delay rule (ratio > 1.5) is unaffected.

**Change:** generator 1.1 samples the chosen speed (30–80 km/h: 5 / 45 / 17 / 13 / 10 / 10 %) and divides the
normal ratio by speed ÷ 40. Historical operational records were **not** changed.
**Result:** see §6. The speed-aware candidate model was not better overall, so the Stage 9 shipment model stays
active. Its explanations for fast deliveries still mention "short travel time", which is documented as a known
domain shift. Neither model flags any of the 8 real deliveries (`dev_journeys_domain_shift.json`).

## 4. Purchase-burst features (Module R) – `features-1.1`

The new order features use only **earlier** orders of the same buyer, and say whether the current order is
included (`FEATURE_ENGINEERING.md` has the full table):

| Feature | Current order included? |
|---|---|
| `orders_1h`, `orders_24h`, `orders_7d` (previous orders in 1 h / 24 h / 7 days) | no |
| `units_24h_rel` = (this order + previous 24 h units) ÷ buyer's 90-day median order | **yes** (numerator) |
| `min_gap_hours` = smallest gap among this order and the 3 previous | **yes** |
| `recent_vs_normal` = (previous 7-day orders + 1) ÷ buyer's mean weekly orders in days 8–90 | **yes** (+1) |
| `normal_weekly_orders` = buyer's mean weekly orders in days 8–90 | no (context: legitimately busy buyers) |

Feature versioning: `features-1.0` (Stage 9 columns) and `features-1.1` (+7 order columns) are both defined.
Every model's `meta.json` names its version. Inference computes exactly that model's columns, and the registry
refuses a model whose version is unknown. The Stage 9 models (features-1.0) stay valid and active, which a
compatibility test covers. Rollback means activating an older version (`scripts\ml-models.ps1 -Activate`).

## 5. Realistic synthetic bursts (generator 1.1)

* **Burst:** when the scenario starts, the buyer places **2–4 more orders within hours** (20–150 minutes apart),
  each of *ordinary* size (0.5–1.1 × typical). The first order of a burst cannot be recognised from earlier records,
  so it is labelled `observable = 0`; bursts are reported both "all" and "observable".
* **Decoys that are not anomalies:** legitimate same-day restock orders (4 % of buyer-days) and the seasonal surge,
  plus naturally busy buyers (hidden size factor).
* The datasets were generated (seed, rows) and validated (39/39 checks each). Labels stay in separate files.

| Dataset | Use | Orders | Bursts (observable) |
|---|---|---|---|
| `full-s20261210` | training + validation (threshold, rule design) | 4,258 | 111 (74) |
| `full-s20261231` | evaluation round 1 (never used for tuning) | 3,421 | 77 (47) |
| `full-s20261299` | evaluation round 2 – fresh data for the methods revised after round 1 | 4,375 | 96 (66) |

## 6. Honest re-evaluation (Module S)

The Stage 9 test partition had been inspected while designing the new features, so it was **not** reused.
Candidate models were trained on `full-s20261210` (grouped 60/20/20 split by organisation; threshold = maximum F1
on its validation partition; `random_state = 42`). They were compared once on round 1. After round 1 one more
rule was designed **using the training dataset only**, and **every** method was measured again on the fresh
round-2 dataset. Round-1 results are reported unchanged.

### Purchase requests

| Method | Round 1 P / R / F1 / FPR | Round 2 P / R / F1 / FPR | ROC-AUC (R1 / R2) | Observable bursts caught (R1 / R2) |
|---|---|---|---|---|
| Stage 9 order model (`order-if-…-f999`, features-1.0) | 0.342 / 0.135 / **0.193** / 0.016 | 0.489 / 0.172 / **0.254** / 0.011 | 0.610 / 0.657 | 2 % / 0 % |
| New order model (`order-if-…-302b`, features-1.1) | 0.233 / 0.073 / 0.111 / 0.014 | 0.473 / 0.140 / 0.216 / 0.010 | 0.621 / 0.695 | 4 % / 14 % |
| Existing rule (> 3 × own median) | 0.239 / 0.301 / **0.266** / 0.057 | 0.248 / 0.304 / **0.273** / 0.056 | – | 9 % / 5 % |
| Burst rule A (a priori: ≥ 2 orders in 24 h, or busy week) | 0.067 / 0.378 / 0.114 / **0.314** | 0.087 / 0.440 / 0.145 / **0.280** | – | 72 % / 82 % |
| Burst rule B (tuned on training data: ≥ 2 in 24 h AND gap ≤ 1.5 h AND ≥ 2 × median volume) | – | 0.150 / 0.172 / 0.160 / **0.059** | – | – / **45.5 %** |
| Hybrid: new model OR rule A | 0.071 / 0.404 / 0.121 / 0.314 | 0.095 / 0.488 / 0.159 / 0.281 | – | 72 % / 82 % |
| Hybrid: new model OR rule A OR existing rule | 0.093 / 0.601 / 0.161 / 0.350 | 0.107 / 0.632 / 0.183 / 0.321 | – | 75 % / 82 % |

Per-scenario sample counts (round 2): normal 4,125; large purchase obvious 44, subtle 69; purchase exceeds
outflow 41; purchase-frequency burst 96 (observable 66). Round 1: 3,228 / 35 / 44 / 37 / 77 (47).

**Reading:**
* The new Isolation Forest does **not** improve. Unsupervised outlier detection on one order at a time sees a
  burst order as an ordinary order from a busy buyer.
* Rule A catches most bursts but raises a false alarm on about 3 in 10 normal orders, which is unusable.
* Rule B, designed on training data only, is the only trade-off that keeps false alarms at the level of the
  existing rule (5.9 % vs 5.6 %) while catching **45.5 %** of observable bursts. The existing rule catches 4.5 %
  and the models 0–14 %. Overall F1 is still lower than the existing rule (0.160 vs 0.273), because Rule B
  catches no large purchases.

**Deployment decision:** keep the **Stage 9 order model** active (it has the best F1 of the models, and a
weaker model is never activated). Keep the existing rule as the deterministic baseline. Show **Rule B as an
informational rule flag** ("short-window purchase pattern"), plus the short-window numbers as reviewer context
on every order assessment. Neither creates findings, so false alarms do not create review work. All model
outputs remain review recommendations.

### Shipments (timing domain shift)

| Method | Round 1 P / R / F1 / FPR / AUC | Round 2 P / R / F1 / FPR / AUC |
|---|---|---|
| Stage 9 shipment model (`shipment-if-…-c951`) | 0.655 / 0.617 / **0.636** / 0.029 / 0.926 | 0.613 / 0.575 / **0.594** / 0.034 / 0.925 |
| Speed-aware candidate (`shipment-if-…-8c4e`) | 0.678 / 0.416 / 0.515 / 0.017 / 0.918 | 0.729 / 0.425 / 0.537 / 0.015 / 0.917 |
| Existing rules | 0.174 / 0.798 / 0.286 / 0.334 / – | 0.177 / 0.807 / 0.291 / 0.354 / – |

On the generator-1.1 data, with realistic speeds, the Stage 9 model keeps its quality (round-2 per-scenario:
subtle temperature drift 97.8 %, extended temperature excursion 100 %). The candidate model has fewer false alarms
but lower recall and F1. **Decision:** keep the Stage 9 shipment model. The pharmacy-week model is unchanged
(the training run's internal check: ROC-AUC 0.973), and the Stage 9 version stays active.

## 7. Feature explanations

Order assessments now carry `shortWindowContext` (orders in the last 1 h / 24 h / 7 d, smallest gap, 24-hour volume
ratio, normal weekly orders), labelled informational, plus Rule B in `ruleFlags` when it applies. The Isolation
Forest explanation (local sensitivity, `explain-1.1`) is unchanged.

## 8. Reproduce

```powershell
cd backend
.venv\Scripts\python -m ml generate --mode full --seed 20261210     # training data (generator 1.1)
.venv\Scripts\python -m ml generate --mode full --seed 20261231     # evaluation round 1
.venv\Scripts\python -m ml generate --mode full --seed 20261299     # evaluation round 2
.venv\Scripts\python -m ml train --dataset full-s20261210           # candidates – NOT activated
.venv\Scripts\python -m ml.stage10_eval --eval full-s20261299 --order-model order-if-20261201-145321-302b --shipment-model shipment-if-20261201-145313-8c4e
```

## 9. Limitations

* All data is synthetic, and the scenarios and decoys are the author's assumptions.
* Burst detection works on earlier records only: the first order of a burst is never detectable.
* Round 2 reused the a priori methods already seen in round 1. Only Rule B is "first seen" on round 2.
* One threshold per model (maximum validation F1), not calibrated to real costs.
