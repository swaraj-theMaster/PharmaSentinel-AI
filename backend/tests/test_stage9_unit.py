"""Stage 9 unit tests – real algorithms on small isolated data (no emulator): synthetic dataset generation,
feature engineering, Isolation Forest training / registry / inference, NetworkX graph rules, Tesseract OCR,
compliance scoring. Models are written to a temporary folder (tests/conftest.py)."""

from __future__ import annotations

import io
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from analytics import compliance as CP
from analytics import graph as G
from ml import checks, config as C, features as F, inference, registry as R, sensor_summary as SS
from ml.generator import generate

UTC = timezone.utc


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    d = tmp_path_factory.mktemp("ds") / "small"
    generate("small", 11, d)
    return d


# ------------------------------------------------------------------ dataset generation (Module B–D)
def test_generation_is_reproducible(tmp_path, small):
    generate("small", 11, tmp_path / "again")
    for name in ("features_shipment", "features_order", "labels_order", "cartons", "sensor_readings"):
        assert (small / f"{name}.csv").read_bytes() == (tmp_path / "again" / f"{name}.csv").read_bytes()
    other = tmp_path / "other"
    generate("small", 12, other)
    assert (small / "features_order.csv").read_bytes() != (other / "features_order.csv").read_bytes()


def test_dataset_validation_relationships_conservation_privacy(small):
    v = checks.validate(small)
    failed = [c for c in v["checks"] if not c["passed"]]
    assert v["passed"], failed
    m = json.loads((small / "manifest.json").read_text())
    assert m["seed"] == 11 and m["files"]["features_shipment"]["sha256"]
    assert "hash" not in json.dumps([m["files"][k]["columns"] for k in m["files"]]).lower().replace("sha256", "")


def test_ground_truth_kept_separate_from_features(small):
    for kind in C.KINDS:
        f = pd.read_csv(small / f"features_{kind}.csv")
        assert not ({"is_anomaly", "scenario", "subtle", "observable"} & set(f.columns))
        assert [c for c in f.columns if c not in ("obs_id", "group", "at")] == F.FEATURES[kind]
        lab = pd.read_csv(small / f"labels_{kind}.csv")
        # Stage 10 (generator synth-gen-1.1): order labels add "observable" (is the burst visible from earlier
        # orders?) – still a LABEL file column, never a feature (checked above).
        extra = {"observable"} if kind == "order" else set()
        assert set(lab.columns) == {"obs_id", "is_anomaly", "scenario", "subtle"} | extra


def test_configurable_sizes():
    assert C.SIZES["small"]["journeys"] < C.SIZES["medium"]["journeys"] < C.SIZES["full"]["journeys"] == 3000
    assert C.SIZES["full"]["journeys"] * C.READINGS_PER_JOURNEY == 150_000


# ------------------------------------------------------------------ features (Module E/F)
def test_sensor_summary_episodes_follow_the_existing_three_reading_rule():
    lim = {"minTempC": 2, "maxTempC": 8, "minHumidityPct": 30, "maxHumidityPct": 65}
    s = SS.empty(lim, 5.0)
    for t in (5, 9, 9, 5, 9, 9, 9, 9, 5):            # runs of 2 and 4 out-of-range readings
        SS.add_reading(s, t, 50)
    assert (s["tempOut"], s["tempMaxRun"], s["tempEpisodes"]) == (6, 4, 1)
    d = SS.derived(s)
    assert d["tempExcursionSec"] == 30.0 and d["observedSec"] == 45.0        # server seconds, not sim minutes
    assert SS.derived(None)["tempOutFraction"] is None                         # missing ≠ 0


def test_feature_extraction_is_deterministic_and_missing_stays_missing():
    x = {"cartons": 4, "missingAtFirstReceipt": 0, "scanAttempts": None, "scanRejected": None,
         "expectedSec": 3600, "actualSec": 3960, "deviationEpisodes": 0, "coldChain": False, "sensor": None}
    a, b = F.compute("shipment", x), F.compute("shipment", dict(x))
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["delay_ratio"] == pytest.approx(1.1)
    assert math.isnan(a["temp_out_fraction"]) and math.isnan(a["rejected_scan_ratio"])
    assert F.coverage("shipment", a) == pytest.approx(3 / 6)


def test_order_features_use_only_earlier_history():
    at = datetime(2026, 5, 1, tzinfo=UTC)
    hist = [(at - timedelta(days=d), 100) for d in (5, 10, 20)] + [(at + timedelta(days=1), 99999)]
    f = F.compute("order", {"units": 300, "items": 1, "buyerType": "pharmacy", "at": at, "history": hist,
                            "buyerOutflow30d": 150})
    assert f["relative_units"] == pytest.approx(3.0)          # the future order is ignored (no leakage)
    assert f["orders_30d"] == 3 and f["days_since_prev"] == pytest.approx(5.0)
    assert f["units_vs_outflow"] == pytest.approx(2.0)


def test_no_identifiers_or_personal_data_among_features():
    for kind, names in F.FEATURES.items():
        for n in names:
            assert not any(w in n for w in ("id", "patient", "prescription", "referral", "name"))


# ------------------------------------------------------------------ model (Module G/H/K)
@pytest.fixture(scope="module")
def trained(small):
    from ml.train import train_all

    return train_all(small, activate=True)


def test_isolation_forest_actually_fitted_and_persisted(trained):
    for kind in C.KINDS:
        s = trained["summary"][kind]
        assert s["activated"] is True
        m = R.meta_of(kind, s["version"])
        assert m["algorithm"] == "sklearn.ensemble.IsolationForest" and m["params"]["n_estimators"] == 200
        assert m["params"]["random_state"] == 42 and m["fitted"]["n_features_in_"] == len(F.FEATURES[kind])
        assert set(m["split"]) == {"train", "validation", "test"} and sum(m["split"].values()) > 0
        assert m["artifactSha256"] and R.validate(kind, s["version"])["valid"]
        t = s["test"]
        assert t["tp"] + t["fn"] == t["positives"] and t["tp"] + t["fp"] + t["tn"] + t["fn"] == t["n"]


def test_grouped_split_has_no_shared_organisations(small):
    from ml.train import split

    f = pd.read_csv(small / "features_order.csv")
    p = split(f)
    groups = {k: set(f.iloc[v].group) for k, v in p.items()}
    assert not (groups["train"] & groups["test"]) and not (groups["validation"] & groups["test"])


def test_metric_calculation_is_correct():
    from ml.train import metrics

    y = np.array([1, 1, 0, 0, 0, 1])
    pred = np.array([1, 0, 0, 1, 0, 1])
    m = metrics(y, pred, np.array([.9, .4, .2, .7, .1, .8]))
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (2, 1, 1, 2)
    assert m["precision"] == pytest.approx(2 / 3, abs=1e-4) and m["recall"] == pytest.approx(2 / 3, abs=1e-4)
    assert m["false_positive_rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert m["roc_auc"] == pytest.approx(8 / 9, abs=1e-4)


def test_tampered_artifact_is_refused(trained):
    kind = "order"
    v = trained["summary"][kind]["version"]
    path = C.MODELS_DIR / kind / v / "model.joblib"
    good = path.read_bytes()
    try:
        path.write_bytes(good + b"x")
        assert not R.validate(kind, v)["valid"]
        with pytest.raises(R.ModelError):
            R.activate(kind, v)
    finally:
        path.write_bytes(good)
    assert R.validate(kind, v)["valid"]


def test_model_backup_is_verified_and_keeps_the_previous_good_copy(trained):
    first = R.backup()
    assert first["ok"] and first["copied"] >= len(C.KINDS)
    root = C.MODELS_DIR.parent / "model-backups"
    v = trained["summary"]["shipment"]["version"]
    copy = root / "latest" / "shipment" / v / "model.joblib"
    assert R.sha256(copy) == R.meta_of("shipment", v)["artifactSha256"]
    assert (root / "latest" / "registry.json").exists()
    path = C.MODELS_DIR / "shipment" / v / "model.joblib"
    good = path.read_bytes()
    try:
        path.write_bytes(good + b"x")                         # a changed model file is never backed up
        bad = R.backup()
        assert not bad["ok"] and any("shipment" in p for p in bad["problems"])
        assert R.sha256(copy) == R.meta_of("shipment", v)["artifactSha256"], "previous good copy untouched"
    finally:
        path.write_bytes(good)
    assert R.backup()["ok"] and (root / "previous").exists()


def test_inference_scores_unseen_data_with_explanation(trained, small):
    f = pd.read_csv(small / "features_shipment.csv")
    lab = pd.read_csv(small / "labels_shipment.csv").set_index("obs_id")
    loaded = R.load_active("shipment")
    row_bad = f[f.obs_id.isin(lab[lab.is_anomaly == 1].index)].iloc[0]
    x = {"cartons": 5, "missingAtFirstReceipt": 0, "scanAttempts": 10, "scanRejected": 0, "expectedSec": 3600,
         "actualSec": 3700, "deviationEpisodes": 0, "coldChain": False,
         "sensor": SS.add_reading(SS.empty({"minTempC": 15, "maxTempC": 25, "minHumidityPct": 30,
                                            "maxHumidityPct": 60}, 5), 20, 45)}
    normal = inference.assess("shipment", x, loaded)
    assert normal["status"] == "assessed" and isinstance(normal["score"], float)
    assert normal["threshold"] == pytest.approx(loaded[2]["threshold"], abs=1e-4)
    extreme = {**x, "actualSec": 3600 * 6, "deviationEpisodes": 9, "scanRejected": 9, "missingAtFirstReceipt": 4}
    bad = inference.assess("shipment", extreme, loaded)
    assert bad["score"] > normal["score"]
    assert bad["explanation"][0]["sensitivity"] >= bad["explanation"][-1]["sensitivity"]
    assert "probability" not in bad["message"].lower() or "not" in bad["message"].lower()
    assert row_bad is not None
    # every reason states the direction that matches the value and the training range
    for a in (normal, bad, inference.assess("shipment", {**x, "scanRejected": 2, "actualSec": 1900}, loaded)):
        by_def = {e["definition"]: e for e in a["explanation"]}
        for r in a["reasons"]:
            e = by_def[r.split(" is ")[0]]
            if " above the usual" in r:
                assert e["value"] > e["referenceHigh"], r
            elif " below the usual" in r:
                assert e["value"] < e["referenceLow"], r
            else:
                assert "inside the usual training range" in r and e["referenceLow"] <= e["value"] <= e["referenceHigh"]


def test_insufficient_data_returns_no_score(trained):
    r = inference.assess("shipment", {"cartons": 3, "missingAtFirstReceipt": None, "sensor": None}, R.load_active("shipment"))
    assert r["status"] == "insufficient_data" and r["score"] is None and r["message"] == inference.INSUFFICIENT


# ------------------------------------------------------------------ graph (Module L/M)
def test_research_graph_findings_and_legitimate_hub():
    g, truth = G.research_graph()
    res = G.analyse(g, "research")
    kinds = {(f["kind"], tuple(f["nodes"])) for f in res["findings"]}
    assert ("unauthorized_transfer", ("RW2", "RP6")) in kinds
    cyc = [f for f in res["findings"] if f["kind"] == "circular_flow"]
    assert len(cyc) == 1 and set(cyc[0]["nodes"]) == {"RD2", "RP5", "RD3"} and cyc[0]["refs"]
    assert not any("RD1" in f["nodes"] for f in res["findings"]), "legitimate hub is never accused"
    assert any(n["kind"] == "legitimate_return" for n in res["notes"])
    assert res["metrics"]["RD1"]["degreeCentrality"] == max(m["degreeCentrality"] for m in res["metrics"].values())


def test_graph_construction_and_known_centrality():
    orgs = [{"id": x, "type": t} for x, t in (("M", "manufacturer"), ("W", "warehouse"), ("D", "distributor"),
                                               ("P", "pharmacy"))]
    links = [{"id": "1", "seller": "M", "buyer": "W"}, {"id": "2", "seller": "W", "buyer": "D"},
             {"id": "3", "seller": "D", "buyer": "P"}]
    tr = [{"ref": "S1", "seller": "M", "buyer": "W", "units": 100}, {"ref": "S2", "seller": "W", "buyer": "D", "units": 60},
          {"ref": "S3", "seller": "D", "buyer": "P", "units": 10}]
    g = G.build(orgs, links, tr)
    assert isinstance(g, nx.MultiDiGraph) and g.number_of_edges() == 6
    res = G.analyse(g)
    assert res["findings"] == [] and res["counts"]["observedEdges"] == 3
    assert res["metrics"]["W"]["betweenness"] == pytest.approx(nx.betweenness_centrality(G.observed(g))["W"], abs=1e-4)
    assert res["metrics"]["W"]["betweenness"] == pytest.approx(2 / 6, abs=1e-4)      # path graph M→W→D→P
    assert res["metrics"]["M"]["unitsOut"] == 100 and res["metrics"]["P"]["inDegree"] == 1


# ------------------------------------------------------------------ OCR (Module O–R)
def _spec(**kw):
    from seed.documents import SampleSpec

    base = dict(key="t-ocr", type_code="gmp_certificate", number="DEMO-GMP-0777", holder="Unit Test Labs (demo)",
                holder_ref="ORG-X", issued=datetime(2026, 1, 10, tzinfo=UTC), expires=datetime(2029, 1, 9, tzinfo=UTC))
    base.update(kw)
    return SampleSpec(**base)


def _assess(spec, data=None, declared=None, registry=None):
    from ocr import assess as OA, engine as E, fields as FD
    from seed.documents import render

    data = data or render(spec)[0]
    o = E.run(data)
    f = FD.extract(o)
    reg = registry if registry is not None else {"DEMO-GMP-0777": {"id": "REG-T", "referenceNumber": "DEMO-GMP-0777",
                                                                   "holderName": "Unit Test Labs (demo)",
                                                                   "typeCode": "gmp_certificate",
                                                                   "issuedAt": datetime(2026, 1, 10, tzinfo=UTC),
                                                                   "expiresAt": datetime(2029, 1, 9, tzinfo=UTC),
                                                                   "registryStatus": "listed"}}
    dec = declared or {"number": "DEMO-GMP-0777", "expiresAt": datetime(2029, 1, 9, tzinfo=UTC),
                       "typeCode": "gmp_certificate"}
    return o, f, OA.assess(f, o, dec, reg.get, date(2026, 12, 1))


ocr_ready = pytest.mark.skipif(not __import__("ocr.engine", fromlist=["x"]).TESSERACT.exists(),
                               reason="Tesseract is not installed in tools/tesseract")


@ocr_ready
def test_ocr_reads_actual_text_and_matches_registry_pdf_and_png():
    o, f, a = _assess(_spec())
    assert "Good Manufacturing Practice" in o["text"] and o["pages"] == 1
    assert f["referenceNumber"]["normalized"] == "DEMO-GMP-0777" and f["expiryDate"]["normalized"] == "2029-01-09"
    assert a["outcome"] == "synthetic_registry_match" and a["officialVerification"] is False
    o2, f2, a2 = _assess(_spec(fmt="png"))
    assert a2["outcome"] == "synthetic_registry_match"


@ocr_ready
def test_ocr_assessment_ignores_the_registry_answer_fields():
    """groundTruth / expectedOutcome in a registry entry are evaluation answers – the assessment must not use
    them (a misleading 'match' answer cannot turn a holder mismatch into a match)."""
    spec = _spec(holder="Different Holder Pvt (demo)")
    reg = {"DEMO-GMP-0777": {"id": "REG-T", "referenceNumber": "DEMO-GMP-0777", "holderName": "Unit Test Labs (demo)",
                             "typeCode": "gmp_certificate", "issuedAt": datetime(2026, 1, 10, tzinfo=UTC),
                             "expiresAt": datetime(2029, 1, 9, tzinfo=UTC), "registryStatus": "listed",
                             "expectedOutcome": "match", "groundTruth": {"holderName": "Different Holder Pvt (demo)"}}}
    _o, _f, a = _assess(spec, registry=reg)
    assert a["outcome"] == "registry_mismatch" and a["officialVerification"] is False
    import inspect

    from app import intel
    src = inspect.getsource(intel._registry_lookup)
    assert "groundTruth" not in src.split("#")[0] and "expectedOutcome" not in src.split("#")[0]


@ocr_ready
def test_ocr_wrong_number_wrong_expiry_expired_missing():
    _, _, a = _assess(_spec(number="DEMO-GMP-0778"))
    assert a["outcome"] == "unknown_reference"                 # never corrected towards DEMO-GMP-0777
    _, _, a = _assess(_spec(expires=datetime(2030, 1, 9, tzinfo=UTC)))
    assert a["outcome"] == "registry_mismatch"
    exp = {"DEMO-GMP-0777": {"id": "R", "referenceNumber": "DEMO-GMP-0777", "holderName": "Unit Test Labs (demo)",
                             "typeCode": "gmp_certificate", "issuedAt": datetime(2021, 1, 1, tzinfo=UTC),
                             "expiresAt": datetime(2024, 1, 1, tzinfo=UTC), "registryStatus": "expired"}}
    _, _, a = _assess(_spec(issued=datetime(2021, 1, 1, tzinfo=UTC), expires=datetime(2024, 1, 1, tzinfo=UTC)),
                      declared={"number": "DEMO-GMP-0777", "expiresAt": datetime(2024, 1, 1, tzinfo=UTC),
                                "typeCode": "gmp_certificate"}, registry=exp)
    assert a["outcome"] == "expired_document"
    _, _, a = _assess(_spec(variant="missing_field"))
    assert a["outcome"] == "missing_required_field"


@ocr_ready
def test_ocr_unreadable_is_review_not_fraud_and_blur_is_preprocessed():
    from PIL import Image, ImageFilter
    from seed.documents import render_png

    s = _spec(fmt="png")
    img = Image.open(io.BytesIO(render_png(s))).filter(ImageFilter.GaussianBlur(9))
    b = io.BytesIO()
    img.save(b, "PNG")
    _, _, a = _assess(s, data=b.getvalue())
    assert a["outcome"] in ("unreadable_document", "missing_required_field", "insufficient_ocr_confidence")
    assert a["reviewRequired"] and "fraud" not in a["label"].lower().replace("not a fraud", "")
    img = Image.open(io.BytesIO(render_png(s))).filter(ImageFilter.GaussianBlur(2.0))
    b = io.BytesIO()
    img.save(b, "PNG")
    o, _, a = _assess(s, data=b.getvalue())
    assert any("unsharp" in st for st in o["steps"][0]) and a["outcome"] == "synthetic_registry_match"


def test_ocr_refuses_non_documents_by_content():
    from ocr import engine as E

    with pytest.raises(E.OcrError) as e:
        E.load_pages(b"MZ\x90\x00 not a pdf even if named .pdf")
    assert e.value.code == "unsupported_file"


def test_ocr_reference_normalisation_is_conservative():
    from ocr.fields import normalize_reference, parse_date

    assert normalize_reference("demo-gmp-O1O3") == "DEMO-GMP-O103"     # only the O BETWEEN digits changes
    assert normalize_reference("DEMO-GMP-OX13") == "DEMO-GMP-OX13"     # letters not between digits stay
    assert normalize_reference("DEMO-GMP-01O3") == "DEMO-GMP-0103"     # O between digits → 0
    assert normalize_reference("DEMO-GMP-0103 N)") == "DEMO-GMP-0103"
    assert normalize_reference("(not filled in)") is None
    assert parse_date("14 Jan 2029") == "2029-01-14" and parse_date("14 Jxn 2029") is None


# ------------------------------------------------------------------ compliance (Module V)
def _facts(**over):
    now = datetime(2026, 12, 1, tzinfo=UTC)
    f = {"orgId": "ORG-T", "role": "distributor", "now": now, "requiredDocTypes": ["wholesale_licence"],
         "documents": [{"id": "DOC-1", "typeCode": "wholesale_licence", "status": "approved",
                        "expiresAt": now + timedelta(days=400), "current": True, "ocrOutcome": "synthetic_registry_match"}],
         "cartonsHeld": ["P1", "P2"], "conservationFailures": [], "integrityAlertsOpen": [], "receiptsInPeriod": 2,
         "storageAlerts": [], "delayAlerts": [], "deviceAlerts": [], "journeysAsSender": 3, "journeysAsReceiver": 2,
         "facilitySensors": 1, "ledger": {"confirmed": 20, "pending": 0, "failed": 0, "mismatch": 0, "pendingOld": 0},
         "qualityHolds": [], "roleSpecific": {"graphFindings": [], "outgoing": 3, "incoming": 2, "lateReceipts": []}}
    f.update(over)
    return f


def test_compliance_full_score_and_weighted_formula():
    r = CP.score(_facts())
    assert r["overallScore"] == 100.0 and r["band"] == "higher_demo_compliance" and r["evidenceCoverage"] == 1.0
    f = _facts(storageAlerts=[{"id": "ALT-1", "title": "Temperature excursion"}],
               delayAlerts=[{"id": "ALT-2"}])
    r = CP.score(f)
    ts = next(c for c in r["components"] if c["component"] == "transport_storage")
    assert ts["score"] == 80.0 and len(ts["deductions"]) == 2
    assert r["overallScore"] == pytest.approx(100 - 20 * 20 / 100, abs=0.01)     # 20 % weight × 20 points


def test_compliance_missing_evidence_and_not_applicable_are_not_100():
    r = CP.score(_facts(role="pharmacy", cartonsHeld=[], receiptsInPeriod=0, journeysAsSender=0, journeysAsReceiver=0,
                        facilitySensors=0, roleSpecific={"dispensings": 0, "blockedDispensing": []},
                        ledger={"confirmed": 0, "pending": 0, "failed": 0, "mismatch": 0, "pendingOld": 0},
                        requiredDocTypes=["retail_licence"], documents=[]))
    st = {c["component"]: c["status"] for c in r["components"]}
    assert st["inventory_custody"] == "insufficient_data" and st["transport_storage"] == "not_applicable"
    assert r["reliability"] == "insufficient" and r["overallScore"] is None


def test_compliance_critical_integrity_override_and_pending_is_not_penalised():
    r = CP.score(_facts(integrityAlertsOpen=[{"id": "ALT-9", "entityId": "PKG-9"}]))
    assert r["priorityReview"] and r["priorityFlags"][0]["flag"] == "confirmed_integrity_mismatch"
    r2 = CP.score(_facts(ledger={"confirmed": 20, "pending": 5, "failed": 0, "mismatch": 0, "pendingOld": 5}))
    bi = next(c for c in r2["components"] if c["component"] == "blockchain_integrity")
    assert bi["score"] == 100.0 and any("not tampering" in n for n in bi["notes"])


def test_missing_ocr_engine_gives_a_clear_retryable_error(monkeypatch):
    from ocr import engine as E

    monkeypatch.setattr(E, "TESSERACT", E.REPO / "tools" / "no-such-tesseract" / "tesseract.exe")
    with pytest.raises(E.OcrError) as exc:
        E.tesseract(np.full((40, 40), 255, dtype=np.uint8))
    assert exc.value.code == "ocr_engine_missing" and "ocr-setup.ps1" in str(exc.value)
