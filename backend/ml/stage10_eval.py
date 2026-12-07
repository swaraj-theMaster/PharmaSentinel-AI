"""Stage 10 independent re-evaluation (Module S). docs/ML_STAGE10_IMPROVEMENT_REPORT.md.

The Stage 9 test partition was inspected while designing the new purchase features, so it is NOT reused as a final
test. Instead: a NEW training dataset (generator 1.1, seed 20261210) trains the candidate models and chooses their
thresholds on ITS validation partition; a SEPARATE, never-used evaluation dataset (generator 1.1, seed 20261231)
measures every method once. No method is tuned on the evaluation dataset.

    python -m ml.stage10_eval --eval full-s20261231 --order-model <version> --shipment-model <version>
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from . import features as F
from . import registry as R
from .train import metrics


def _scores(kind: str, version: str, f: pd.DataFrame) -> tuple[np.ndarray, float, str]:
    import joblib

    m = R.meta_of(kind, version)
    pipe = joblib.load(C.MODELS_DIR / kind / version / m["artifact"])
    return -pipe.score_samples(f[m["features"]].astype(float).values), float(m["threshold"]), m["featureVersion"]


def _rule(kind: str, f: pd.DataFrame, burst: bool = False) -> np.ndarray:
    rows = f.drop(columns=[c for c in ("obs_id", "group", "at") if c in f.columns]).to_dict("records")
    clean = [{k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()} for r in rows]
    fn = F.burst_rule if burst else (lambda r: F.rule_flags(kind, r))   # burst=True: the tuned (current) rule
    return np.array([bool(fn(r)) for r in clean])


def _per_scenario(lab: pd.DataFrame, preds: dict[str, np.ndarray]) -> list[dict]:
    out = []
    for scen, idx in lab.groupby("scenario").groups.items():
        row = {"scenario": scen, "observations": int(len(idx))}
        for name, p in preds.items():
            row[name] = round(float(p[lab.index.get_indexer(idx)].mean()), 3)
        out.append(row)
    if "observable" in lab.columns:
        sel = (lab.scenario == "purchase_frequency_burst") & (lab.observable == 1)
        if sel.any():
            row = {"scenario": "purchase_frequency_burst (observable: 2nd+ order of a burst)",
                   "observations": int(sel.sum())}
            for name, p in preds.items():
                row[name] = round(float(p[sel.values].mean()), 3)
            out.append(row)
    return out


def evaluate(eval_ds: str, models: dict[str, dict[str, str]], out_dir: Path) -> dict:
    ds = C.DATASETS_DIR / eval_ds
    manifest = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"evaluationDataset": eval_ds, "generatorVersion": manifest["generatorVersion"],
              "seed": manifest["seed"], "featureVersion": manifest["featureVersion"],
              "createdAt": datetime.now(timezone.utc).isoformat(), "kinds": {}}
    for kind, vers in models.items():
        f = pd.read_csv(ds / f"features_{kind}.csv")
        lab = pd.read_csv(ds / f"labels_{kind}.csv").set_index("obs_id").loc[f.obs_id].reset_index()
        y = lab.is_anomaly.values.astype(int)
        methods, preds, scores = {}, {}, {}
        for name, version in vers.items():
            s, th, fv = _scores(kind, version, f)
            preds[name], scores[name] = s >= th, s
            methods[name] = {"modelVersion": version, "featureVersion": fv, "threshold": round(th, 4)}
        preds["existing_rules"] = _rule(kind, f)
        methods["existing_rules"] = {"rule": "existing deterministic rules (Stage 9 baseline)"}
        if kind == "order":
            o24, o7, rvn = f.orders_24h.values, f.orders_7d.values, f.recent_vs_normal.fillna(0).values
            preds["burst_rule"] = (o24 >= 2) | ((o7 >= 3) & (rvn >= 3))      # round-1 rule, fixed a priori
            methods["burst_rule"] = {"rule": "orders_24h ≥ 2, or orders_7d ≥ 3 with recent_vs_normal ≥ 3 (a priori)"}
            tuned = ((f.orders_24h.values >= 2) & (f.min_gap_hours.fillna(1e9).values <= 1.5) &
                     (f.units_24h_rel.fillna(0).values >= 2))
            preds["burst_rule_tuned"] = tuned
            methods["burst_rule_tuned"] = {"rule": "orders_24h ≥ 2 AND min_gap_hours ≤ 1.5 AND units_24h_rel ≥ 2 "
                                                   "(thresholds chosen on the TRAINING dataset's validation split)"}
            if "new_model" in preds:
                preds["hybrid_new_model_or_burst_rule"] = preds["new_model"] | preds["burst_rule"]
                methods["hybrid_new_model_or_burst_rule"] = {"strategy": "review if the new model OR the burst rule "
                                                                         "flags (separate evidence labels)"}
                preds["hybrid_all"] = preds["new_model"] | preds["burst_rule"] | preds["existing_rules"]
                methods["hybrid_all"] = {"strategy": "new model OR burst rule OR existing rule"}
        results = {}
        for name, p in preds.items():
            results[name] = {**methods[name], **metrics(y, p.astype(int), scores.get(name))}
        per = _per_scenario(lab, preds)
        pd.DataFrame(per).to_csv(out_dir / f"per_scenario_{kind}.csv", index=False)
        pd.DataFrame([{"method": k, **{m: v.get(m) for m in ("precision", "recall", "f1", "false_positive_rate",
                                                              "roc_auc", "average_precision", "tp", "fp", "fn", "tn")}}
                      for k, v in results.items()]).to_csv(out_dir / f"metrics_{kind}.csv", index=False)
        report["kinds"][kind] = {"observations": int(len(y)), "positives": int(y.sum()), "methods": results,
                                 "perScenario": per}
        _plot(kind, lab, preds, scores, y, out_dir)
    (out_dir / "evaluation.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def _plot(kind, lab, preds, scores, y, out_dir: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import precision_recall_curve, roc_curve

    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    for name, s in scores.items():
        fpr, tpr, _ = roc_curve(y, s)
        pr, rc, _ = precision_recall_curve(y, s)
        ax[0].plot(fpr, tpr, label=name)
        ax[1].plot(rc, pr, label=name)
    for name, p in preds.items():
        if name in scores:
            continue
        tp, fp = int((p & (y == 1)).sum()), int((p & (y == 0)).sum())
        fpr, tpr = fp / max(1, (y == 0).sum()), tp / max(1, y.sum())
        ax[0].scatter([fpr], [tpr], marker="x", label=name)
        ax[1].scatter([tpr], [tp / max(1, tp + fp)], marker="x", label=name)
    ax[0].plot([0, 1], [0, 1], "k:", lw=0.7)
    ax[0].set(title=f"{kind}: ROC (independent evaluation data)", xlabel="false-positive rate", ylabel="recall")
    ax[1].set(title=f"{kind}: precision–recall", xlabel="recall", ylabel="precision")
    ax[0].legend(fontsize=7)
    ax[1].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out_dir / f"roc_pr_{kind}.png", dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval", default="full-s20261231")
    ap.add_argument("--order-model", required=True)
    ap.add_argument("--shipment-model", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    reg = R.registry()
    out = Path(a.out) if a.out else C.REPORTS_DIR / f"stage10-independent-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    rep = evaluate(a.eval, {"order": {"stage9_model": reg["order"]["active"], "new_model": a.order_model},
                            "shipment": {"stage9_model": reg["shipment"]["active"], "new_model": a.shipment_model}}, out)
    for kind, k in rep["kinds"].items():
        print(f"== {kind}: {k['observations']} observations, {k['positives']} injected scenarios")
        for name, m in k["methods"].items():
            print(f"  {name:34s} P {m['precision']}  R {m['recall']}  F1 {m['f1']}  FPR {m['false_positive_rate']}  "
                  f"AUC {m.get('roc_auc')}  AP {m.get('average_precision')}")
        for r in k["perScenario"]:
            print("   ", r)
    print("written", out)
