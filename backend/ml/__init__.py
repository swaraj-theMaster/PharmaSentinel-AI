"""PharmaSentinel AI – Stage 9 machine learning (Isolation Forest anomaly detection).

Layout (docs/ML_ARCHITECTURE.md):
  config.py          paths, versions, observation kinds
  sensor_summary.py  incremental journey-level sensor summaries (shared by the simulator + generator)
  features.py        THE feature definitions (shared by research datasets and operational inference)
  generator.py       reproducible synthetic research dataset (Faker + NumPy), ground truth kept separate
  checks.py          dataset validation + exploratory data analysis (tables + plots)
  train.py           training, threshold selection, evaluation, rule baseline, plots
  registry.py        model artifacts: save, validate (checksums), activate, keep the previous one
  inference.py       scoring + explanations (no random numbers, insufficient-data handling)
  operational.py     builds feature inputs from the live Firestore records
  __main__.py        command line (python -m ml …)
"""
