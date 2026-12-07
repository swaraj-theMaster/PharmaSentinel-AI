"""Stage 10 unit tests (no emulator): canonical geography + offline map asset, geographic attribution and
aggregation (no double counting, rates, no-data vs zero, periods, UNASSIGNED), triage status / correlation,
purchase-burst features (correctness, no future leakage), generator determinism across processes, versioned
features + model compatibility, historical graph authorisation, privacy scrub."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import geo
from app import investigations as INV
from app import surveillance as SV
from ml import features as F

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[2]
NOW = datetime.now(UTC)


# ------------------------------------------------------------------ geography (Modules B / C)
def test_36_states_and_union_territories_and_explicit_normalisation():
    assert len(geo.CODES) == 36 and len(set(geo.CODES)) == 36
    assert sum(1 for c in geo.CODES if geo.KINDS[c] == "state") == 28
    assert sum(1 for c in geo.CODES if geo.KINDS[c] == "union_territory") == 8
    assert geo.normalize("MH") == "MH" and geo.normalize("maharashtra") == "MH" and geo.normalize("IN-KA") == "KA"
    assert geo.normalize("TS") == "TG" and geo.normalize("OR") == "OD" and geo.normalize("Orissa") == "OD"
    assert geo.normalize("Daman & Diu") == "DH" and geo.normalize("DN") == "DH"
    assert geo.normalize("Jammu & Kashmir") == "JK" and geo.normalize("Ladakh") == "LA"
    for bad in (None, "", "NA", "XX", "Atlantis", 42):
        assert geo.normalize(bad) == geo.UNASSIGNED, bad        # never a silent default state


def test_bundled_map_asset_covers_every_region_and_matches_its_manifest():
    maps = ROOT / "frontend" / "assets" / "maps"
    asset, manifest = maps / "india_states.geojson", json.loads((maps / "india_states.manifest.json").read_text())
    assert hashlib.sha256(asset.read_bytes()).hexdigest() == manifest["assetSha256"]
    gj = json.loads(asset.read_text(encoding="utf-8"))
    codes = [f["properties"]["code"] for f in gj["features"]]
    assert sorted(codes) == sorted(geo.CODES)
    for f in gj["features"]:
        assert f["geometry"]["type"] in ("Polygon", "MultiPolygon") and f["geometry"]["coordinates"]
        xs = [p[0] for poly in (f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon"
                                else [f["geometry"]["coordinates"]]) for ring in poly for p in ring]
        assert 67 < min(xs) and max(xs) < 98, f["properties"]["code"]          # longitude inside India's frame
    assert manifest["license"]["name"] == "CC BY 4.0" and manifest["source"]["commit"]
    assert (maps / "ATTRIBUTION.txt").exists()


def _data():
    orgs = [{"id": "O-MH1", "stateCode": "MH"}, {"id": "O-MH2", "stateCode": "MH"}, {"id": "O-KA1", "stateCode": "KA"},
            {"id": "O-X", "stateCode": None}]
    facs = [{"id": "F-MH1", "organizationId": "O-MH1", "stateCode": "MH"},
            {"id": "F-KA1", "organizationId": "O-KA1", "stateCode": "KA"}]
    ships = [{"id": "S1", "sourceFacilityId": "F-MH1", "destinationFacilityId": "F-KA1", "dispatchedAt": NOW}]
    alerts = [{"id": "ALT-1", "category": "storage", "status": "open", "entityType": "shipment", "entityId": "S1",
               "shipmentId": "S1", "raisedAt": NOW - timedelta(days=1), "organizationIds": ["O-MH1", "O-KA1"]},
              {"id": "ALT-2", "category": "delay", "status": "resolved", "shipmentId": "S1", "raisedAt":
                  NOW - timedelta(days=40), "organizationIds": []},
              {"id": "ALT-3", "category": "blockchain_integrity", "status": "open", "raisedAt": NOW,
               "organizationIds": ["O-MH2"], "severity": "high"}]
    findings = [{"id": "F1", "kind": "ml_anomaly", "reviewStatus": "open", "assessedAt": NOW, "organizationIds":
                 ["O-MH1"], "severity": "medium"},
                {"id": "F2", "kind": "ocr_registry", "reviewStatus": "reviewed_no_action", "assessedAt": NOW,
                 "organizationIds": ["O-X"]}]
    return {"organizations": orgs, "facilities": facs, "shipments": ships, "alerts": alerts, "findings": findings,
            "compliance": [], "cases": [], "held": [], "journeys_active": 0, "loadedAt": NOW}


def test_attribution_policy_shipment_two_states_org_records_and_unassigned():
    d = _data()
    m = SV.Maps(d)
    assert SV.attribute("alert", d["alerts"][0], m) == {"MH": ["source"], "KA": ["destination"]}
    assert SV.attribute("finding", d["findings"][1], m) == {geo.UNASSIGNED: ["organization"]}
    assert SV.attribute("alert", {"id": "Z", "driverIds": ["DRV-1"], "stateCode": "NA"}, m) == {
        geo.UNASSIGNED: ["unattributed"]}                                   # driver-only: not put in any state


def test_operational_map_counts_once_nationally_and_distinguishes_no_data_from_zero():
    d = _data()
    t = SV.operational_map("transport", "30d", d)
    rows = {r["code"]: r for r in t["states"]}
    assert rows["MH"]["count"] == 1 and rows["KA"]["count"] == 1            # one shipment alert in both states
    assert t["national"]["distinctRecords"] == 1 and t["national"]["stateAttributions"] == 2
    assert rows["GJ"]["class"] == "no_records" and rows["GJ"]["rate"] is None
    t_all = SV.operational_map("transport", "all", d)
    assert {r["code"]: r for r in t_all["states"]}["MH"]["count"] == 2      # the 40-day-old alert only in "all"
    ml = {r["code"]: r for r in SV.operational_map("ml", "30d", d)["states"]}
    assert ml["MH"]["count"] == 1 and ml["MH"]["rate"] == 50.0 and ml["MH"]["class"] == "moderate"
    assert ml["KA"]["class"] == "observed_zero"                             # organisations observed, 0 findings
    integ = {r["code"]: r for r in SV.operational_map("integrity", "30d", d)["states"]}
    assert integ["MH"]["openIntegrityDiscrepancies"] == 1                   # critical concerns shown separately
    one_org = {"organizations": d["organizations"][2:3], **{k: v for k, v in d.items() if k != "organizations"}}
    f2 = dict(d["findings"][0], organizationIds=["O-KA1"])
    one_org["findings"] = [f2]
    ka = {r["code"]: r for r in SV.operational_map("ml", "30d", one_org)["states"]}["KA"]
    assert ka["class"] == "insufficient_evidence" and ka["rate"] is None and ka["count"] == 1


def test_triage_status_mapping_and_correlation_groups_linked_evidence():
    assert INV.triage_status("alert", {"status": "open"}) == "new"
    assert INV.triage_status("alert", {"status": "investigating", "triage": {"caseIds": ["CASE-0001"]}}) == "escalated"
    assert INV.triage_status("alert", {"status": "resolved", "triage": {"resolution": "no_action"}}) == "reviewed_no_action"
    assert INV.triage_status("finding", {"reviewStatus": "escalated_for_stage10"}) == "escalated"
    d = _data()
    d["findings"].append({"id": "F3", "kind": "compliance_warning", "reviewStatus": "open", "assessedAt": NOW,
                          "organizationIds": ["O-KA1"], "refs": ["ALT-1"], "entityType": "organization",
                          "entityId": "O-KA1"})
    t = SV.triage({"size": 50}, d)
    by = {i["id"]: i for i in t["items"]}
    assert by["ALT-1"]["correlationGroup"] == by["ALT-2"]["correlationGroup"] == by["F3"]["correlationGroup"]
    assert "finding:F3" in by["ALT-1"]["linkedRecords"]
    assert t["correlatedIncidentGroups"] < t["total"]                       # linked records ≠ independent incidents
    assert by["F1"]["aiGenerated"] and not by["ALT-3"]["aiGenerated"]


def test_scrub_removes_personal_and_secret_keys():
    rec = {"id": "X", "patientId": "PAT-1", "nested": {"prescriptionRef": "RX-1", "units": 5}, "privateKey": "0x",
           "rawTx": "0x", "ok": [{"referralId": "R", "a": 1}]}
    assert INV.scrub(rec) == {"id": "X", "nested": {"units": 5}, "ok": [{"a": 1}]}
    txt = INV.scrub({"entityId": "RX-03", "title": "Blocked for PAT-0001, REF-0002", "refs": ["IDC-0001", "SHP-01"],
                     "keep": "PREFIX-1 ARX-2 ALT-07"})
    assert txt == {"entityId": "[withheld]", "title": "Blocked for [withheld], [withheld]",
                   "refs": ["[withheld]", "SHP-01"], "keep": "PREFIX-1 ARX-2 ALT-07"}


# ------------------------------------------------------------------ purchase-burst features (Module R)
def _order(at, units=100, hist=()):
    return F.compute("order", {"units": units, "items": 1, "buyerType": "pharmacy", "at": at, "history": list(hist),
                               "buyerOutflow30d": None}, "features-1.1")


def test_short_window_features_are_correct_and_use_only_earlier_orders():
    at = datetime(2026, 6, 10, 12, tzinfo=UTC)
    hist = [(at - timedelta(days=d), 100) for d in (20, 30, 40, 50, 60)] + \
           [(at - timedelta(minutes=30), 120), (at - timedelta(hours=5), 80), (at + timedelta(minutes=5), 9999)]
    f = _order(at, 100, hist)
    assert f["orders_1h"] == 1 and f["orders_24h"] == 2 and f["orders_7d"] == 2     # future order ignored
    assert f["units_24h_rel"] == pytest.approx((100 + 120 + 80) / 100)              # current INCLUDED
    assert f["min_gap_hours"] == pytest.approx(0.5)
    assert f["normal_weekly_orders"] == pytest.approx(5 / (83 / 7))
    assert f["recent_vs_normal"] == pytest.approx((2 + 1) / (5 / (83 / 7)))
    first = _order(at)
    assert first["orders_24h"] == 0 and math.isnan(first["min_gap_hours"]) and math.isnan(first["units_24h_rel"])
    assert list(F.compute("order", {"units": 1, "at": at, "history": []}, "features-1.0")) == \
        F.FEATURE_SETS["features-1.0"]["order"]                                     # old models keep their columns


def test_burst_rule_is_informational_and_needs_all_three_conditions():
    assert F.burst_rule({"orders_24h": 2, "min_gap_hours": 1.0, "units_24h_rel": 2.5})
    assert not F.burst_rule({"orders_24h": 2, "min_gap_hours": 2.0, "units_24h_rel": 2.5})
    assert not F.burst_rule({"orders_24h": 1, "min_gap_hours": 0.5, "units_24h_rel": 9})
    assert not F.burst_rule({"orders_24h": 2, "min_gap_hours": float("nan"), "units_24h_rel": 3})


def test_generator_is_deterministic_across_python_processes(tmp_path):
    code = ("import sys, json; from pathlib import Path; import ml.generator as G; "
            "r = G.generate('small', 7, Path(sys.argv[1]), version=sys.argv[2]); "
            "print(json.dumps({k: v['sha256'] for k, v in r['files'].items()}, sort_keys=True))")
    for ver in ("synth-gen-1.0", "synth-gen-1.1"):
        outs = []
        for seed in ("1", "4242"):
            env = {**__import__("os").environ, "PYTHONHASHSEED": seed}
            p = subprocess.run([sys.executable, "-c", code, str(tmp_path / f"{ver}-{seed}"), ver], capture_output=True,
                               text=True, env=env, cwd=str(ROOT / "backend"), timeout=600)
            assert p.returncode == 0, p.stderr[-800:]
            outs.append(p.stdout.strip().splitlines()[-1])
        assert outs[0] == outs[1], f"{ver} differs between hash seeds"
    m10 = json.loads((tmp_path / "synth-gen-1.0-1" / "manifest.json").read_text())
    m11 = json.loads((tmp_path / "synth-gen-1.1-1" / "manifest.json").read_text())
    assert m10["featureVersion"] == "features-1.0" and m11["featureVersion"] == "features-1.1"
    assert "observable" in m11["files"]["labels_order"]["columns"]


def test_model_compatibility_and_unknown_feature_versions(tmp_path, monkeypatch):
    from ml import registry as R

    assert set(F.FEATURE_SETS) == {"features-1.0", "features-1.1"}
    assert F.FEATURE_SETS["features-1.0"]["order"] == F.FEATURE_SETS["features-1.1"]["order"][:7]
    assert F.FEATURE_SETS["features-1.0"]["shipment"] == F.FEATURE_SETS["features-1.1"]["shipment"]
    d = tmp_path / "order" / "v-x"
    d.mkdir(parents=True)
    (d / "model.joblib").write_bytes(b"x")
    meta = {"artifact": "model.joblib", "artifactSha256": hashlib.sha256(b"x").hexdigest(), "threshold": 0.5,
            "featureVersion": "features-9.9", "features": ["a"]}
    (d / "meta.json").write_text(json.dumps(meta))
    monkeypatch.setattr(R.C, "MODELS_DIR", tmp_path)
    v = R.validate("order", "v-x")
    assert not v["valid"] and any("unknown feature version" in p for p in v["problems"])


# ------------------------------------------------------------------ historical graph authorisation (Module U)
def test_graph_distinguishes_recorded_unknown_and_unauthorised_history():
    from analytics import graph as G

    orgs = [{"id": i, "type": t} for i, t in (("W", "warehouse"), ("D1", "distributor"), ("D2", "distributor"),
                                              ("D3", "distributor"))]
    links = [{"id": "L1", "seller": "W", "buyer": "D1", "active": False},
             {"id": "L2", "seller": "W", "buyer": "D2", "active": False}]
    tr = [{"ref": "S1", "seller": "W", "buyer": "D1", "units": 10, "authorization": {"linkId": "L1"}},
          {"ref": "S2", "seller": "W", "buyer": "D2", "units": 10},
          {"ref": "S3", "seller": "W", "buyer": "D3", "units": 10}]
    res = G.analyse(G.build(orgs, links, tr))
    notes = {(n["kind"], tuple(n["nodes"])) for n in res["notes"]}
    finds = {(f["kind"], tuple(f["nodes"])) for f in res["findings"]}
    assert ("authorized_at_time", ("W", "D1")) in notes
    assert ("historical_authorization_unknown", ("W", "D2")) in notes
    assert ("unauthorized_transfer", ("W", "D3")) in finds
    assert not any(f[1] in (("W", "D1"), ("W", "D2")) for f in finds), "no accusation from changed links"


def test_job_ids_are_deterministic():
    from app import jobs

    assert jobs.job_id("order", "ORD-07") == "order__ORD-07"
    assert jobs.job_id("pharmacy_week", "ORG-P01@2026-12-01") == "pharmacy_week__ORG-P01@2026-12-01"
