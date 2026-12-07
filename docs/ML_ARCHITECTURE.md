# ML architecture (Stage 9)

This document describes how PharmaSentinel AI trains and uses the anomaly-detection models. It covers the
code layout, data flow, model store, lifecycle commands and runtime rules. It is an **academic prototype**.
The models are trained only on **synthetic** data. A model flag asks a human to review something; it is
never proof of misconduct and never triggers an automatic action.

Related documents: `SYNTHETIC_DATASET_SPEC.md`, `FEATURE_ENGINEERING.md`, `MODEL_EVALUATION.md`,
`GRAPH_ANALYSIS_SPEC.md`, `OCR_ARCHITECTURE.md`, `COMPLIANCE_SCORING_RULES.md`, `DATA_API_CONTRACTS.md` §16.

## 1. Big picture

```
 research (offline, files only)                         operations (FastAPI server)
 ───────────────────────────────                        ─────────────────────────────────────────────
 ml.generator ──► CSV dataset + labels (separate)        business operation commits (Firestore txn)
      │                                                      │  (delivery confirmed, order created,
 ml.checks  ──► validation.json + EDA charts                │   dispensing recorded, receipt confirmed)
      │                                                      ▼
 ml.train   ──► 3 Isolation Forest pipelines ──►  backend/ml/models/<kind>/<version>/   intel.trigger()
      │         grouped split, validation              model.joblib + meta.json          │ (bounded queue,
      │         threshold, ONE test evaluation          registry.json (active version)   │  1 worker thread)
      ▼                                                       │                           ▼
 exports/evaluation_reports/<run>/  (metrics, plots)          └──── load_active() ──► ml.operational builds
                                                                    (SHA-256 checked)    inputs from Firestore
                                                                                         ml.features (SAME code
                                                                                         as training) ──►
                                                                                         ml.inference.assess()
                                                                                         ──► ml_assessments
                                                                                         ──► surveillance_findings
                                                                                             (+ deduplicated alert)
```

Training happens **only** offline, through the developer scripts. No API endpoint trains, uploads or
replaces a model. The server only loads models from its own trusted store, and only after their checksums
are verified.

## 2. Code layout

| Module | Purpose |
|---|---|
| `backend/ml/config.py` | Kinds, dataset sizes (small / medium / full), Isolation Forest parameters, paths, version strings (`synth-gen-1.0`, `features-1.0`, `explain-1.1`), minimum evidence coverage 0.6 |
| `backend/ml/generator.py` | Synthetic research dataset (Faker + seeded NumPy), anomaly scenario injection, labels kept separately |
| `backend/ml/checks.py` | 39 validation checks + exploratory data analysis (tables, charts) |
| `backend/ml/sensor_summary.py` | Compact per-journey sensor summary, shared by the simulator (Stage 6 engine) and the generator |
| `backend/ml/features.py` | **The single feature definition** used by training AND inference (definitions, units, sources, missing-value policies) + the existing deterministic rules used as the baseline |
| `backend/ml/train.py` | Grouped split, pipeline fitting, threshold selection, evaluation, plots, model saving |
| `backend/ml/registry.py` | Trusted model store: save (never overwrite), validate, activate / roll back, load (checksum-verified, cached), verified backup |
| `backend/ml/inference.py` | `assess(kind, inputs)` – score, threshold decision, explanation, rule flags, "insufficient data" outcome |
| `backend/ml/operational.py` | Builds model inputs from the operational Firestore records (bounded queries) |
| `backend/ml/__main__.py` | Command line: `generate`, `check`, `train`, `models`, `validate`, `activate`, `batch`, `backup` |
| `backend/app/intel.py` | Background worker, idempotent assessments, findings + deduplicated alerts, OCR jobs, graph + compliance snapshots |
| `backend/app/stage9_api.py` | REST endpoints (`/intel/...`) with role scoping |

## 3. Three observation kinds, three models

| Kind | One observation = | Assessed when | Model |
|---|---|---|---|
| `shipment` | a completed truck delivery leg | the first receipt of the shipment is confirmed (warehouse or distributor / pharmacy receipt) | Isolation Forest #1 (12 features) |
| `order` | a purchase request | the order is created | Isolation Forest #2 (7 features) |
| `pharmacy_week` | a pharmacy's trailing 7 days of dispensing activity (non-personal statistics only) | after each dispensing | Isolation Forest #3 (9 features) |

Each kind has its own feature set, its own model, its own validation threshold and its own evaluation.
One model across very different observations would mix scales and meanings.

## 4. Model pipeline and parameters

`sklearn.pipeline.Pipeline([SimpleImputer(strategy="median", keep_empty_features=True), IsolationForest(...)])`

| Parameter | Value | Why |
|---|---|---|
| `n_estimators` | 200 | required by the specification; stable scores |
| `max_samples` | `"auto"` (= min(256, n)) | the original Isolation Forest sub-sampling |
| `contamination` | `"auto"` | NOT used for decisions – the decision threshold is chosen on the validation partition |
| `random_state` | 42 | reproducible |
| `n_jobs` | 1 | predictable on a laptop shared with Besu and the emulators |

The **anomaly score** is `−score_samples(x)`, the score from Liu et al. (2008): higher means more
anomalous, and it usually falls between 0.3 and 0.7. **It is not a probability.** The UI never calls it a
"fraud probability".

The imputer only fills a missing feature so the forest can run. Evidence coverage and the "insufficient
data" rule (§7) decide whether a score is shown at all.

## 5. Model store and lifecycle (trusted local files only)

```
backend/ml/models/
  registry.json                       {"shipment": {"active": "...", "previous": "...", "history": [...]}, ...}
  shipment/shipment-if-20261201-052506-c951/
     model.joblib                      fitted pipeline (joblib)
     meta.json                         version, features, params, split sizes, threshold + method, reference
                                       quantiles (p05/p50/p95 from TRAINING data), imputer medians,
                                       metrics (validation + test + rules), per-scenario results,
                                       artifactSha256, dependency versions, training seconds, dataset id
```

* **Save:** each training run writes a new version folder, created with `exist_ok=False`. Versions are
  never overwritten.
* **Validate** (`ml validate`): the artifact's SHA-256 must equal the value recorded at training. The
  feature schema must equal the current `features.py` definition. A threshold must exist. The model must
  load and produce finite scores.
* **Activate** (`ml activate` or `train --activate`): validation runs first, then `registry.json` is
  replaced atomically (`os.replace`). The previously active version is kept as `previous`, and every
  activation is appended to `history`. Rolling back means activating an older version.
* **Load** (server): only `registry.json`'s active version is loaded from the store. The checksum is
  checked before `joblib.load`, and the loaded model is cached per kind. A changed file is refused
  (`ModelError`), and assessments then report `no_active_model`. **The server never loads a model file
  uploaded by a user.** No endpoint accepts model files.
* **Backup** (`ml backup`, run automatically by `scripts\stop-all.ps1`): every version's checksum is checked,
  the store is copied to `backend/ml/model-backups/latest` (the old copy becomes `previous`), and the
  copy's checksums are checked again. If anything fails, the previous good copy stays untouched.
* `PHARMA_ML_MODELS_DIR` / `PHARMA_ML_REPORTS_DIR` override the folders. The automated tests use temporary
  folders and never touch the development store.

Model files are local artefacts (`.gitignore`: `backend/ml/models/`, `backend/ml/model-backups/`). To
recreate them, run `scripts\ml-generate.ps1` and then `scripts\ml-train.ps1 -Activate`.

Active versions at the end of Stage 9 (run `full-s20261201-20261201-052459`):

| Kind | Version | SHA-256 (artifact) |
|---|---|---|
| shipment | `shipment-if-20261201-052506-c951` | `7534310e35a6aa91b8bfda61cfcbe71bc341e4558191a7cbb8b4f7fd15b9e05f` |
| order | `order-if-20261201-052516-f999` | `12b80d87ae9718b26dbd07967e8ccc3d35dfdf6ee02c5a5cea9922431525a36f` |
| pharmacy_week | `pharmacy_week-if-20261201-052525-9fa4` | `55d513ca97a244668fe9421a49001fae0c528a8e1491b9967ebdc063c64ad646` |

The full `meta.json` of each active model is copied to `docs/research/stage9/models/`.

## 6. Operational inference

1. A business operation commits as before, in its Firestore transaction; Stage 9 adds nothing to that
   transaction. Afterwards `intel.trigger(kind, id)` puts a job in a **bounded in-memory queue**
   (200 entries) served by **one worker thread**. If the queue is full or the worker is stopped, the job is
   skipped and logged, and the regulator can re-run it with **Reassess**. The business operation never
   waits for ML and never fails because of it.
2. `ml.operational` reads the inputs with bounded queries: the shipment with its journey, sensor summary,
   scan events and products; or the order with the buyer's earlier orders and outflow; or the pharmacy's
   dispensing and receipts.
3. `ml.features.compute()` builds the features **with the same code that built the training features**.
4. `ml.inference.assess()` produces the score, the threshold, the decision (`review_recommended` /
   `within_normal_range`), the explanation, the existing rule flags and the evidence coverage.
5. `intel.assess()` stores the result in `ml_assessments` under the ID
   `kind__entity__modelVersion__explanationVersion__featureHash`. The **same observation with the same model
   and explanation logic is never stored twice** (`create()` plus a replay of the stored result).
6. If review is recommended, a `surveillance_findings` record is created with a deterministic ID, plus a
   deduplicated regulator alert (category `ml_anomaly`). A later assessment of the same entity with a
   newer explanation version updates `latestEvidence` / `latestExplanation` on the existing finding, and
   its review status and history are kept.

`PHARMA_INTEL_AUTOSTART=0` disables the worker (the tests use this). `/internal/quiesce` (used by
`stop-all`) stops the worker together with the simulator and the ledger worker.

## 7. "Insufficient data for reliable assessment"

Every kind has **core features** (`features.CORE`). Evidence coverage is the share of core features
actually available. If it is **below 0.6**, the result is
`status = insufficient_data`, `message = "Insufficient data for reliable assessment."` and **no score is
shown**. Example: a shipment without a journey or sensor summary. Missing data is never presented as
normal or as anomalous.

## 8. Explanations (honest approximation)

For each assessed observation, the explanation table lists every feature:

* its value, and the **usual training range**, i.e. the 5th–95th percentile of the training partition;
* `outsideReference` when the value is outside that range;
* **local sensitivity**: the score minus the score obtained when only that feature is replaced by its
  training median. A positive sensitivity means that feature pushes the observation towards "anomalous".

The text reasons (at most 4) mention features with a meaningful sensitivity. Each reason says whether the
value lies **above**, **below** or **inside** the usual range. A value inside the range can still matter
in combination with the others. This is **local sensitivity analysis**, an approximation. It is not an
exact Isolation Forest attribution and not SHAP. The UI shows the method text with every explanation.

Explanation version `explain-1.1` (1 Dec 2026) fixed a wording error found in the Chrome demonstration.
Version 1.0 could describe a value at the upper edge of the range as "below the usual range". The version
is part of the assessment ID, so corrected explanations become new records, and the old record stays
unchanged as history.

## 9. Privacy and security rules (enforced in code and tests)

* **No patient, prescription, referral, identity or biometric fields in any feature.** The pharmacy
  features are counts and units per week only. Tests assert that no `PAT-` / `RX-` / `REF-` identifiers
  appear in assessments or fixtures.
* No organisation names, GSTIN, addresses or free text in features. Organisation IDs are used only to
  split the data by group and are never used as features.
* No blockchain transaction hashes in features. Blockchain integrity enters only through the compliance
  score, using the cached Stage 8 results.
* All calculations happen on the server. The Flutter app only displays the server's results. Mock mode
  shows "Needs the local server" instead of invented numbers.
* Roles: only the regulator sees all findings, model metrics and the reassess / recompute actions. An
  organisation sees only its own assessments, findings, OCR results and compliance score. A driver sees
  only their own OCR results.

## 10. Resource use (measured on this laptop: i5-8365U, 8 logical CPUs, 15.8 GB RAM)

| Item | Value |
|---|---|
| Training (full dataset, per model) | 0.9 s (shipment), 1.7 s (order), 1.4 s (pharmacy week) |
| Model file size | 359 KB / 574 KB / 432 KB (store total 2.7 MB incl. superseded versions) |
| First model load incl. checksum + scikit-learn import | 3.7 s (later loads 0.13–0.16 s; cached in the server) |
| Batch scoring | 3,000 shipments 0.15 s; 3,590 orders 0.12 s; 1,680 pharmacy weeks 0.05 s |
| Single-row scoring | 37–50 ms (dominated by pipeline overhead) |
| Operational reassess via API (Firestore reads + scoring + write) | 160–300 ms warm; 7.2 s for the very first call after a backend start |
| Backend process with models + OCR loaded | ≈ 240 MB working set |

## 11. Stage 10 changes

* **Durable jobs replace the in-memory trigger for model, graph and compliance work.** The business transaction
  itself writes an `assessment_jobs` document, and one worker thread claims it with a lease, retries with backoff
  and recovers abandoned jobs after a crash (`ASSESSMENT_JOB_ARCHITECTURE.md`). The diagram in §1 still applies,
  except that `intel.trigger()` becomes "job written in the same transaction → `jobs` worker". OCR keeps its own
  Stage 9 durable job (bound to the file version).
* **Feature versions.** `features-1.0` (Stage 9) and `features-1.1` (adds seven short-window order features,
  `FEATURE_ENGINEERING.md`). Inference computes the feature set of the **loaded model's** `featureVersion`, so the
  active Stage 9 models keep receiving exactly their training features. The registry refuses unknown versions
  and mismatched feature lists.
* **Generator 1.1** (`SYNTHETIC_DATASET_SPEC.md` §7a) and a cross-process determinism fix.
* **Candidates trained, evaluated twice on independent datasets, not activated** (`ML_STAGE10_IMPROVEMENT_REPORT.md`).
  Active models are unchanged: `shipment-if-20261201-052506-c951`, `order-if-20261201-052516-f999`,
  `pharmacy_week-if-20261201-052525-9fa4`.
* Order assessments add `shortWindowContext` and an informational short-window rule flag. Neither changes the
  model score or creates a finding.
* The regulator sees ML findings in the Stage 10 triage queue and can open an investigation case. A model flag
  still never triggers a hold, suspension or any other automatic action (tested: processing jobs changes no
  carton).
