"""Stage 9 configuration: paths, versions and the three observation kinds."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
ML_DIR = BACKEND / "ml"
# trusted, application-controlled artifact store (tests point it to a temporary folder)
MODELS_DIR = Path(os.environ.get("PHARMA_ML_MODELS_DIR") or ML_DIR / "models")
REGISTRY_FILE = MODELS_DIR / "registry.json"         # which version is active per kind
EXPORTS = BACKEND / "exports"
DATASETS_DIR = EXPORTS / "research_datasets"         # large reproducible research data (not operational)
REPORTS_DIR = Path(os.environ.get("PHARMA_ML_REPORTS_DIR") or EXPORTS / "evaluation_reports")
RESEARCH_DIR = REPO / "docs" / "research" / "stage9"  # curated copy of the final evaluation for the report

GENERATOR_VERSION = "synth-gen-1.1"      # Stage 10 default; "synth-gen-1.0" = the Stage 9 algorithm (deterministic)
GENERATOR_VERSIONS = {"synth-gen-1.0": "features-1.0", "synth-gen-1.1": "features-1.1"}
SCHEMA_VERSION = "research-schema-1"
FEATURE_VERSION = "features-1.1"        # Stage 10: + short-window purchase features (order kind only)
FEATURE_VERSIONS = ("features-1.0", "features-1.1")
# 1.1: reason wording distinguishes above / below / inside the training range (1.0 could say "below" for a
# value at the upper edge). Part of the assessment identity, so corrected explanations are new records.
EXPLANATION_VERSION = "explain-1.1"

# Three observation kinds, each with its own Isolation Forest (docs/FEATURE_ENGINEERING.md).
KINDS = ("shipment", "order", "pharmacy_week")
KIND_LABELS = {
    "shipment": "Completed delivery leg (truck journey)",
    "order": "Purchase request",
    "pharmacy_week": "Pharmacy dispensing activity (trailing 7 days)",
}

# Dataset sizes (Module B). "full" = the proposed targets; small/medium for tests and quick runs.
SIZES = {
    "small": dict(orgs=40, products=12, batches=150, days=90, orders=500, journeys=300, dispensing=1200,
                  documents=40),
    "medium": dict(orgs=90, products=20, batches=600, days=150, orders=2000, journeys=1200, dispensing=4500,
                   documents=120),
    "full": dict(orgs=150, products=30, batches=1500, days=180, orders=5000, journeys=3000, dispensing=10000,
                 documents=300),
}
READINGS_PER_JOURNEY = 50          # 3,000 journeys × 50 = 150,000 sensor readings in "full"

# Isolation Forest (initial engineering choices – docs/MODEL_EVALUATION.md)
IFOREST_PARAMS = dict(n_estimators=200, max_samples="auto", contamination="auto", random_state=42, n_jobs=1)
MIN_EVIDENCE_COVERAGE = 0.6        # below this share of available core features: "Insufficient data"
