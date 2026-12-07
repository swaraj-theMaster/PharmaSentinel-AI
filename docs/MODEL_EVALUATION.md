# Model evaluation (Stage 9)

All numbers below were **measured** on the synthetic dataset `full-s20261201`. They come from the final
training run `full-s20261201-20261201-052459`, whose models are active in the app. Raw files:
`docs/research/stage9/ml-evaluation/` (metrics.json, metrics_test.csv, per-scenario CSVs, ROC / PR /
confusion / score / threshold plots, threshold-sensitivity tables, error examples).

> **What these numbers mean.** They show how well each Isolation Forest finds the *synthetic scenarios the
> author injected*, measured on organisations the model never saw. They do **not** show real-world
> effectiveness, and the models do not detect real pharmaceutical fraud.

## 1. Method

1. **Grouped split by organisation (60 / 20 / 20)**, using `GroupShuffleSplit` with seed 42 and the
   buyer organisation as the group. No organisation appears in more than one partition (unit test
   `test_grouped_split_has_no_shared_organisations`). A random row split would let the model see the same
   buyers in training and test, which inflates the results.
2. **Training** uses only the training partition, without labels. Isolation Forest is unsupervised.
3. **Threshold**: the anomaly-score threshold that maximises F1 **on the validation partition**. The
   threshold-sensitivity table shows precision, recall and F1 for every candidate threshold.
4. **Test**: one evaluation on the untouched test partition. The threshold and the model were fixed
   beforehand, and the test results were not used to change anything in the final run.
5. **Baseline**: the existing deterministic rules from `FEATURE_ENGINEERING.md`, applied to the same test
   observations.
6. Metrics: precision, recall, F1, false-positive rate, false-negative rate, accuracy, ROC-AUC, average
   precision (area under the PR curve), the confusion matrix and per-scenario detection rates.

| Kind | Train / validation / test observations | Anomalous (train / val / test) | Threshold |
|---|---|---|---|
| shipment | 1,868 / 501 / 631 | 176 / 45 / 50 | 0.4963 |
| order | 2,272 / 570 / 748 | 192 / 47 / 40 | 0.5865 |
| pharmacy_week | 1,008 / 336 / 336 | 70 / 21 / 24 | 0.4912 |

## 2. Test results (untouched test organisations)

| Kind | Method | Precision | Recall | F1 | False-positive rate | ROC-AUC | Avg. precision | TP / FP / FN / TN |
|---|---|---|---|---|---|---|---|---|
| shipment | **Isolation Forest** | 0.656 | 0.420 | **0.512** | **0.019** | 0.911 | 0.594 | 21 / 11 / 29 / 570 |
| shipment | existing rules | 0.140 | 0.660 | 0.231 | 0.349 | – | – | 33 / 203 / 17 / 378 |
| order | Isolation Forest | 0.538 | 0.175 | 0.264 | 0.009 | 0.673 | 0.233 | 7 / 6 / 33 / 702 |
| order | **simple rule (> 3× median)** | 0.340 | 0.450 | **0.387** | 0.049 | – | – | 18 / 35 / 22 / 673 |
| pharmacy_week | **Isolation Forest** | 0.581 | 0.750 | **0.655** | 0.042 | 0.961 | 0.785 | 18 / 13 / 6 / 299 |
| pharmacy_week | existing rules | 0.297 | 0.458 | 0.361 | 0.083 | – | – | 11 / 26 / 13 / 286 |

**Interpretation in plain words**

* **Deliveries:** the existing rules catch more scenarios (recall 0.66), but they raise an alarm on about
  **one in three normal deliveries** (FPR 0.35), mostly because ordinary short delays and single route
  deviations trigger them. The Isolation Forest flags far fewer normal deliveries (FPR 0.02, about 1 in
  50) but misses more scenarios (recall 0.42). The two methods complement each other, which is why the app
  shows both as separate evidence.
* **Purchase requests:** the model is **weaker than the simple rule**. ROC-AUC 0.67 means its ranking is
  only modestly better than chance. Large purchases by legitimately large buyers look similar to injected
  large purchases, and purchase bursts are hard to see from one order at a time. This result is reported
  as it is, not hidden.
* **Pharmacy activity:** the model clearly beats the existing rules (F1 0.65 vs 0.36, ROC-AUC 0.96).

## 3. Per-scenario detection (test partition)

The tables show the share of each scenario's test observations that each method flagged. Counts are small,
so treat the percentages as rough.

**Deliveries**

| Scenario | n | Isolation Forest | Rules |
|---|---|---|---|
| temperature_drift_subtle (subtle) | 5 | **100 %** | 20 % |
| temperature_excursion_extended | 5 | 100 % | 100 % |
| humidity_excursion_extended | 6 | 83 % | 100 % |
| route_deviation_frequent | 6 | 33 % | 100 % |
| missing_cartons_repeated | 3 | 33 % | 100 % |
| delay_obvious | 4 | 25 % | 100 % |
| delay_subtle (subtle) | 7 | 14 % | 71 % |
| rejected_scans_burst (subtle) | 12 | 8 % | 8 % |
| sensor_offline_long | 2 | 0 % | 100 % |
| *normal (false alarms)* | 581 | *1.9 %* | *34.9 %* |

**Purchase requests**

| Scenario | n | Isolation Forest | Rule |
|---|---|---|---|
| large_purchase_obvious | 9 | 44 % | 78 % |
| large_purchase_subtle (subtle) | 9 | 22 % | 44 % |
| purchase_exceeds_outflow (subtle) | 13 | 8 % | 54 % |
| purchase_frequency_burst (subtle) | 9 | **0 %** | **0 %** |
| *normal (false alarms)* | 708 | *0.8 %* | *4.9 %* |

**Pharmacy weeks**

| Scenario | n | Isolation Forest | Rules |
|---|---|---|---|
| blocked_attempts_burst | 5 | 100 % | 100 % |
| dispensing_volume_obvious | 6 | **83 %** | 0 % |
| dispensing_volume_subtle (subtle) | 9 | **56 %** | 22 % |
| inventory_inconsistency (subtle) | 4 | 75 % | 100 % |
| *normal (false alarms)* | 312 | *4.2 %* | *8.3 %* |

`dispensing_without_receipts` (21 observations in the whole dataset) happened to fall entirely into the
training and validation organisations, so it has **no test result**.

**What this shows:** the model's value is in patterns that no single rule describes. Examples are a slow
temperature drift that never makes three consecutive out-of-range readings, and dispensing volume that is
unusual for that pharmacy. Simple, sharp events (one long delay, a sensor that went offline) are caught
better by the existing rules. **Neither method detects purchase-frequency bursts** in the current feature
set. A future feature such as "orders in the last 3 days" would be needed.

## 4. Errors examined

`error_examples_<kind>.csv` lists the highest-scoring false positives and the lowest-scoring false
negatives together with their feature values. Typical false positives are normal deliveries with an
ordinary combination of a small missing-carton ratio (an ordinary carton that turned up later), a few
rejected scans and a one-off deviation. Typical false negatives are subtle delays and scan bursts whose
feature values stay inside the normal range.

## 5. Threshold sensitivity

`threshold_sensitivity_<kind>.csv` and `threshold_<kind>.png` show precision, recall and F1 over all
validation thresholds. Lowering the shipment threshold to about 0.41 raises validation recall to 0.84, but
precision drops to 0.25. The chosen threshold (maximum F1) is a trade-off. A regulator who prefers fewer
missed cases could choose a lower threshold in a future policy, and must accept more false alarms.

## 6. Behaviour on the real development data (not labelled – observation only)

The active models were applied to the **real** records of the development environment on 1 Dec 2026:

* **7 completed truck deliveries** (SHP-09, 14, 15, 18, 19, 21, 22): all **assessed** (evidence coverage
  0.67), all **within the normal range** (scores 0.325–0.444 against a threshold of 0.496). Every
  explanation pointed out that the simulated travel time was **about half the planned time** (ratio
  0.50–0.80, while the training range was 0.90–1.42). In the app's simulator the trucks can be
  fast-forwarded, so the synthetic timing assumption does not match the development data. This is a
  **domain shift**, and it is documented as a limitation. SHP-15 also had a rejected-scan ratio of 0.37
  and a route-deviation rule flag, and it received the highest score (0.444), still below the threshold.
* **Pharmacy ORG-P01's dispensing week**: score **0.536 ≥ 0.491 → review recommended**. Reasons: units in
  the last 7 days were 4.3 × the pharmacy's previous weekly mean (training range 0–2.66), and there was one
  refused dispensing attempt. This comes from the Stage 7 tests, which dispensed several times in a short
  period. One finding was created for human review. Nothing was suspended, blocked or reported anywhere.

## 7. Reproduce

```powershell
scripts\ml-generate.ps1           # dataset + validation + EDA
scripts\ml-train.ps1              # train + evaluate (new versions, not active)
scripts\ml-train.ps1 -Activate    # … and activate them
```

The same seed gives the same dataset. Isolation Forest uses `random_state=42`, so a re-run on the same
machine and library versions gives the same scores (up to floating-point rounding across platforms). The
dependency versions are recorded in every `meta.json`.

## 8. Limitations

* Synthetic scenarios, synthetic "truth". The results measure detection of the author's scenarios only.
* Small test counts per scenario (2–13), so percentages move a lot when a single observation changes.
* One threshold per model (maximum validation F1). The threshold is not calibrated to real costs of
  missed cases or false alarms.
* The explanation is a local sensitivity approximation, not an exact attribution.
* Domain shift between synthetic timings and the development simulator (§6).
* An earlier training run (`full-s20261201-20261201-050101`) used a planned speed of 50 km/h, which did not
  match the app's 40 km/h. That run is **superseded**: it was found, fixed, regenerated and retrained.
  Its models are kept in the store as older versions and are not active.
