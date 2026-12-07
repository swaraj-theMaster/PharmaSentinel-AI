"""Stage 4 business rules without emulators: file validation, documents, review,
onboarding / account approval and QR labels (MemoryData + fixed clock)."""

from __future__ import annotations

import io
from datetime import timedelta

import pytest

from app import documents as docs
from app import labels as L
from app import onboarding as onb
from app import operations as ops
from app.errors import ApiError
from app.files import safe_display_name, sniff, validate_upload
from tests.conftest import Mem

M, W, DRV, REG, DIST = "USR-M01", "USR-W01", "USR-DRV01", "USR-R01", "USR-D01"
MB = 1024 * 1024


# ------------------------------------------------------------------ sample files


def pdf_bytes(text="Sample") -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, invariant=1)
    c.drawString(72, 720, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def png_bytes(size=(64, 64), fmt="PNG") -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, (200, 220, 240)).save(buf, format=fmt)
    return buf.getvalue()


FILE = {"storagePath": "documents/ORG-M01/test.pdf", "fileName": "gmp.pdf", "mimeType": "application/pdf",
        "sizeBytes": 1234, "sha256": "ab" * 32, "pages": 1}


def fields(**over):
    f = {"typeCode": "gmp_certificate", "number": "DEMO-GMP-0777", "issuingAuthority": "Academic GMP Office (fictional)",
         "issuedOn": "2026-01-10", "expiresOn": "2029-01-09", "clientRequestId": "up-1"}
    f.update(over)
    return f


def upload(mem: Mem, uid: str, replaces=None, file=None, **over) -> dict:
    f = fields(**over)

    def op(ctx):
        meta = docs.validate_metadata(ctx, ctx.actor, f)
        payload = {**{k: f[k] for k in ("typeCode", "number", "issuingAuthority", "issuedOn", "expiresOn")},
                   "sha256": (file or FILE)["sha256"], "sizeBytes": (file or FILE)["sizeBytes"],
                   "fileName": (file or FILE)["fileName"], "replacesDocumentId": replaces,
                   "clientRequestId": f["clientRequestId"]}
        return docs.create_document(ctx, payload, meta, file or FILE, replaces)

    return mem.run(uid, op)


def review(mem: Mem, doc_id, decision, remarks="", crid=None, uid=REG):
    return mem.run(uid, docs.review_document, {"documentId": doc_id, "decision": decision, "remarks": remarks,
                                               "clientRequestId": crid or f"rv-{doc_id}-{decision}"})


# ------------------------------------------------------------------ file validation


def test_valid_pdf_png_jpeg_are_accepted_by_content_not_name():
    v = validate_upload(pdf_bytes(), "my licence.PNG", 10 * MB)  # wrong extension: content decides
    assert v.mime_type == "application/pdf" and v.extension == "pdf" and v.display_name == "my licence.pdf"
    assert v.pages == 1 and len(v.sha256) == 64
    assert validate_upload(png_bytes(), "scan.png", 10 * MB).mime_type == "image/png"
    assert validate_upload(png_bytes(fmt="JPEG"), "photo.jpeg", 10 * MB).mime_type == "image/jpeg"


@pytest.mark.parametrize("data,code", [
    (b"", "empty_file"),
    (b"<!DOCTYPE html><html><script>alert(1)</script></html>", "unsupported_file"),
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "unsupported_file"),
    (b"MZ\x90\x00" + b"\x00" * 200, "unsupported_file"),
    (b"PK\x03\x04" + b"\x00" * 200, "unsupported_file"),
    (b"%PDF-1.7\n this is not really a pdf", "malformed_file"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, "malformed_file"),
    (b"\xff\xd8\xff\xe0" + b"\x00" * 50, "malformed_file"),
])
def test_bad_files_are_rejected(data, code):
    with pytest.raises(ApiError) as e:
        validate_upload(data, "x.pdf", 10 * MB)
    assert e.value.code == code


def test_oversized_file_is_rejected_with_413():
    with pytest.raises(ApiError) as e:
        validate_upload(pdf_bytes() + b"\n%" + b"0" * (2 * MB), "big.pdf", 1 * MB)
    assert e.value.code == "file_too_large" and e.value.status == 413


def test_pdf_with_javascript_and_encrypted_pdf_are_rejected():
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(pdf_bytes())))
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject

    w._root_object[NameObject("/OpenAction")] = DictionaryObject({
        NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("app.alert(1)")})
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ApiError) as e:
        validate_upload(buf.getvalue(), "js.pdf", 10 * MB)
    assert e.value.code == "unsupported_file" and "active content" in e.value.message
    w2 = PdfWriter()
    w2.append(PdfReader(io.BytesIO(pdf_bytes())))
    w2.encrypt("secret")
    buf2 = io.BytesIO()
    w2.write(buf2)
    with pytest.raises(ApiError) as e2:
        validate_upload(buf2.getvalue(), "locked.pdf", 10 * MB)
    assert e2.value.code == "unsupported_file"


def test_display_names_cannot_carry_paths_or_markup():
    assert safe_display_name("../../etc/passwd", "pdf") == "passwd.pdf"
    assert safe_display_name("C:\\x\\<script>.exe", "png") == "script.png"
    assert safe_display_name("", "jpg") == "document.jpg"
    assert sniff(b"%PDF-1.4") == "application/pdf" and sniff(b"GIF89a") is None


# ------------------------------------------------------------------ documents


def test_upload_creates_submitted_document_audit_and_notifications(mem):
    res = upload(mem, M)
    d = res["document"]
    assert d["id"] == "DOC-08" and d["status"] == "submitted" and d["displayStatus"] == "submitted"
    assert d["verified"] is False and d["verificationPolicy"] == "demo_policy_v1" and d["version"] == 1
    assert d["ownerId"] == "ORG-M01" and d["typeCode"] == "gmp_certificate" and d["hasFile"]
    stored = mem.get("documents", "DOC-08")
    assert stored["storagePath"] == FILE["storagePath"] and stored["uploadedBy"] == M
    notes = [n for n in mem.all("notifications") if "DOC-08" in n["message"]]
    assert {n["recipientUid"] for n in notes} == {M, REG}
    assert any(e["entityId"] == "DOC-08" for e in mem.all("audit_logs"))


def test_upload_is_idempotent_and_detects_conflicts(mem):
    a = upload(mem, M)
    b = upload(mem, M)
    assert a == b and len([d for d in mem.all("documents") if d["number"] == "DEMO-GMP-0777"]) == 1
    with pytest.raises(ApiError) as e:
        upload(mem, M, number="DEMO-GMP-0778")
    assert e.value.code == "idempotency_conflict"


@pytest.mark.parametrize("over,code,field", [
    ({"typeCode": "retail_licence"}, "validation_failed", "typeCode"),
    ({"number": "x"}, "validation_failed", "number"),
    ({"issuingAuthority": ""}, "validation_failed", "issuingAuthority"),
    ({"issuedOn": "2027-01-01"}, "validation_failed", "issuedOn"),
    ({"expiresOn": "2025-01-01", "issuedOn": "2024-01-01"}, "document_expired", "expiresOn"),
    ({"expiresOn": "2026-01-01"}, "validation_failed", "expiresOn"),
])
def test_upload_metadata_validation(mem, over, code, field):
    with pytest.raises(ApiError) as e:
        upload(mem, M, **over)
    assert e.value.code == code and field in e.value.field_errors


def test_regulator_cannot_upload_and_others_cannot_review(mem):
    mem.fails("forbidden", REG, lambda ctx: docs.owner_of(ctx, ctx.actor))
    mem.fails("forbidden", M, docs.review_document, {"documentId": "DOC-01", "decision": "accept_for_demo",
                                                      "clientRequestId": "x"})
    mem.fails("forbidden", M, docs.run_expiry_check)


def test_review_accept_keeps_documents_unverified_and_blocks_second_decision(mem):
    res = review(mem, "DOC-01", "accept_for_demo")
    d = res["document"]
    assert d["status"] == "under_review" and d["reviewDecision"] == "accepted_for_demo"
    assert d["displayStatus"] == "accepted_for_demo" and d["verified"] is False
    assert all(x["status"] != "verified" for x in mem.all("documents"))
    assert review(mem, "DOC-01", "accept_for_demo") == res, "same request ID → same answer"
    e = mem.fails("already_reviewed", REG, docs.review_document, {"documentId": "DOC-01", "decision": "reject",
                                                                   "remarks": "Too late", "clientRequestId": "other"})
    assert "Accepted for demo" in e.message


def test_correction_and_rejection_need_remarks_and_break_demo_eligibility(mem):
    mem.fails("validation_failed", REG, docs.review_document,
              {"documentId": "DOC-01", "decision": "request_correction", "remarks": "", "clientRequestId": "c0"})
    res = review(mem, "DOC-01", "request_correction", "Holder name does not match the record.")
    assert res["document"]["status"] == "rejected" and res["document"]["displayStatus"] == "correction_requested"
    assert res["alertId"] and mem.get("alerts", res["alertId"])["category"] == "certificate"
    elig = ops.batch_eligibility(mem.ctx(M), mem.actor(M))
    assert not elig["eligible"]
    assert not next(c for c in elig["checks"] if c["id"] == "gmp_on_file")["passed"]
    mem.fails("not_eligible", M, ops.create_batch, {"clientRequestId": "b1", "productId": "PRD-01"})
    owner_notes = [n for n in mem.all("notifications") if n["recipientUid"] == M and "Correction requested" in n["message"]]
    assert owner_notes and owner_notes[0]["targetRoute"] == "/manufacturer/documents/DOC-01"


def test_replacement_creates_a_new_version_and_restores_eligibility(mem):
    review(mem, "DOC-01", "reject", "Wrong certificate uploaded.")
    res = upload(mem, M, replaces="DOC-01", clientRequestId="rep-1", number="DEMO-GMP-0101")
    new = res["document"]
    assert new["version"] == 2 and new["replacesDocumentId"] == "DOC-01" and res["replacedDocumentId"] == "DOC-01"
    assert mem.get("documents", "DOC-01")["replacedByDocumentId"] == new["id"]
    assert ops.batch_eligibility(mem.ctx(M), mem.actor(M))["eligible"]
    detail = docs.document_detail(mem.ctx(M), new["id"])
    assert [v["id"] for v in detail["versions"]] == ["DOC-01", new["id"]]
    assert detail["versions"][0]["displayStatus"] == "replaced"
    assert any("Review decision" in h["action"] for h in detail["history"])
    mem.fails("document_replaced", M, lambda ctx: upload(mem, M, replaces="DOC-01", clientRequestId="rep-2"))
    mem.fails("document_replaced", REG, docs.review_document, {"documentId": "DOC-01", "decision": "accept_for_demo",
                                                                "clientRequestId": "late"})
    with pytest.raises(ApiError) as e:
        upload(mem, M, replaces="DOC-01", clientRequestId="rep-3", typeCode="manufacturing_licence")
    assert e.value.code in ("document_replaced", "validation_failed")


def test_documents_are_private_to_their_owner(mem):
    assert docs.document_detail(mem.ctx(W), "DOC-01") is None
    assert {d["id"] for d in docs.list_documents(mem.ctx(W))} == {"DOC-03"}
    assert {d["id"] for d in docs.list_documents(mem.ctx(DRV))} == {"DOC-07"}
    assert len(docs.list_documents(mem.ctx(REG))) == 7
    assert docs.list_documents(mem.ctx(REG), status="under_review", type_code="gmp_certificate")[0]["id"] == "DOC-01"
    assert docs.list_documents(mem.ctx(REG), q="gujarat")[0]["id"] == "DOC-06"


def test_expiry_check_is_deterministic_and_never_duplicates_alerts(mem):
    before = len(mem.all("alerts"))
    r1 = mem.run(REG, docs.run_expiry_check)
    assert r1["expired"] == [] and r1["expiringSoon"] == ["DOC-06"] and r1["alertsCreated"] == []  # ALT-06 exists
    assert len(mem.all("alerts")) == before
    mem.clock = type(mem.clock)(mem.clock.peek() + timedelta(days=25))
    r2 = mem.run(REG, docs.run_expiry_check)
    assert r2["expired"] == ["DOC-06"] and len(r2["alertsCreated"]) == 1
    assert mem.get("documents", "DOC-06")["status"] == "expired"
    r3 = mem.run(REG, docs.run_expiry_check)
    assert r3["expired"] == [] and r3["alertsCreated"] == []
    mem.fails("cannot_accept_expired", REG, docs.review_document, {"documentId": "DOC-06", "decision":
                                                                    "accept_for_demo", "clientRequestId": "e1"})


def test_driving_licence_decision_controls_driver_eligibility(mem):
    review(mem, "DOC-07", "reject", "Licence reference unreadable.")
    assert mem.get("drivers", "DRV-01")["verificationStatus"] == "rejected"
    elig = ops.driver_eligibility(mem.ctx(DRV), mem.get("drivers", "DRV-01"))
    assert not elig["eligible"]


# ------------------------------------------------------------------ onboarding and account approval


def pending_mem(role="manufacturer", uid="USR-NEW1") -> Mem:
    from app.clock import DEMO_NOW

    m = Mem({"users": [{"uid": uid, "role": role, "displayName": "Neha Demo Applicant", "email": f"{uid.lower()}@x.example",
                        "status": "pending", "organizationId": None, "driverId": None, "isDemoAccount": False,
                        "registration": {"organization": "Fictional Demo Labs"}, "createdAt": DEMO_NOW}]})
    return m


def save(m: Mem, uid="USR-NEW1", **over):
    body = {"organizationName": "Fictional Demo Labs", "registrationRef": "DEMO-MFG-0777", "stateCode": "MH",
            "city": "Nashik", "facilityName": "Nashik Plant", "capacityCartons": 300}
    body.update(over)
    return m.run(uid, lambda ctx: onb.save_profile(ctx, m.get("users", uid), body))


def test_pending_applicant_creates_own_org_and_cannot_join_another(mem):
    m = pending_mem()
    view = m.run("USR-NEW1", lambda ctx: onb.onboarding_view(ctx, m.get("users", "USR-NEW1")))
    assert view["applicationStatus"] == "draft" and not view["canSubmit"] and view["organization"] is None
    e = m.fails("validation_failed", "USR-NEW1",
                lambda ctx: onb.save_profile(ctx, m.get("users", "USR-NEW1"),
                                             {"organizationName": "X Labs", "registrationRef": "DEMO-MFG-0101",
                                              "stateCode": "MH", "city": "Pune", "facilityName": "Plant"}))
    assert "another organisation" in e.field_errors["registrationRef"]
    view = save(m)
    assert view["organization"]["id"] == "ORG-M03" and view["organization"]["status"] == "pending"
    assert view["facility"]["id"] == "FAC-M03" and m.get("users", "USR-NEW1")["organizationId"] == "ORG-M03"
    view = save(m, city="Nashik Road")  # editing updates the same records, no new IDs
    assert view["organization"]["id"] == "ORG-M03" and len([o for o in m.all("organizations")
                                                             if o.get("applicantUid") == "USR-NEW1"]) == 1


def test_full_application_flow_with_correction_and_approval():
    m = pending_mem()
    save(m)
    m.fails("application_incomplete", "USR-NEW1",
            lambda ctx: onb.submit_application(ctx, m.get("users", "USR-NEW1"), {"clientRequestId": "s1"}))
    gmp = upload(m, "USR-NEW1", clientRequestId="g1")["document"]["id"]
    lic = upload(m, "USR-NEW1", clientRequestId="l1", typeCode="manufacturing_licence",
                 number="DEMO-MFG-LIC-0777")["document"]["id"]
    assert not [n for n in m.all("notifications") if n["recipientUid"] == REG and gmp in n["message"]], \
        "regulators are notified once, on submission"
    res = m.run("USR-NEW1", lambda ctx: onb.submit_application(ctx, m.get("users", "USR-NEW1"), {"clientRequestId": "s1"}))
    assert res["application"]["status"] == "submitted" and res["application"]["submissionCount"] == 1
    assert any(a["entityType"] == "account_application" for a in m.all("alerts"))
    m.fails("application_locked", "USR-NEW1", lambda ctx: upload(m, "USR-NEW1", clientRequestId="late"))
    listed = m.run(REG, onb.list_applications, "submitted")
    assert listed[0]["uid"] == "USR-NEW1" and listed[0]["requiredDocuments"] == 2
    e = m.fails("application_incomplete", REG, onb.decide_application,
                {"uid": "USR-NEW1", "decision": "approve", "clientRequestId": "d1"})
    assert "accepted for the demo first" in e.message
    m.fails("forbidden", M, onb.decide_application, {"uid": "USR-NEW1", "decision": "approve", "clientRequestId": "x"})
    # correction round
    review(m, lic, "request_correction", "Licence number on the file is blank.")
    m.run(REG, onb.decide_application, {"uid": "USR-NEW1", "decision": "request_correction",
                                        "remarks": "Please upload a corrected licence.", "clientRequestId": "d2"})
    view = m.run("USR-NEW1", lambda ctx: onb.onboarding_view(ctx, m.get("users", "USR-NEW1")))
    assert view["applicationStatus"] == "correction_requested" and view["canEdit"]
    assert view["application"]["decisionRemarks"] == "Please upload a corrected licence."
    lic2 = upload(m, "USR-NEW1", replaces=lic, clientRequestId="l2", typeCode="manufacturing_licence",
                  number="DEMO-MFG-LIC-0777")["document"]["id"]
    m.run("USR-NEW1", lambda ctx: onb.submit_application(ctx, m.get("users", "USR-NEW1"), {"clientRequestId": "s2"}))
    review(m, gmp, "accept_for_demo")
    review(m, lic2, "accept_for_demo")
    out = m.run(REG, onb.decide_application, {"uid": "USR-NEW1", "decision": "approve", "clientRequestId": "d3"})
    assert out["user"]["status"] == "active" and out["application"]["status"] == "approved"
    assert m.get("organizations", "ORG-M03")["status"] == "active"
    assert any(n["recipientUid"] == "USR-NEW1" and "approved" in n["message"] for n in m.all("notifications"))
    assert [h["action"] for h in out["application"]["history"]][-3:] == ["correction_requested", "resubmitted", "approved"]
    m.fails("application_already_decided", REG, onb.decide_application,
            {"uid": "USR-NEW1", "decision": "approve", "clientRequestId": "d4"})
    assert all(a["status"] == "resolved" for a in m.all("alerts") if a["entityType"] == "account_application")
    # the approved manufacturer now passes the demo batch-eligibility policy
    assert ops.batch_eligibility(m.ctx("USR-NEW1"), m.actor("USR-NEW1"))["eligible"]


def test_rejection_suspends_the_account_and_driver_onboarding_links_a_truck():
    m = pending_mem("driver", "USR-NEWD")
    view = m.run("USR-NEWD", lambda ctx: onb.save_profile(ctx, m.get("users", "USR-NEWD"), {
        "licenceRef": "DEMO-DL-0777", "stateCode": "KA", "truckRegistrationNo": "KA-05-DEMO-0777",
        "vehicleType": "Box truck", "capacityCartons": 8, "refrigerated": False}))
    assert view["driver"]["id"] == "DRV-07" and view["truck"]["id"] == "TRK-07"
    assert m.get("trucks", "TRK-07")["driverId"] == "DRV-07" and m.get("drivers", "DRV-07")["userId"] == "USR-NEWD"
    e = m.fails("validation_failed", "USR-NEWD", lambda ctx: onb.save_profile(ctx, m.get("users", "USR-NEWD"), {
        "licenceRef": "DEMO-DL-0777", "stateCode": "KA", "truckRegistrationNo": "MH-12-DEMO-0001",
        "vehicleType": "Box truck", "capacityCartons": 8}))
    assert "another truck" in e.field_errors["truckRegistrationNo"]
    upload(m, "USR-NEWD", clientRequestId="dl", typeCode="driving_licence", number="DEMO-DL-0777")
    m.run("USR-NEWD", lambda ctx: onb.submit_application(ctx, m.get("users", "USR-NEWD"), {"clientRequestId": "s"}))
    out = m.run(REG, onb.decide_application, {"uid": "USR-NEWD", "decision": "reject",
                                              "remarks": "Fictional test rejection.", "clientRequestId": "r"})
    assert out["user"]["status"] == "suspended" and out["application"]["status"] == "rejected"


# ------------------------------------------------------------------ QR codes and labels


def decode_png(data: bytes) -> list[str]:
    import zxingcpp
    from PIL import Image

    return [r.text for r in zxingcpp.read_barcodes(Image.open(io.BytesIO(data)))]


def decode_pdf(data: bytes) -> list[str]:
    import pypdfium2 as pdfium
    import zxingcpp

    out = []
    for page in pdfium.PdfDocument(data):
        out += [r.text for r in zxingcpp.read_barcodes(page.render(scale=2).to_pil())]
    return out


def test_qr_images_decode_to_the_existing_identifiers(mem):
    sheet = L.label_sheet(mem.ctx(M), "BAT-01")
    assert sheet["batchQrPayload"] == "BAT-01" and len(sheet["labels"]) == 12
    assert decode_png(L.batch_qr_png(sheet)) == ["BAT-01"]
    for lab in sheet["labels"]:
        pkg = mem.get("packages", lab["packageId"])
        assert lab["qrPayload"] == pkg["qrId"] == f"QR-{pkg['id']}"
        assert decode_png(L.qr_png(lab["qrPayload"])) == [pkg["qrId"]]
    assert mem.get("qr_registry", "QR-PKG-001")["packageId"] == "PKG-001", "registry unchanged"


def test_label_pdf_is_printable_decodable_and_deterministic(mem):
    sheet = L.label_sheet(mem.ctx(M), "BAT-01")
    pdf = L.labels_pdf(sheet)
    assert pdf.startswith(b"%PDF-") and pdf == L.labels_pdf(sheet), "same batch → identical bytes"
    from pypdf import PdfReader

    assert len(PdfReader(io.BytesIO(pdf)).pages) == 2  # 12 cartons, 8 per A4 page
    assert sorted(decode_pdf(pdf)) == sorted(lab["qrId"] for lab in sheet["labels"])
    one = L.labels_pdf(sheet, [sheet["labels"][4]])
    assert decode_pdf(one) == ["QR-PKG-005"]
    text = PdfReader(io.BytesIO(one)).pages[0].extract_text()
    for needle in ("PharmaSentinel AI", "PKG-005", "BAT-01", "ACADEMIC DEMO", "Carton 5 of 12"):
        assert needle in text, needle


def test_labels_only_for_the_batch_owner_and_the_regulator(mem):
    assert L.label_sheet(mem.ctx(W), "BAT-01") is None
    assert L.label_sheet(mem.ctx(REG), "BAT-01") is not None
    mem.fails("not_found", W, L.package_sheet, "PKG-001")


def test_decoded_carton_code_is_accepted_by_the_warehouse_receipt(mem):
    pkg = mem.get("shipments", "SHP-02")["packageIds"][0]
    batch = mem.get("packages", pkg)["batchId"]
    sheet = L.label_sheet(mem.ctx(M), batch)
    label = next(lab for lab in sheet["labels"] if lab["packageId"] == pkg)
    decoded = decode_pdf(L.labels_pdf(sheet, [label]))[0]
    res = mem.run(W, ops.record_scan, {"shipmentId": "SHP-02", "code": decoded})
    assert res["attempt"]["outcome"] == "accepted" and res["attempt"]["packageId"] == pkg
