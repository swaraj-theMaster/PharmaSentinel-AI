"""Training + evaluation (Stage 9, Modules G + H).

    python -m ml train --dataset <dir> [--activate]

Method (docs/MODEL_EVALUATION.md):
1. features + labels are loaded from SEPARATE files; labels are never model inputs;
2. grouped split by organisation (no organisation appears in two partitions): 60 % train, 20 %
   validation, 20 % test (GroupShuffleSplit, seed 42);
3. pipeline = median imputation (fitted on train) + IsolationForest(n_estimators=200, max_samples="auto",
   random_state=42), fitted on the UNLABELLED training partition (it contains the natural anomaly share –
   unsupervised, not normal-only novelty detection);
4. the decision threshold on the anomaly score is chosen on the validation partition (maximum F1);
5. the test partition is used ONCE for the final metrics; the same test rows are also judged by the
   rule-based baseline.
Anomaly score = −score_samples = the Isolation Forest score of Liu et al. (≈0.5 ordinary, → 1 isolated).
It is NOT a probability of fraud.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.ensemble import IsolationForest  # noqa: E402
from sklearn.impute import SimpleImputer  # noqa: E402
from sklearn.metrics import (average_precision_score, confusion_matrix, precision_recall_curve,  # noqa: E402
                             roc_auc_score, roc_curve)
from sklearn.model_selection import GroupShuffleSplit  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402

from . import config as C  # noqa: E402
from . import features as F  # noqa: E402
from . import registry as R  # noqa: E402


def load_kind(ds: Path, kind: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    f = pd.read_csv(ds / f"features_{kind}.csv")
    lab = pd.read_csv(ds / f"labels_{kind}.csv")
    assert not ({"is_anomaly", "scenario", "subtle"} & set(f.columns)), "labels must not be in the feature file"
    return f, lab


def split(f: pd.DataFrame, seed: int = 42) -> dict[str, np.ndarray]:
    idx = np.arange(len(f))
    g = f["group"].values
    a, test = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=seed).split(idx, groups=g))
    tr, va = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed).split(a, groups=g[a]))
    return {"train": a[tr], "validation": a[va], "test": test}


def metrics(y: np.ndarray, pred: np.ndarray, score: np.ndarray | None = None) -> dict:
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    out = {"n": int(len(y)), "positives": int(y.sum()), "tp": int(tp), "fp": int(fp), "tn": int(tn), "fn": int(fn),
           "accuracy": (tp + tn) / len(y), "precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0,
           "false_positive_rate": fp / (fp + tn) if fp + tn else 0.0,
           "false_negative_rate": fn / (fn + tp) if fn + tp else 0.0}
    if score is not None and 0 < y.sum() < len(y):
        out["roc_auc"] = float(roc_auc_score(y, score))
        out["average_precision"] = float(average_precision_score(y, score))
    return {k: (round(float(v), 4) if isinstance(v, float) else v) for k, v in out.items()}


def choose_threshold(y: np.ndarray, s: np.ndarray) -> tuple[float, pd.DataFrame]:
    cands = np.unique(np.quantile(s, np.linspace(0.70, 0.995, 120)))
    rows = []
    for th in cands:
        m = metrics(y, (s >= th).astype(int))
        rows.append({"threshold": float(th), "precision": m["precision"], "recall": m["recall"], "f1": m["f1"]})
    df = pd.DataFrame(rows)
    best = df.sort_values(["f1", "recall"], ascending=False).iloc[0]
    return float(best.threshold), df


def train_kind(ds: Path, kind: str, out: Path, manifest: dict) -> dict:
    fv = manifest.get("featureVersion", "features-1.0")           # train with the dataset's own feature version
    FEATS = F.FEATURE_SETS[fv][kind]
    f, lab = load_kind(ds, kind)
    lab = lab.set_index("obs_id").loc[f.obs_id].reset_index()
    X = f[FEATS].astype(float).values
    y = lab.is_anomaly.values.astype(int)
    parts = split(f)
    pipe = Pipeline([("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
                     ("iforest", IsolationForest(**C.IFOREST_PARAMS))])
    t0 = time.perf_counter()
    pipe.fit(X[parts["train"]])
    train_s = time.perf_counter() - t0
    score = -pipe.score_samples(X)
    th, sens = choose_threshold(y[parts["validation"]], score[parts["validation"]])
    te = parts["test"]
    t1 = time.perf_counter()
    s_te = -pipe.score_samples(X[te])
    infer_ms = (time.perf_counter() - t1) * 1000
    t2 = time.perf_counter()
    for row in X[te[:50]]:
        pipe.score_samples(row.reshape(1, -1))
    single_ms = (time.perf_counter() - t2) * 1000 / max(1, min(50, len(te)))
    pred = (s_te >= th).astype(int)
    m_test = metrics(y[te], pred, s_te)
    m_val = metrics(y[parts["validation"]], (score[parts["validation"]] >= th).astype(int), score[parts["validation"]])
    # rule baseline on the SAME test rows
    feats = f.iloc[te][FEATS].to_dict("records")
    rule_pred = np.array([1 if F.rule_flags(kind, r) else 0 for r in feats])
    m_rule = metrics(y[te], rule_pred)
    # per scenario (test partition)
    test_lab = lab.iloc[te].assign(if_flag=pred, rule_flag=rule_pred, score=s_te)
    per = (test_lab.groupby("scenario").agg(observations=("obs_id", "count"), iforest_detected=("if_flag", "sum"),
                                            rules_detected=("rule_flag", "sum"), median_score=("score", "median"))
           .reset_index())
    per["iforest_rate"] = (per.iforest_detected / per.observations).round(3)
    per["rules_rate"] = (per.rules_detected / per.observations).round(3)
    per.to_csv(out / f"per_scenario_{kind}.csv", index=False)
    sens.to_csv(out / f"threshold_sensitivity_{kind}.csv", index=False)
    # training reference statistics (for explanations) – training partition only
    Xtr = pd.DataFrame(X[parts["train"]], columns=FEATS)
    ref = {c: {q: (None if np.isnan(v) else round(float(v), 4)) for q, v in
               zip(("p05", "p25", "p50", "p75", "p95"), np.nanquantile(Xtr[c].values, [.05, .25, .5, .75, .95]))
               if True} if Xtr[c].notna().any() else None for c in Xtr.columns}
    # examples of errors
    ex = test_lab.assign(**{c: f.iloc[te][c].values for c in FEATS})
    pd.concat([ex[(ex.if_flag == 1) & (ex.is_anomaly == 0)].nlargest(5, "score"),
               ex[(ex.if_flag == 0) & (ex.is_anomaly == 1)].nsmallest(5, "score")]).to_csv(
        out / f"error_examples_{kind}.csv", index=False)
    _plots(out, kind, y[te], s_te, pred, th, sens, per, m_rule)
    import uuid

    version = f"{kind}-if-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    fitted = pipe.named_steps["iforest"]
    meta = {"modelVersion": version, "algorithm": "sklearn.ensemble.IsolationForest", "kind": kind,
            "params": {k: (v if not isinstance(v, np.generic) else v.item()) for k, v in fitted.get_params().items()},
            "fitted": {"offset_": float(fitted.offset_), "max_samples_": int(fitted.max_samples_),
                       "n_features_in_": int(fitted.n_features_in_)},
            "imputerMedians": dict(zip(FEATS, [None if np.isnan(v) else float(v) for v in
                                                           pipe.named_steps["impute"].statistics_])),
            "threshold": th, "thresholdMethod": "maximum F1 on the validation partition",
            "scoreDefinition": "Isolation Forest anomaly score (Liu et al.) = −score_samples; not a probability",
            "featureVersion": fv,
            "trainingDataset": {"dir": ds.name, "seed": manifest.get("seed"), "mode": manifest.get("mode"),
                                "generatorVersion": manifest.get("generatorVersion"),
                                "featuresSha256": manifest["files"][f"features_{kind}"]["sha256"]},
            "split": {k: int(len(v)) for k, v in parts.items()},
            "splitPositives": {k: int(y[v].sum()) for k, v in parts.items()},
            "splitMethod": "GroupShuffleSplit by organisation, seed 42 (60/20/20)",
            "trainingSeconds": round(train_s, 3), "trainedAt": datetime.now(timezone.utc).isoformat(),
            "reference": ref, "metrics": {"validation": m_val, "test": m_test, "rules_test": m_rule},
            "inference": {"batchMsPerObservation": round(infer_ms / max(1, len(te)), 4),
                          "singleMsPerObservation": round(single_ms, 3)},
            "perScenario": per.to_dict("records"), "evaluationRun": out.name}
    saved = R.save(kind, pipe, meta)
    return {"kind": kind, "version": version, "meta": saved, "perScenario": per.to_dict("records")}


def _plots(out, kind, y, s, pred, th, sens, per, m_rule):
    cm = confusion_matrix(y, pred, labels=[0, 1])
    fig, ax = plt.subplots(figsize=(4, 3.6))
    ax.imshow(cm, cmap="Blues")
    for (i, j), v in np.ndenumerate(cm):
        ax.text(j, i, str(v), ha="center", va="center", fontsize=13)
    ax.set_xticks([0, 1], ["normal", "anomaly"])
    ax.set_yticks([0, 1], ["normal", "anomaly"])
    ax.set_xlabel("predicted")
    ax.set_ylabel("synthetic label")
    ax.set_title(f"Confusion matrix (test) – {kind}")
    fig.tight_layout()
    fig.savefig(out / f"confusion_{kind}.png", dpi=120)
    plt.close(fig)
    if 0 < y.sum() < len(y):
        fpr, tpr, _ = roc_curve(y, s)
        fig, ax = plt.subplots(figsize=(4.2, 4))
        ax.plot(fpr, tpr, color="#0d9488", label=f"Isolation Forest (AUC {roc_auc_score(y, s):.3f})")
        ax.plot([0, 1], [0, 1], "--", color="grey")
        ax.scatter([m_rule["false_positive_rate"]], [m_rule["recall"]], color="#b91c1c", zorder=3,
                   label="rule baseline")
        ax.set_xlabel("false positive rate")
        ax.set_ylabel("true positive rate (recall)")
        ax.legend(fontsize=8)
        ax.set_title(f"ROC (test) – {kind}")
        fig.tight_layout()
        fig.savefig(out / f"roc_{kind}.png", dpi=120)
        plt.close(fig)
        p, r, _ = precision_recall_curve(y, s)
        fig, ax = plt.subplots(figsize=(4.2, 4))
        ax.plot(r, p, color="#0b2a4a", label=f"Isolation Forest (AP {average_precision_score(y, s):.3f})")
        ax.scatter([m_rule["recall"]], [m_rule["precision"]], color="#b91c1c", zorder=3, label="rule baseline")
        ax.axhline(y.mean(), ls="--", color="grey", lw=1, label=f"prevalence {y.mean():.3f}")
        ax.set_xlabel("recall")
        ax.set_ylabel("precision")
        ax.legend(fontsize=8)
        ax.set_title(f"Precision–recall (test) – {kind}")
        fig.tight_layout()
        fig.savefig(out / f"pr_{kind}.png", dpi=120)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(6, 3.6))
    bins = np.linspace(s.min(), s.max(), 40)
    ax.hist(s[y == 0], bins=bins, alpha=0.6, color="#0d9488", label="normal", density=True)
    ax.hist(s[y == 1], bins=bins, alpha=0.6, color="#b91c1c", label="injected anomaly", density=True)
    ax.axvline(th, ls="--", color="k", lw=1, label=f"threshold {th:.3f}")
    ax.set_xlabel("anomaly score")
    ax.legend(fontsize=8)
    ax.set_title(f"Score distribution (test) – {kind}")
    fig.tight_layout()
    fig.savefig(out / f"scores_{kind}.png", dpi=120)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(6, 3.6))
    ax.plot(sens.threshold, sens.precision, label="precision")
    ax.plot(sens.threshold, sens.recall, label="recall")
    ax.plot(sens.threshold, sens.f1, label="F1")
    ax.axvline(th, ls="--", color="k", lw=1)
    ax.set_xlabel("threshold (validation partition)")
    ax.legend(fontsize=8)
    ax.set_title(f"Threshold sensitivity – {kind}")
    fig.tight_layout()
    fig.savefig(out / f"threshold_{kind}.png", dpi=120)
    plt.close(fig)
    pp = per[per.scenario != "normal"]
    if len(pp):
        fig, ax = plt.subplots(figsize=(7, 0.45 * len(pp) + 1.2))
        yy = np.arange(len(pp))
        ax.barh(yy - 0.2, pp.iforest_rate, height=0.4, color="#0d9488", label="Isolation Forest")
        ax.barh(yy + 0.2, pp.rules_rate, height=0.4, color="#b91c1c", label="existing rules")
        ax.set_yticks(yy, [f"{a} (n={n})" for a, n in zip(pp.scenario, pp.observations)], fontsize=8)
        ax.set_xlim(0, 1)
        ax.set_xlabel("share detected (test)")
        ax.legend(fontsize=8)
        ax.set_title(f"Per-scenario detection – {kind}")
        fig.tight_layout()
        fig.savefig(out / f"per_scenario_{kind}.png", dpi=120)
        plt.close(fig)


def train_all(ds: Path, activate: bool = False) -> dict:
    manifest = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    run = C.REPORTS_DIR / f"{ds.name}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    run.mkdir(parents=True, exist_ok=True)
    results = {}
    for kind in C.KINDS:
        r = train_kind(ds, kind, run, manifest)
        v = R.validate(kind, r["version"])
        r["validation"] = v
        if activate and v["valid"]:
            R.activate(kind, r["version"], note=f"trained on {ds.name}")
            r["activated"] = True
        results[kind] = r
    summary = {kind: {"version": r["version"], "split": r["meta"]["split"], "splitPositives": r["meta"]["splitPositives"],
                      "threshold": r["meta"]["threshold"], "test": r["meta"]["metrics"]["test"],
                      "rules_test": r["meta"]["metrics"]["rules_test"], "trainingSeconds": r["meta"]["trainingSeconds"],
                      "inference": r["meta"]["inference"], "activated": r.get("activated", False),
                      "perScenario": r["perScenario"]} for kind, r in results.items()}
    (run / "metrics.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    rows = []
    for kind, s in summary.items():
        for who, m in (("isolation_forest", s["test"]), ("rule_baseline", s["rules_test"])):
            rows.append({"kind": kind, "method": who, **m})
    pd.DataFrame(rows).to_csv(run / "metrics_test.csv", index=False)
    return {"run": str(run), "summary": summary}
