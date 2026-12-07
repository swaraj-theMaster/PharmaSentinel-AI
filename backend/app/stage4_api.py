"""Stage 4 routes: documents, onboarding, account applications, QR labels.

Authorisation summary (docs/DATA_API_CONTRACTS.md §11):

* Operational endpoints keep requiring an **active** account (``active_actor``).
* ``/onboarding*`` accept the signed-in user's own profile in any state; only a
  **pending** account can change it.
* Document upload / detail / file download accept **active or pending**
  accounts and always check ownership (own organisation or own driver record;
  the regulator may read every document). Suspended accounts get nothing.
* Review, expiry check and account decisions are **regulator only**.
"""

from __future__ import annotations

from google.cloud.firestore_v1.base_query import FieldFilter

import logging
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response

from . import documents as docs
from . import labels as L
from . import onboarding as onb
from . import schemas as S
from .auth import active_actor, actor_from_profile, current_profile
from .errors import ApiError
from .files import validate_upload
from .firebase import db, settings
from .operations import Actor, Ctx, _fingerprint, idempotency_doc_id
from .storage import StorageClient, StorageError, object_name_for, unavailable

log = logging.getLogger("pharmasentinel")


def document_actor(profile: dict = Depends(current_profile)) -> Actor:
    status = profile.get("status")
    if status == "suspended":
        raise ApiError("account_suspended", "This account is suspended.")
    if status not in ("active", "pending"):
        raise ApiError("forbidden", "This account is not active.")
    return actor_from_profile(profile)


def _file_headers(name: str, download: bool) -> dict[str, str]:
    ascii_name = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in name)
    disposition = "attachment" if download else "inline"
    return {"Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox", "Referrer-Policy": "no-referrer"}


def build_router(service, get_storage) -> APIRouter:
    r = APIRouter()
    A = Depends(active_actor)

    def read(actor, fn, *args):
        return service.read(actor, fn, *args)

    def write(actor, fn, *args):
        return service.write(actor, fn, *args)

    def found(value, what="Record"):
        if value is None:
            raise ApiError("not_found", f"{what} not found.")
        return value

    # ================================================================ onboarding (pending users)

    @r.get("/onboarding", response_model=S.OnboardingOut, tags=["G. onboarding"])
    def onboarding(profile: dict = Depends(current_profile)):
        """The signed-in user's own application: details, required documents, remarks, history."""
        if profile["role"] == "regulator":
            raise ApiError("forbidden", "Regulator accounts have no application.")
        return read(actor_from_profile(profile), onb.onboarding_view, profile)

    @r.put("/onboarding/profile", response_model=S.OnboardingOut, tags=["G. onboarding"])
    def onboarding_profile(body: S.OnboardingProfileRequest, profile: dict = Depends(current_profile)):
        """Creates / updates the applicant's OWN organisation + facility (or driver + truck).
        Pending accounts only; never accepts an existing ID."""
        if profile["status"] != "pending":
            raise ApiError("application_locked", "Only pending accounts complete an application.")
        return write(actor_from_profile(profile), onb.save_profile, profile, body.model_dump(exclude_none=True))

    @r.post("/onboarding/submit", response_model=S.SubmitApplicationResponse, tags=["G. onboarding"])
    def onboarding_submit(body: S.SubmitApplicationRequest, profile: dict = Depends(current_profile)):
        from .firebase import settings as _settings
        if _settings().require_email_verified and not profile.get("_email_verified"):
            raise ApiError("email_unverified", "Verify your email address first before submitting your application.")
        if profile["status"] != "pending":
            raise ApiError("application_locked", "Only pending accounts can submit an application.")
        return write(actor_from_profile(profile), onb.submit_application, profile, body.model_dump())

    # ================================================================ documents

    @r.get("/documents/types", response_model=list[S.DocumentTypeOut], tags=["H. documents"])
    def document_types(actor: Actor = Depends(document_actor)):
        return read(actor, docs.document_types)

    @r.get("/documents", response_model=list[S.DocumentOut], tags=["portal", "H. documents"])
    def documents(status: Optional[str] = Query(None, pattern="^(submitted|under_review|accepted_for_demo|"
                                                               "correction_requested|rejected|expired|replaced)$"),
                  typeCode: Optional[str] = Query(None, max_length=40),
                  ownerId: Optional[str] = Query(None, max_length=40),
                  q: Optional[str] = Query(None, max_length=80),
                  includeReplaced: bool = False, actor: Actor = A):
        """Own organisation / driver documents; the regulator sees all (with `owner`). Replaced
        versions are hidden unless `includeReplaced=true` (they stay in each document's history)."""
        return read(actor, lambda ctx: docs.list_documents(ctx, status=status, type_code=typeCode, owner_id=ownerId,
                                                           q=q, include_replaced=includeReplaced))

    @r.post("/documents/expiry-check", response_model=S.ExpiryCheckOut, tags=["I. document review"])
    def expiry_check(actor: Actor = A):
        """Regulator: marks expired documents and raises one-time expiry alerts. Runs only when called."""
        return write(actor, docs.run_expiry_check)

    def _upload(request: Request, actor: Actor, fields: dict, upload: UploadFile, replaces: str | None):
        s = settings()
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > s.max_upload_bytes + 256 * 1024:
            raise ApiError("file_too_large", f"The file is larger than the {s.max_upload_bytes / 1048576:.0f} MiB "
                                             "limit.", {"file": "Too large."})
        crid = str(fields.get("clientRequestId") or "").strip()
        if not 1 <= len(crid) <= 100:
            raise ApiError("validation_failed", "The request is missing its request ID (clientRequestId).",
                           {"clientRequestId": "Required, at most 100 characters."})
        # Who may upload (role, account state, own organisation / driver) before the form fields.
        owner_id = read(actor, lambda ctx: (docs.check_can_upload(ctx, actor), docs.owner_of(ctx, actor)[0])[1])
        meta = read(actor, lambda ctx: docs.validate_metadata(ctx, actor, fields))
        data = upload.file.read(s.max_upload_bytes + 1)
        vf = validate_upload(data, upload.filename, s.max_upload_bytes)
        payload = {**{k: fields.get(k) for k in ("typeCode", "number", "issuingAuthority", "issuedOn", "expiresOn")},
                   "sha256": vf.sha256, "sizeBytes": vf.size_bytes, "fileName": vf.display_name,
                   "replacesDocumentId": replaces, "clientRequestId": crid}
        # Same request ID again (e.g. a retry after a network error): answer from the
        # idempotency record without uploading anything.
        hit = db().collection("idempotency_keys").document(idempotency_doc_id("upload_document", actor.uid, crid)).get()
        if hit.exists:
            h = hit.to_dict()
            if h.get("fingerprint") != _fingerprint(payload):
                raise ApiError("idempotency_conflict", "This request ID was already used for a different upload.")
            return h["response"]
        name = object_name_for(owner_id, actor.uid, crid, vf.extension)
        storage: StorageClient = get_storage()
        try:
            storage.upload(name, data, vf.mime_type, {"sha256": vf.sha256, "uploadedBy": actor.uid,
                                                      "ownerId": owner_id, "state": "pending_metadata"})
        except StorageError as exc:
            raise unavailable(exc)
        file_meta = {"storagePath": name, "fileName": vf.display_name, "mimeType": vf.mime_type,
                     "sizeBytes": vf.size_bytes, "sha256": vf.sha256, "pages": vf.pages}
        try:
            return write(actor, docs.create_document, payload, meta, file_meta, replaces)
        except BaseException:
            _discard_unreferenced(storage, name)
            raise

    def _discard_unreferenced(storage: StorageClient, name: str) -> None:
        """Metadata was not saved: remove the object unless a document already uses it
        (a concurrent identical request may have succeeded)."""
        try:
            used = list(db().collection("documents").where(filter=FieldFilter("storagePath", "==", name)).limit(1).stream())
            if not used:
                storage.delete(name)
        except Exception as exc:  # noqa: BLE001 – the orphan check (python -m seed storage-check) cleans up
            log.warning("Could not remove unreferenced upload %s: %s", name, exc)

    @r.post("/documents", response_model=S.UploadDocumentResponse, status_code=201, tags=["H. documents"])
    def upload_document(request: Request, file: UploadFile = File(..., description="PDF, PNG or JPEG"),
                        typeCode: str = Form(...), number: str = Form(...), issuingAuthority: str = Form(...),
                        issuedOn: str = Form(..., description="YYYY-MM-DD"),
                        expiresOn: str = Form(..., description="YYYY-MM-DD"),
                        clientRequestId: str = Form(...), actor: Actor = Depends(document_actor)):
        """multipart/form-data upload. The file type is checked from the file's content."""
        fields = {"typeCode": typeCode, "number": number, "issuingAuthority": issuingAuthority,
                  "issuedOn": issuedOn, "expiresOn": expiresOn, "clientRequestId": clientRequestId}
        return _ocr_after(_upload(request, actor, fields, file, None))

    @r.post("/documents/{document_id}/replace", response_model=S.UploadDocumentResponse, status_code=201,
            tags=["H. documents"])
    def replace_document(document_id: str, request: Request, file: UploadFile = File(...),
                         typeCode: str = Form(...), number: str = Form(...), issuingAuthority: str = Form(...),
                         issuedOn: str = Form(...), expiresOn: str = Form(...), clientRequestId: str = Form(...),
                         actor: Actor = Depends(document_actor)):
        """Uploads a new version. The old version stays (history) and is marked replaced."""
        fields = {"typeCode": typeCode, "number": number, "issuingAuthority": issuingAuthority,
                  "issuedOn": issuedOn, "expiresOn": expiresOn, "clientRequestId": clientRequestId}
        return _ocr_after(_upload(request, actor, fields, file, document_id.strip().upper()))

    def _ocr_after(res: dict) -> dict:
        """Stage 9: queue OCR of the stored file version AFTER the upload committed (never blocks the upload)."""
        try:
            from . import intel

            did = (res.get("document") or {}).get("id")
            if did:
                intel.queue_ocr(did)
        except Exception:  # noqa: BLE001
            pass
        return res

    @r.get("/documents/{document_id}", response_model=S.DocumentDetailOut, tags=["H. documents"])
    def document(document_id: str, actor: Actor = Depends(document_actor)):
        return found(read(actor, docs.document_detail, document_id.strip().upper()), "Document")

    @r.get("/documents/{document_id}/file", tags=["H. documents"],
           responses={200: {"content": {"application/pdf": {}, "image/png": {}, "image/jpeg": {}}}})
    def document_file(document_id: str, download: bool = False, actor: Actor = Depends(document_actor)):
        """The stored file, only for the owner and the regulator. No public URL exists."""
        did = document_id.strip().upper()

        def lookup(ctx: Ctx):
            d = ctx.get("documents", did)
            return d if d is not None and docs.can_view(ctx.actor, d) else None

        d = found(read(actor, lookup), "Document")
        if not d.get("storagePath"):
            raise ApiError("file_missing", f"{did} has no file attached.")
        try:
            data = get_storage().download(d["storagePath"])
        except StorageError as exc:
            raise unavailable(exc)
        if data is None:
            raise ApiError("file_missing", f"The file of {did} is missing from the file store. The record is kept; "
                                           "ask the owner to upload it again (Replace).")
        import hashlib

        if d.get("sha256") and hashlib.sha256(data).hexdigest() != d["sha256"]:
            raise ApiError("file_integrity_error", f"The stored file of {did} does not match its recorded checksum.")
        return Response(content=data, media_type=d.get("mimeType") or "application/octet-stream",
                        headers=_file_headers(d.get("fileName") or f"{did}", download))

    @r.post("/documents/{document_id}/start-review", response_model=S.DocumentOut, tags=["I. document review"])
    def start_review(document_id: str, actor: Actor = A):
        """Regulator: submitted → under_review (no effect when already under review or decided)."""
        return write(actor, docs.start_review, document_id.strip().upper())

    @r.post("/documents/{document_id}/review", response_model=S.ReviewDocumentResponse, tags=["I. document review"])
    def review(document_id: str, body: S.ReviewDocumentRequest, actor: Actor = A):
        payload = body.model_dump()
        did = document_id.strip().upper()
        if body.documentId not in (None, "", did):
            raise ApiError("validation_failed", "documentId in the body does not match the URL.")
        payload["documentId"] = did
        return write(actor, docs.review_document, payload)

    # ================================================================ account applications (regulator)

    @r.get("/account-applications", response_model=list[S.ApplicationOut], tags=["J. account review"])
    def applications(status: Optional[str] = Query(None, pattern="^(draft|submitted|correction_requested|approved|"
                                                               "rejected)$"),
                     role: Optional[str] = Query(None, pattern="^(manufacturer|warehouse|driver|distributor|pharmacy)$"),
                     q: Optional[str] = Query(None, max_length=80), actor: Actor = A):
        return read(actor, onb.list_applications, status, role, q)

    @r.get("/account-applications/{uid}", response_model=S.ApplicationDetailOut, tags=["J. account review"])
    def application(uid: str, actor: Actor = A):
        return found(read(actor, onb.application_detail, uid), "Application")

    @r.post("/account-applications/{uid}/decision", response_model=S.DecideApplicationResponse,
            tags=["J. account review"])
    def decide(uid: str, body: S.DecideApplicationRequest, actor: Actor = A):
        if body.uid not in (None, "", uid):
            raise ApiError("validation_failed", "uid in the body does not match the URL.")
        payload = body.model_dump()
        payload["uid"] = uid
        return write(actor, onb.decide_application, payload)

    # ================================================================ QR codes and labels

    def _bin(data: bytes, media: str, name: str) -> Response:
        return Response(content=data, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
                                 "X-Content-Type-Options": "nosniff"})

    @r.get("/batches/{batch_id}/labels", response_model=S.LabelSheetOut, tags=["K. QR labels"])
    def batch_labels(batch_id: str, actor: Actor = A):
        """Label data for every carton. `qrPayload` is exactly what the QR code contains."""
        return read(actor, L.require_sheet, batch_id)

    @r.get("/batches/{batch_id}/qr.png", tags=["K. QR labels"], responses={200: {"content": {"image/png": {}}}})
    def batch_qr(batch_id: str, actor: Actor = A):
        sheet = read(actor, L.require_sheet, batch_id)
        return _bin(L.batch_qr_png(sheet), "image/png", f"{sheet['batch']['id']}-qr.png")

    @r.get("/batches/{batch_id}/labels.pdf", tags=["K. QR labels"],
           responses={200: {"content": {"application/pdf": {}}}})
    def batch_labels_pdf(batch_id: str, actor: Actor = A):
        sheet = read(actor, L.require_sheet, batch_id)
        return _bin(L.labels_pdf(sheet), "application/pdf", f"{sheet['batch']['id']}-carton-labels.pdf")

    @r.get("/packages/{package_id}/qr.png", tags=["K. QR labels"], responses={200: {"content": {"image/png": {}}}})
    def package_qr(package_id: str, actor: Actor = A):
        _, label = read(actor, L.package_sheet, package_id)
        return _bin(L.qr_png(label["qrPayload"]), "image/png", f"{label['packageId']}-qr.png")

    @r.get("/packages/{package_id}/label.pdf", tags=["K. QR labels"],
           responses={200: {"content": {"application/pdf": {}}}})
    def package_label(package_id: str, actor: Actor = A):
        sheet, label = read(actor, L.package_sheet, package_id)
        return _bin(L.labels_pdf(sheet, [label]), "application/pdf", f"{label['packageId']}-label.pdf")

    return r
