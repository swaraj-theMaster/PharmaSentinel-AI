"""Stage 4 over real HTTP + Auth / Firestore / Storage emulators (test ports only)."""

from __future__ import annotations

import hashlib
import threading

import httpx
import pytest

from tests.conftest import Api, LiveServer, _free_port
from tests.test_api import bearer, err, sign_up
from tests.test_stage4_unit import decode_pdf, decode_png, pdf_bytes, png_bytes

pytestmark = pytest.mark.emulator

MFG, WH, DIST, REG = ("manufacturer@demo.example", "warehouse@demo.example", "distributor@demo.example",
                      "regulator@demo.example")


def form(crid="u1", **over):
    f = {"typeCode": "gmp_certificate", "number": "DEMO-GMP-0888", "issuingAuthority": "Academic GMP Office (fictional)",
         "issuedOn": "2026-01-10", "expiresOn": "2029-01-09", "clientRequestId": crid}
    f.update(over)
    return f


def up(api: Api, who, data: bytes, name="gmp.pdf", path="/documents", mime="application/pdf", **over):
    files = {"file": (name, data, mime)}
    if who.startswith("Bearer"):
        return httpx.post(api.base + path, data=form(**over), files=files, headers={"Authorization": who}, timeout=60)
    return api.post(path, who, data=form(**over), files=files)


def storage():
    from seed import loader

    return loader.storage_client()


# ------------------------------------------------------------------ upload, storage, retrieval


def test_upload_stores_the_file_and_consistent_metadata(api: Api, fresh_db):
    data = pdf_bytes("Fictional GMP sample")
    r = up(api, MFG, data, name="../../evil<x>.pdf")
    assert r.status_code == 201, r.text
    d = r.json()["document"]
    assert d["status"] == "submitted" and d["displayStatus"] == "submitted" and not d["verified"]
    assert d["fileName"] == "evilx.pdf" and d["mimeType"] == "application/pdf" and d["sizeBytes"] == len(data)
    assert d["sha256"] == hashlib.sha256(data).hexdigest()
    stored = fresh_db.get("documents", d["id"])
    path = stored["storagePath"]
    assert path.startswith("documents/ORG-M01/") and ".." not in path and "evil" not in path, "server-made path"
    obj = storage().stat(path)
    assert obj is not None and obj.size == len(data) and obj.content_type == "application/pdf"
    assert storage().download(path) == data
    f = api.get(f"/documents/{d['id']}/file", MFG)
    assert f.status_code == 200 and f.content == data and f.headers["content-type"] == "application/pdf"
    assert f.headers["x-content-type-options"] == "nosniff" and "no-store" in f.headers["cache-control"]
    assert "inline" in f.headers["content-disposition"]
    assert "attachment" in api.get(f"/documents/{d['id']}/file?download=true", MFG).headers["content-disposition"]
    assert api.get(f"/documents/{d['id']}/file", REG).content == data
    detail = api.get(f"/documents/{d['id']}", MFG).json()
    assert detail["verification"]["ocr"] == "not_implemented" and detail["canReplace"] and not detail["canReview"]


def test_seeded_documents_have_real_files(api: Api):
    for did, who in (("DOC-01", MFG), ("DOC-03", WH)):
        meta = api.get(f"/documents/{did}", who).json()["document"]
        body = api.get(f"/documents/{did}/file", who).content
        assert hashlib.sha256(body).hexdigest() == meta["sha256"] and meta["hasFile"]
    assert decode_png(png_bytes()) == []  # helper sanity: a blank image has no QR code


def test_bad_uploads_are_refused_and_nothing_is_stored(api: Api, fresh_db):
    before = len(storage().list())
    err(up(api, MFG, b"<html><script>alert(1)</script></html>", name="fake.pdf"), 415, "unsupported_file")
    err(up(api, MFG, b'<svg xmlns="http://www.w3.org/2000/svg"/>', name="x.svg", mime="image/svg+xml"), 415,
        "unsupported_file")
    err(up(api, MFG, b"MZ" + b"\0" * 100, name="tool.exe"), 415, "unsupported_file")
    err(up(api, MFG, b"", name="empty.pdf"), 400, "empty_file")
    err(up(api, MFG, b"%PDF-1.7 broken", name="broken.pdf"), 400, "malformed_file")
    big = pdf_bytes() + b"%" + b"0" * (10 * 1024 * 1024)
    err(up(api, MFG, big, name="big.pdf"), 413, "file_too_large")
    err(up(api, MFG, pdf_bytes(), typeCode="driving_licence"), 400, "validation_failed")
    err(up(api, MFG, pdf_bytes(), issuedOn="2020-01-01", expiresOn="2021-01-01"), 400, "document_expired")
    err(up(api, REG, pdf_bytes()), 403, "forbidden")
    r = httpx.post(api.base + "/documents", data=form(), files={"file": ("a.pdf", pdf_bytes(), "application/pdf")})
    err(r, 401, "unauthenticated")
    assert len(storage().list()) == before
    assert len(fresh_db.all()["documents"]) == 7


def test_documents_are_never_visible_to_other_organisations(api: Api):
    err(api.get("/documents/DOC-01", WH), 404, "not_found")
    err(api.get("/documents/DOC-01/file", WH), 404, "not_found")
    err(api.get("/documents/DOC-01/file", DIST), 404, "not_found")
    err(api.get("/documents/DOC-01/file"), 401, "unauthenticated")
    assert [d["id"] for d in api.get("/documents", WH).json()] == ["DOC-03"]
    err(api.post("/documents/DOC-03/replace", MFG, data=form(crid="x"),
                 files={"file": ("a.pdf", pdf_bytes(), "application/pdf")}), 404, "not_found")


def test_idempotent_upload_and_request_id_conflict(api: Api, fresh_db):
    data = pdf_bytes("idem")
    a = up(api, MFG, data, crid="same")
    b = up(api, MFG, data, crid="same")
    assert a.status_code == 201 and b.status_code == 201 and a.json() == b.json()
    err(up(api, MFG, pdf_bytes("other"), crid="same"), 409, "idempotency_conflict")
    assert len([d for d in fresh_db.all()["documents"] if d["number"] == "DEMO-GMP-0888"]) == 1
    assert len([o for o in storage().list() if o.name.startswith("documents/ORG-M01/") and "seed-" not in o.name]) == 1


def test_parallel_identical_uploads_create_one_document(api: Api, fresh_db):
    data = pdf_bytes("parallel")
    results = []

    def go():
        results.append(up(api, MFG, data, crid="par-1"))

    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert {r.status_code for r in results} == {201}
    assert len({r.json()["document"]["id"] for r in results}) == 1
    assert len([d for d in fresh_db.all()["documents"] if d["number"] == "DEMO-GMP-0888"]) == 1


def test_storage_failure_saves_nothing(api: Api, fresh_db):
    from app.clock import DEMO_NOW, FixedClock
    from app.main import create_app
    from app.storage import StorageError

    class BrokenStorage:
        def upload(self, *a, **k):
            raise StorageError("upload failed: ConnectionError")

        def download(self, *a, **k):
            raise StorageError("download failed: ConnectionError")

    server = LiveServer(create_app(FixedClock(DEMO_NOW), storage=BrokenStorage()), _free_port()).start()
    try:
        broken = Api(server.base)
        err(up(broken, MFG, pdf_bytes()), 503, "storage_unavailable")
        err(broken.get("/documents/DOC-01/file", MFG), 503, "storage_unavailable")
    finally:
        server.stop()
    assert len(fresh_db.all()["documents"]) == 7


def test_metadata_failure_removes_the_uploaded_object_and_checks_find_problems(api: Api, fresh_db):
    from seed import loader

    first = up(api, MFG, pdf_bytes("v2"), path="/documents/DOC-01/replace", crid="r1", number="DEMO-GMP-0101")
    assert first.status_code == 201
    # DOC-01 is already replaced: the object is uploaded, the transaction refuses, the object is removed.
    err(up(api, MFG, pdf_bytes("v3"), path="/documents/DOC-01/replace", crid="r2", number="DEMO-GMP-0101"), 409,
        "document_replaced")
    check = loader.storage_check()
    assert check["ok"] and check["orphans"] == [], check
    # An interrupted upload (object without metadata) is reported and cleaned up.
    storage().upload("documents/ORG-M01/interrupted.pdf", pdf_bytes(), "application/pdf")
    assert loader.storage_check()["orphans"] == ["documents/ORG-M01/interrupted.pdf"]
    assert loader.storage_check(fix=True, min_age_minutes=0)["removedOrphans"] == ["documents/ORG-M01/interrupted.pdf"]
    # A missing file is reported and the API explains it.
    path = fresh_db.get("documents", "DOC-02")["storagePath"]
    storage().delete(path)
    assert "DOC-02" in loader.storage_check()["missing"]
    err(api.get("/documents/DOC-02/file", MFG), 404, "file_missing")
    # A changed file is detected by its checksum.
    storage().upload(fresh_db.get("documents", "DOC-03")["storagePath"], pdf_bytes("tampered"), "application/pdf")
    err(api.get("/documents/DOC-03/file", WH), 500, "file_integrity_error")


# ------------------------------------------------------------------ review


def test_review_workflow_and_unauthorized_reviewers(api: Api, fresh_db):
    err(api.post("/documents/DOC-02/review", MFG, json={"decision": "accept_for_demo", "clientRequestId": "x"}),
        403, "forbidden")
    err(api.post("/documents/expiry-check", WH), 403, "forbidden")
    started = api.post("/documents/DOC-02/start-review", REG).json()
    assert started["status"] == "under_review" and started["displayStatus"] == "under_review"
    r = api.post("/documents/DOC-02/review", REG, json={"decision": "request_correction", "remarks": "Number blank.",
                                                          "clientRequestId": "rv1"})
    assert r.status_code == 200 and r.json()["document"]["displayStatus"] == "correction_requested"
    assert not api.get("/batches/eligibility", MFG).json()["eligible"]
    mine = api.get("/documents/DOC-02", MFG).json()
    assert mine["document"]["reviewRemarks"] == "Number blank." and mine["history"]
    notes = api.get("/notifications", MFG).json()
    assert any("Correction requested" in n["message"] for n in notes)
    alerts = api.get("/alerts", MFG).json()
    assert any(a["entityId"] == "DOC-02" and a["category"] == "certificate" for a in alerts)
    rep = up(api, MFG, pdf_bytes("fixed"), path="/documents/DOC-02/replace", crid="fix", typeCode="manufacturing_licence",
             number="DEMO-MFG-LIC-0101")
    assert rep.status_code == 201 and rep.json()["document"]["version"] == 2
    assert api.get("/batches/eligibility", MFG).json()["eligible"]
    versions = api.get(f"/documents/{rep.json()['document']['id']}", REG).json()["versions"]
    assert [v["displayStatus"] for v in versions] == ["replaced", "submitted"]
    ex = api.post("/documents/expiry-check", REG).json()
    assert ex["expiringSoon"] == ["DOC-06"] and ex["expired"] == []


def test_concurrent_reviews_give_exactly_one_decision(api: Api, fresh_db):
    tok = api.token(REG)
    statuses = []

    def go(i):
        with httpx.Client(timeout=90) as c:
            r = c.post(f"{api.base}/documents/DOC-04/review", headers=bearer(tok),
                       json={"decision": "accept_for_demo" if i % 2 else "reject", "remarks": "Concurrent test.",
                             "clientRequestId": f"cc-{i}"})
            statuses.append((r.status_code, r.json().get("code")))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(s for s, _ in statuses) == [200, 409, 409, 409, 409], statuses
    assert {c for s, c in statuses if s == 409} == {"already_reviewed"}
    events = [e for e in fresh_db.all()["audit_logs"] if e["entityId"] == "DOC-04" and "Review decision" in e["action"]]
    assert len(events) == 1


# ------------------------------------------------------------------ onboarding → approval → dashboard


def test_onboarding_registration_review_and_activation(api: Api, fresh_db):
    tok = sign_up("new.maker@demo.example")
    h = bearer(tok)
    B = "Bearer " + tok
    err(api.post("/users/register", headers=h, json={"displayName": "Boss", "role": "regulator"}), 403, "forbidden")
    reg = api.post("/users/register", headers=h, json={"displayName": "Neha Applicant (demo)", "role": "manufacturer",
                                                       "details": {"organization": "Fictional Demo Labs"}})
    assert reg.status_code == 201 and reg.json()["status"] == "pending"
    uid = reg.json()["uid"]
    # pending: no operational access at all
    err(api.get("/dashboard", headers=h), 403, "account_pending")
    err(api.post("/batches", headers=h, json={"clientRequestId": "b", "productId": "PRD-01"}), 403, "account_pending")
    err(api.get("/documents/DOC-01", headers=h), 404, "not_found")
    err(api.get("/account-applications", headers=h), 403, "account_pending")
    view = api.get("/onboarding", headers=h).json()
    assert view["applicationStatus"] == "draft" and view["registrationDetails"]["organization"] == "Fictional Demo Labs"
    assert [c["typeCode"] for c in view["checklist"] if c["required"]] == ["gmp_certificate", "manufacturing_licence"]
    err(up(api, B, pdf_bytes()), 409, "application_incomplete")  # details first
    err(api.put("/onboarding/profile", headers=h, json={"organizationId": "ORG-M01"}), 400, "validation_failed")
    prof = {"organizationName": "Fictional Demo Labs", "registrationRef": "DEMO-MFG-0888", "stateCode": "MH",
            "city": "Nashik", "facilityName": "Nashik Plant", "capacityCartons": 300}
    view = api.put("/onboarding/profile", headers=h, json=prof).json()
    org = view["organization"]["id"]
    assert org.startswith("ORG-M") and org not in ("ORG-M01", "ORG-M02") and view["organization"]["status"] == "pending"
    err(api.post("/onboarding/submit", headers=h, json={"clientRequestId": "s0"}), 409, "application_incomplete")
    gmp = up(api, B, pdf_bytes("gmp"), crid="g").json()["document"]["id"]
    lic = up(api, B, png_bytes((400, 300)), name="licence.png", mime="image/png", crid="l",
             typeCode="manufacturing_licence", number="DEMO-MFG-LIC-0888").json()["document"]["id"]
    assert api.get(f"/documents/{gmp}/file", headers=h).status_code == 200
    sub = api.post("/onboarding/submit", headers=h, json={"clientRequestId": "s1"})
    assert sub.status_code == 200 and sub.json()["application"]["status"] == "submitted"
    err(up(api, B, pdf_bytes("late"), crid="late"), 409, "application_locked")
    # regulator side
    apps = api.get("/account-applications?status=submitted", REG).json()
    assert [a["uid"] for a in apps] == [uid] and apps[0]["ownerName"] == "Fictional Demo Labs"
    assert any("account application" in n["message"] for n in api.get("/notifications", REG).json())
    detail = api.get(f"/account-applications/{uid}", REG).json()
    assert not detail["canApprove"] and len(detail["approvalBlockers"]) == 2
    err(api.post(f"/account-applications/{uid}/decision", MFG, json={"decision": "approve", "clientRequestId": "x"}),
        403, "forbidden")
    err(api.post(f"/account-applications/{uid}/decision", REG, json={"decision": "approve", "clientRequestId": "a0"}),
        409, "application_incomplete")
    for did in (gmp, lic):
        assert api.post(f"/documents/{did}/review", REG, json={"decision": "accept_for_demo",
                                                                 "clientRequestId": f"acc-{did}"}).status_code == 200
    assert api.get(f"/account-applications/{uid}", REG).json()["canApprove"]
    ok = api.post(f"/account-applications/{uid}/decision", REG, json={"decision": "approve", "clientRequestId": "a1"})
    assert ok.status_code == 200 and ok.json()["user"]["status"] == "active"
    again = api.post(f"/account-applications/{uid}/decision", REG, json={"decision": "approve", "clientRequestId": "a1"})
    assert again.json() == ok.json(), "same request ID → same answer"
    err(api.post(f"/account-applications/{uid}/decision", REG, json={"decision": "reject", "remarks": "late reject",
                                                                     "clientRequestId": "a2"}),
        409, "application_already_decided")
    # the new manufacturer opens the dashboard
    assert api.get("/me", headers=h).json()["status"] == "active"
    dash = api.get("/dashboard", headers=h)
    assert dash.status_code == 200, dash.text
    assert api.get("/batches/eligibility", headers=h).json()["eligible"]
    assert fresh_db.get("organizations", org)["status"] == "active"


# ------------------------------------------------------------------ QR labels end to end


def test_qr_workflow_create_print_decode_and_receive(api: Api, fresh_db):
    batch = {"clientRequestId": "qr-b", "productId": "PRD-01", "batchNumber": "QR-2611-A", "manufacturedOn": "2026-11-28",
             "expiresOn": "2028-11-27", "totalUnits": 300, "cartonUnits": [100, 100, 100]}
    created = api.post("/batches", MFG, json=batch).json()
    bid = created["batch"]["id"]
    sheet = api.get(f"/batches/{bid}/labels", MFG).json()
    assert [lab["qrPayload"] for lab in sheet["labels"]] == [p["qrId"] for p in created["packages"]]
    assert sheet["batchQrPayload"] == bid == created["batch"]["qrPayload"]
    assert decode_png(api.get(f"/batches/{bid}/qr.png", MFG).content) == [bid]
    pdf = api.get(f"/batches/{bid}/labels.pdf", MFG)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    decoded = decode_pdf(pdf.content)
    assert sorted(decoded) == sorted(p["qrId"] for p in created["packages"])
    first = created["packages"][0]
    assert decode_png(api.get(f"/packages/{first['id']}/qr.png", MFG).content) == [first["qrId"]]
    assert decode_pdf(api.get(f"/packages/{first['id']}/label.pdf", MFG).content) == [first["qrId"]]
    assert api.get(f"/batches/{bid}/labels", MFG).json() == sheet, "labels are stable, no new identity"
    err(api.get(f"/batches/{bid}/labels.pdf", WH), 404, "not_found")
    # dispatch and receive using the decoded codes
    d = api.post("/shipments/dispatch", MFG, json={"clientRequestId": "qr-d", "batchId": bid,
                                                   "destinationFacilityId": "FAC-W01",
                                                   "packageIds": [p["id"] for p in created["packages"]]}).json()
    sid = d["shipment"]["id"]
    for code in decoded:
        assert api.post(f"/shipments/{sid}/scans", WH, json={"code": code}).json()["attempt"]["outcome"] == "accepted"
    rc = api.post(f"/shipments/{sid}/receipt", WH, json={"clientRequestId": "qr-r"})
    assert rc.status_code == 200 and rc.json()["creditedUnits"] == 300


def test_browser_cors_allows_stage4_methods(api: Api):
    """Regression: the Flutter web app sends PUT (onboarding) and reads file names."""
    r = httpx.options(api.base + "/onboarding/profile", headers={
        "Origin": "http://localhost:7357", "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200 and "PUT" in r.headers["access-control-allow-methods"]
    f = api.get("/documents/DOC-01/file", MFG, headers={"Origin": "http://localhost:7357"})
    assert "content-disposition" in f.headers["access-control-expose-headers"].lower()
