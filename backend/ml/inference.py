"""Scoring + explanations (Stage 9, Modules I + J). No random numbers anywhere.

``assess(kind, inputs)`` →
* ``insufficient_data`` (no score) when fewer than 60 % of the core features are available,
  with the text "Insufficient data for reliable assessment.";
* otherwise the Isolation Forest anomaly score, the active threshold, the decision
  (``review_recommended`` / ``within_normal_range``) and an explanation:
  - each feature with its value and the training reference range (5th–95th percentile);
  - a LOCAL SENSITIVITY estimate: the observation is re-scored with that one feature set to its
    training median; the score drop shows how much the feature contributed. This is a documented
    approximation – NOT an exact Isolation Forest feature attribution;
  - the existing deterministic rules that would fire (a separate evidence category).
The score is a statistical outlier measure, NOT a probability of fraud.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np

from . import config as C
from . import features as F
from . import registry as R

INSUFFICIENT = "Insufficient data for reliable assessment."


def _fmt(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(float(v), 4)


def assess(kind: str, inputs: dict, model=None) -> dict:
    loaded = model or R.load_active(kind)
    fv = (loaded[2].get("featureVersion") if loaded else None) or C.FEATURE_VERSION   # the MODEL's feature version
    values = F.compute(kind, inputs, fv)
    cov = F.coverage(kind, values)
    rules = F.rule_flags(kind, values)
    context = None
    if kind == "order":   # Stage 10: short-window activity shown to the reviewer as CONTEXT only (no flag, no score)
        full = F.compute(kind, inputs, "features-1.1")
        rules = rules + F.burst_rule(full)          # separate, informational evidence label
        context = {k: _fmt(full[k]) for k in ("orders_1h", "orders_24h", "orders_7d", "min_gap_hours",
                                              "units_24h_rel", "normal_weekly_orders")}
    base = {"kind": kind, "assessedAt": datetime.now(timezone.utc), "featureVersion": fv,
            "explanationVersion": C.EXPLANATION_VERSION,
            "features": {k: _fmt(v) for k, v in values.items()}, "evidenceCoverage": round(cov, 3),
            "missingFeatures": [k for k, v in values.items() if v is None or (isinstance(v, float) and math.isnan(v))],
            "ruleFlags": rules,
            **({"shortWindowContext": context,
                "shortWindowNote": "Informational: recent order activity of this buyer (previous orders only). The "
                                   "short-window rule flag is informational and never creates a finding."}
               if context else {})}
    if loaded is None:
        return {**base, "status": "no_active_model", "message": "No approved model is active for this assessment.",
                "score": None, "threshold": None, "modelVersion": None}
    version, pipe, meta = loaded
    if cov < C.MIN_EVIDENCE_COVERAGE:
        return {**base, "status": "insufficient_data", "message": INSUFFICIENT, "score": None,
                "threshold": meta["threshold"], "modelVersion": version}
    names = meta["features"]
    x = np.array([[values[n] for n in names]], dtype=float)
    score = float(-pipe.score_samples(x)[0])
    th = float(meta["threshold"])
    # local sensitivity: one feature at a time set to the training median
    med = meta["imputerMedians"]
    xs = np.repeat(x, len(names), axis=0)
    for i, n in enumerate(names):
        if med.get(n) is not None:
            xs[i, i] = med[n]
    alt = -pipe.score_samples(xs)
    ref = meta.get("reference") or {}
    expl = []
    for i, n in enumerate(names):
        v = values[n]
        r = ref.get(n) or {}
        missing = v is None or (isinstance(v, float) and math.isnan(v))
        outside = (not missing and r and r.get("p05") is not None and (v < r["p05"] or v > r["p95"]))
        expl.append({"feature": n, "definition": F.DOCS[kind][n][0], "unit": F.DOCS[kind][n][1],
                     "value": None if missing else _fmt(v), "trainingMedian": r.get("p50"),
                     "referenceLow": r.get("p05"), "referenceHigh": r.get("p95"), "outsideReference": bool(outside),
                     "missing": missing, "sensitivity": _fmt(score - alt[i])})
    expl.sort(key=lambda e: (e["sensitivity"] or 0), reverse=True)
    reasons = []
    for e in expl:
        if (e["sensitivity"] or 0) > 0.005 and (e["outsideReference"] or (e["sensitivity"] or 0) > 0.02):
            v, lo, hi = e["value"], e["referenceLow"], e["referenceHigh"]
            if v is not None and hi is not None and v > hi:
                where = f"above the usual training range {lo}–{hi}"
            elif v is not None and lo is not None and v < lo:
                where = f"below the usual training range {lo}–{hi}"
            else:      # inside the 5–95 % range, but far from the typical value in combination with the others
                where = (f"inside the usual training range {lo}–{hi} but different from the typical value "
                         f"{e['trainingMedian']}")
            reasons.append(f"{e['definition']} is {v} – {where} (score drops by {e['sensitivity']} if it were "
                           "typical).")
        if len(reasons) >= 4:
            break
    decision = "review_recommended" if score >= th else "within_normal_range"
    return {**base, "status": "assessed", "modelVersion": version, "score": round(score, 4), "threshold": round(th, 4),
            "decision": decision, "explanation": expl, "reasons": reasons,
            "explanationMethod": "comparison with the training distribution + local sensitivity (one feature at a "
                                 "time replaced by its training median and re-scored); an approximation, not an exact "
                                 "Isolation Forest attribution",
            "message": ("Statistically unusual compared with the training data – recommended for human review. "
                        "This is not evidence of fraud.") if decision == "review_recommended" else
                       "Within the normal range of the training data."}


def batch_research(ds) -> dict:
    """Batch research inference with the ACTIVE models over a dataset's feature files (no labels used)."""
    import pandas as pd

    out = {}
    for kind in C.KINDS:
        loaded = R.load_active(kind)
        if loaded is None:
            out[kind] = "no active model"
            continue
        version, pipe, meta = loaded
        f = pd.read_csv(ds / f"features_{kind}.csv")
        s = -pipe.score_samples(f[meta["features"]].astype(float).values)
        flagged = int((s >= meta["threshold"]).sum())
        res = f[["obs_id"]].assign(score=s.round(4), review_recommended=(s >= meta["threshold"]))
        res.to_csv(ds / f"batch_scores_{kind}.csv", index=False)
        out[kind] = {"model": version, "observations": int(len(f)), "flagged": flagged}
    return out
