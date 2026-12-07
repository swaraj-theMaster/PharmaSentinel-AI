"""Stage 9 integration – real HTTP + isolated TEST emulators: OCR on actually uploaded fictional files (version
binding, retry safety, access control), ML assessment of a real delivery and of real dispensing activity,
NetworkX graph from the operational records, compliance, findings and their role scope. Models are trained on a
small synthetic dataset into the temporary model folder."""

from __future__ import annotations

import json

import pytest

from app import intel
from ml import config as C
from tests.conftest import DEMO_NOW
from tests.test_api import err
from tests.test_stage7_api import (DIST, M, PHARM, REG, W, _dispense, _idc, confirm, drive_to_arrival,  # noqa: F401
                                   picked_up, scan, sim)

pytestmark = pytest.mark.emulator


@pytest.fixture(scope="module", autouse=True)
def models(tmp_path_factory):
    from ml.generator import generate
    from ml.train import train_all

    d = tmp_path_factory.mktemp("ds9") / "small"
    generate("small", 21, d)
    return train_all(d, activate=True)


def _form(crid, number, expires="2029-01-14", issued="2026-01-15", code="gmp_certificate"):
    return {"typeCode": code, "number": number, "issuingAuthority": "Academic GMP Inspection Office (fictional)",
            "issuedOn": issued, "expiresOn": expires, "clientRequestId": crid}


def _upload(api, spec, form, replace=None):
    from seed.documents import render

    data, mime = render(spec)
    path = f"/documents/{replace}/replace" if replace else "/documents"
    r = api.post(path, M, data=form, files={"file": (f"{spec.key}.{'png' if mime == 'image/png' else 'pdf'}", data,
                                                     mime)})
    assert r.status_code == 201, r.text
    return r.json()["document"]


def test_ocr_after_upload_version_binding_retry_and_access(sim):
    api, _engine, _ft, db = sim
    from seed.documents import upload_sample_specs

    specs = {s.key: s for s in upload_sample_specs()}
    doc = _upload(api, specs["manufacturer-gmp-valid"], _form("u9-1", "DEMO-GMP-0103"))
    jid = intel.queue_ocr(doc["id"])
    job = db.get("ocr_assessments", jid)
    assert job["state"] == "waiting" and job["documentVersion"] == 1 and job["fileSha256"] == doc["sha256"]
    res = intel.run_ocr(jid)
    assert res["state"] == "completed", res.get("message")
    assert res["fields"]["referenceNumber"]["normalized"] == "DEMO-GMP-0103"
    assert res["assessment"]["outcome"] == "synthetic_registry_match"
    assert res["assessment"]["label"] == "Matched against the synthetic academic registry."
    assert "Good Manufacturing Practice" in res["textExcerpt"]
    # idempotent: the same file version is never processed twice
    assert intel.queue_ocr(doc["id"]) == jid
    again = intel.run_ocr(jid)
    assert again["completedAt"] == res["completedAt"] and again["attempts"] == 1
    # owner + regulator can read; another organisation cannot
    assert api.get(f"/intel/ocr/{jid}", M).status_code == 200
    assert api.get(f"/intel/ocr/{jid}", REG).status_code == 200
    err(api.get(f"/intel/ocr/{jid}", DIST), 403, "forbidden")
    err(api.post(f"/intel/ocr/{doc['id']}/retry", DIST), 403, "forbidden")
    # a replacement with a WRONG printed reference number gets its own assessment (v2), never v1's result
    from dataclasses import replace

    wrong = replace(specs["manufacturer-gmp-valid"], key="wrong-number", number="DEMO-GMP-0193")
    doc2 = _upload(api, wrong, _form("u9-2", "DEMO-GMP-0103"), replace=doc["id"])
    status_before = db.get("documents", doc2["id"])["status"]
    jid2 = intel.queue_ocr(doc2["id"])
    assert jid2 != jid and db.get("ocr_assessments", jid2)["documentVersion"] == 2
    r2 = intel.run_ocr(jid2)
    assert r2["assessment"]["outcome"] in ("unknown_reference", "registry_mismatch")
    assert db.get("ocr_assessments", jid)["assessment"]["outcome"] == "synthetic_registry_match", "old result untouched"
    f = [x for x in api.get("/intel/findings?kind=ocr_registry", REG).json()["items"] if x["entityId"] == doc2["id"]]
    assert len(f) == 1 and "not a CDSCO" in f[0]["explanation"]
    assert api.get(f"/intel/findings/{f[0]['id']}", M).status_code == 200            # own organisation
    err(api.get(f"/intel/findings/{f[0]['id']}", DIST), 403, "forbidden")
    # authorised retry of the same file version re-processes once, without duplicating the finding
    assert api.post(f"/intel/ocr/{doc2['id']}/retry", M).json()["jobId"] == jid2
    intel.run_ocr(jid2)
    assert len([x for x in api.get("/intel/findings?kind=ocr_registry", REG).json()["items"]
                if x["entityId"] == doc2["id"]]) == 1
    # OCR never changes the Stage 4 review state machine; the regulator still reviews the document as before
    assert db.get("documents", doc2["id"])["status"] == status_before
    assert api.get(f"/documents/{doc2['id']}", REG).status_code == 200


def test_ml_assessment_of_a_real_delivery_and_dispensing(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    drive_to_arrival(api, engine, ft, who, jid)
    for p in db.get("shipments", sid)["packageIds"]:
        scan(api, DIST, sid, f"QR-{p}")
    assert confirm(api, DIST, sid, "ml-1").status_code == 200
    dev = db.get("iot_devices", f"DEV-{jid}")
    assert dev["sensorSummary"]["readings"] > 0, "Stage 9 sensor summary recorded by the simulator"
    a = intel.assess("shipment", sid, "test")
    assert a["status"] in ("assessed", "insufficient_data") and a["modelVersion"].startswith("shipment-if-")
    assert a["features"]["delay_ratio"] is not None and a["features"]["missing_carton_ratio"] == 0.0
    if a["status"] == "assessed":
        assert a["threshold"] is not None and a["explanation"] and isinstance(a["score"], float)
    b = intel.assess("shipment", sid, "test")
    assert b.get("replayed") is True and b["id"] == a["id"], "same observation + model = same assessment"
    assert api.post("/intel/assessments/reassess", REG, json={"kind": "shipment", "entityId": sid}).status_code == 200
    err(api.post("/intel/assessments/reassess", DIST, json={"kind": "shipment", "entityId": sid}), 403, "forbidden")
    items = api.get(f"/intel/assessments?entity={sid}", DIST).json()["items"]
    assert items and items[0]["entityId"] == sid
    assert api.get(f"/intel/assessments?entity={sid}", PHARM).json()["items"] == []
    # pharmacy activity: non-personal statistics only
    idc = _idc(api, "PAT-0001", "REF-0001", "RX-01", "ml-idc")
    pk = "PKG-024"                       # the seeded pharmacy carton used by the Stage 7 dispensing tests
    assert _dispense(api, "ml-d", "PAT-0001", "REF-0001", "RX-01", idc, pk, 5).status_code == 201
    pw = intel.assess("pharmacy_week", "ORG-P01", "test", at=DEMO_NOW)
    txt = json.dumps(pw, default=str)
    assert "PAT-" not in txt and "RX-" not in txt and "REF-" not in txt
    assert pw["features"]["tx_7d"] >= 1


def test_graph_compliance_findings_and_roles(sim):
    api, _e, _ft, db = sim
    res = api.get("/intel/graph?scope=research", REG).json()
    assert {f["kind"] for f in res["findings"]} >= {"unauthorized_transfer", "circular_flow"}
    assert "research" in res["label"].lower()
    op = api.post("/intel/graph/recompute", REG).json()
    assert op["scope"] == "operational" and op["counts"]["nodes"] >= 6 and "ORG-M01" in op["metrics"]
    err(api.get("/intel/graph", DIST), 403, "forbidden")
    # Stage 11: the default policy is 1.1 (same five components and weights); 1.0 stays available to the regulator.
    c = api.post("/intel/compliance/ORG-D01/assess", DIST).json()
    assert c["policyVersion"] == "demo-compliance-1.1" and len(c["components"]) == 5
    c10 = api.post("/intel/compliance/ORG-D01/assess?policy=1.0", REG).json()
    assert c10["policyVersion"] == "demo-compliance-1.0" and len(c10["components"]) == 5
    assert {x["status"] for x in c["components"]} <= {"not_applicable", "insufficient_data", "confirmed_compliant",
                                                       "violations_found"}
    assert abs(sum(x["weightUsed"] for x in c["components"]) - (100 if c["overallScore"] is not None else
                                                                 sum(x["weightUsed"] for x in c["components"]))) < 0.1
    err(api.get("/intel/compliance/ORG-P01", DIST), 403, "forbidden")
    assert api.get("/intel/compliance/ORG-D01", DIST).json()["organizationId"] == "ORG-D01"
    assert api.get("/intel/compliance", REG).json()["items"]
    ov = api.get("/intel/overview", REG).json()
    assert set(ov["models"]) == set(C.KINDS) and ov["models"]["shipment"]["version"].startswith("shipment-if-")
    err(api.get("/intel/overview", M), 403, "forbidden")
    fl = api.get("/intel/findings", REG).json()["items"]
    if fl:
        fid = fl[0]["id"]
        err(api.patch(f"/intel/findings/{fid}", DIST, json={"reviewStatus": "acknowledged"}), 403, "forbidden")
        ok = api.patch(f"/intel/findings/{fid}", REG, json={"reviewStatus": "acknowledged", "note": "seen"}).json()
        assert ok["reviewStatus"] == "acknowledged" and ok["reviewHistory"][-1]["note"] == "seen"
    m = api.get("/intel/models", DIST).json()["models"]["shipment"]
    assert "metrics" not in m and m["features"][0]["definition"]
