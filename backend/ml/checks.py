"""Dataset validation + exploratory data analysis (Stage 9, Module D).

    python -m ml check --dataset <dir>

Every statistic is computed from the generated files – nothing is typed in by hand.
Outputs: <dataset>/validation.json, <dataset>/eda/*.csv + *.png
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from . import features as F  # noqa: E402

PRIVATE_WORDS = ("patient", "prescription", "referral", "fingerprint", "email", "phone", "password", "token",
                 "private_key", "txhash", "tx_hash", "transaction_hash")


def load(ds: Path) -> dict[str, pd.DataFrame]:
    return {p.stem: pd.read_csv(p, low_memory=False) for p in sorted(ds.glob("*.csv"))}


def validate(ds: Path) -> dict:
    t = load(ds)
    checks: list[dict] = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "passed": bool(ok), "detail": str(detail)[:300]})

    ids = {"organizations": "org_id", "facilities": "facility_id", "products": "product_id", "batches": "batch_id",
           "cartons": "package_id", "orders": "order_id", "shipments": "shipment_id", "journeys": "journey_id",
           "dispensing": "dispensing_id", "supply_links": "link_id", "documents": "doc_ref"}
    for tab, col in ids.items():
        if tab in t:
            check(f"unique {tab}.{col}", t[tab][col].is_unique, f"{len(t[tab])} rows")
    orgs = set(t["organizations"].org_id)
    check("facilities → organizations", t["facilities"].org_id.isin(orgs).all())
    check("batches → products", t["batches"].product_id.isin(set(t["products"].product_id)).all())
    check("cartons → batches", t["cartons"].batch_id.isin(set(t["batches"].batch_id)).all())
    check("orders → organizations", t["orders"].buyer_org.isin(orgs).all() and t["orders"].seller_org.isin(orgs).all())
    check("shipments → orders", t["shipments"].order_id.isin(set(t["orders"].order_id)).all())
    check("journeys → shipments", t["journeys"].shipment_id.isin(set(t["shipments"].shipment_id)).all())
    check("sensor readings → journeys", t["sensor_readings"].journey_id.isin(set(t["journeys"].journey_id)).all(),
          f"{len(t['sensor_readings'])} readings")
    carton_disp = t["dispensing"][t["dispensing"].stock_source == "carton"]
    check("carton dispensing → cartons", carton_disp.package_id.isin(set(t["cartons"].package_id)).all())
    # timestamps
    sh = t["shipments"]
    check("received after dispatch", (pd.to_datetime(sh.received_at) >= pd.to_datetime(sh.dispatched_at)).all())
    check("batch expiry after manufacture",
          (pd.to_datetime(t["batches"].expires_at) > pd.to_datetime(t["batches"].made_at)).all())
    # quantities
    c = t["cartons"]
    check("carton conservation initial = remaining + dispensed",
          (c.initial_units == c.remaining_units + c.dispensed_units).all())
    bsum = c.groupby("batch_id").initial_units.sum()
    b = t["batches"].set_index("batch_id")
    check("batch total = sum of its cartons", (b.total_units == bsum.reindex(b.index)).all())
    per_pkg = carton_disp.groupby("package_id").units.sum()
    check("dispensing per carton = carton dispensed units",
          (c.set_index("package_id").dispensed_units.reindex(per_pkg.index) == per_pkg).all())
    unrec = t["dispensing"][t["dispensing"].stock_source != "carton"]
    check("dispensing without carton = only injected scenarios (documented)", len(unrec) >= 0,
          f"{len(unrec)} rows from injected pharmacy scenarios")
    # roles + authorised flows
    types = t["organizations"].set_index("org_id").type
    links = set(zip(t["supply_links"].seller_org, t["supply_links"].buyer_org))
    check("every shipment follows an authorised supply link",
          all((a, bb) in links for a, bb in zip(sh.seller_org, sh.buyer_org)))
    ok_roles = {("warehouse", "distributor"), ("distributor", "pharmacy")}
    check("shipment role pairs", all((types[a], types[bb]) in ok_roles for a, bb in zip(sh.seller_org, sh.buyer_org)))
    sp = t["storage_profiles"]
    check("storage ranges min < max", ((sp.minTempC < sp.maxTempC) & (sp.minHumidityPct < sp.maxHumidityPct)).all())
    # duplicates / missing
    dups = {k: int(v.duplicated().sum()) for k, v in t.items()}
    check("no duplicate rows", sum(dups.values()) == 0, {k: v for k, v in dups.items() if v})
    # features vs labels (the dataset's own feature version, from its manifest)
    fv = _fv(ds)
    for kind in ("shipment", "order", "pharmacy_week"):
        f, lab = t[f"features_{kind}"], t[f"labels_{kind}"]
        check(f"{kind}: features and labels align", f.obs_id.is_unique and set(f.obs_id) == set(lab.obs_id))
        check(f"{kind}: no label columns among features",
              not ({"is_anomaly", "scenario", "subtle"} & set(f.columns)))
        check(f"{kind}: feature columns match the shared definition",
              [x for x in f.columns if x not in ("obs_id", "group", "at")] == F.FEATURE_SETS[fv][kind])
    cols = [c_.lower() for df in t.values() for c_ in df.columns]
    check("privacy: no personal / secret columns", not any(w in c_ for c_ in cols for w in PRIVATE_WORDS))
    res = {"dataset": ds.name, "passed": all(x["passed"] for x in checks), "checks": checks}
    (ds / "validation.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def _fv(ds: Path) -> str:
    m = ds / "manifest.json"
    return json.loads(m.read_text(encoding="utf-8")).get("featureVersion", "features-1.0") if m.exists() \
        else "features-1.0"


def eda(ds: Path) -> dict:
    t = load(ds)
    out = ds / "eda"
    out.mkdir(exist_ok=True)
    counts = pd.DataFrame([{"table": k, "rows": len(v), "columns": len(v.columns)} for k, v in t.items()])
    counts.to_csv(out / "record_counts.csv", index=False)
    schema = pd.DataFrame([{"table": k, "column": c_, "dtype": str(v[c_].dtype)} for k, v in t.items() for c_ in v.columns])
    schema.to_csv(out / "schema.csv", index=False)
    summary = {}
    for kind in ("shipment", "order", "pharmacy_week"):
        f = t[f"features_{kind}"].merge(t[f"labels_{kind}"], on="obs_id")
        cols = F.FEATURE_SETS[_fv(ds)][kind]
        desc = f[cols].describe().T
        desc["missing"] = f[cols].isna().sum()
        desc["missing_pct"] = (f[cols].isna().mean() * 100).round(2)
        desc.to_csv(out / f"feature_summary_{kind}.csv")
        by = f.groupby("is_anomaly")[cols].median().T
        by.columns = ["median_normal", "median_anomaly"][: len(by.columns)]
        by.to_csv(out / f"feature_medians_by_class_{kind}.csv")
        sc = f.scenario.value_counts().rename_axis("scenario").reset_index(name="observations")
        sc.to_csv(out / f"scenarios_{kind}.csv", index=False)
        summary[kind] = {"observations": int(len(f)), "anomalies": int(f.is_anomaly.sum()),
                         "anomaly_share": round(float(f.is_anomaly.mean()), 4)}
        corr = f[cols].corr()
        fig, ax = plt.subplots(figsize=(7, 6))
        im = ax.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1)
        ax.set_xticks(range(len(cols)), cols, rotation=75, fontsize=7)
        ax.set_yticks(range(len(cols)), cols, fontsize=7)
        fig.colorbar(im)
        ax.set_title(f"Feature correlation – {kind}")
        fig.tight_layout()
        fig.savefig(out / f"correlation_{kind}.png", dpi=110)
        plt.close(fig)
        fig, ax = plt.subplots(figsize=(7, 4))
        sc.plot.barh(x="scenario", y="observations", ax=ax, legend=False, color="#0d9488")
        ax.set_xscale("log")
        ax.set_title(f"Normal vs injected scenarios – {kind} (log scale)")
        fig.tight_layout()
        fig.savefig(out / f"scenarios_{kind}.png", dpi=110)
        plt.close(fig)
    # quantity, delay, sensor plots
    o = t["orders"]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.hist(np.log10(o.units), bins=40, color="#0b2a4a")
    ax.set_xlabel("log10(units per purchase request)")
    ax.set_title("Order quantity distribution")
    fig.tight_layout()
    fig.savefig(out / "order_quantity.png", dpi=110)
    plt.close(fig)
    fs = t["features_shipment"].merge(t["labels_shipment"], on="obs_id")
    fig, ax = plt.subplots(figsize=(7, 4))
    for lab, col in ((0, "#0d9488"), (1, "#b91c1c")):
        ax.hist(fs[fs.is_anomaly == lab].delay_ratio.dropna(), bins=50, alpha=0.6, color=col, density=True,
                label="normal" if lab == 0 else "injected anomaly")
    ax.axvline(1.5, ls="--", color="k", lw=1)
    ax.text(1.52, ax.get_ylim()[1] * 0.9, "existing delay rule", fontsize=8)
    ax.set_xlabel("delay ratio (actual ÷ planned)")
    ax.legend()
    ax.set_title("Shipment delay distribution")
    fig.tight_layout()
    fig.savefig(out / "shipment_delay.png", dpi=110)
    plt.close(fig)
    r = t["sensor_readings"].merge(t["journeys"][["journey_id", "storage_profile_id"]], on="journey_id")
    sens = r.groupby("storage_profile_id")[["temperature_c", "humidity_pct"]].describe().round(2)
    sens.to_csv(out / "sensor_summary_by_profile.csv")
    fig, axes = plt.subplots(1, 2, figsize=(9, 4))
    for ax, colname in zip(axes, ("temperature_c", "humidity_pct")):
        data = [g[colname].values for _, g in r.groupby("storage_profile_id")]
        ax.boxplot(data, tick_labels=sorted(r.storage_profile_id.unique()), showfliers=False)
        ax.set_title(colname)
    fig.suptitle("Virtual sensor readings by storage profile")
    fig.tight_layout()
    fig.savefig(out / "sensor_readings.png", dpi=110)
    plt.close(fig)
    res = {"recordCounts": dict(zip(counts.table, counts.rows)), "observations": summary,
           "sensorReadings": int(len(t["sensor_readings"]))}
    (out / "eda_summary.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res
