"""API error shape ``{code, message, fieldErrors?, correlationId}`` (contract §7.0/§7.8)."""

from __future__ import annotations

import logging
import re
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("pharmasentinel")

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")
_SAFE_CID = re.compile(r"[A-Za-z0-9._-]{1,64}")

# HTTP status per error code (DATA_API_CONTRACTS.md §7.8 + Stage 3 auth codes).
STATUS_BY_CODE: dict[str, int] = {
    # 400 validation
    "validation_failed": 400,
    "quantity_mismatch": 400,
    "quantity_not_whole_cartons": 400,
    "nothing_scanned": 400,
    "confirmation_required": 400,  # Stage 7
    "duplicate_carton": 400,
    "unexpected_carton": 400,
    # Stage 4 uploads
    "empty_file": 400,
    "malformed_file": 400,
    "document_expired": 400,
    "file_too_large": 413,
    "unsupported_file": 415,
    # 401 authentication
    "unauthenticated": 401,
    "token_expired": 401,
    "invalid_token": 401,
    # 403 authorization
    "forbidden": 403,
    "unauthorized_supplier": 403,
    "unauthorized_destination": 403,
    "foreign_stock": 403,  # Stage 7
    "account_pending": 403,
    "account_suspended": 403,
    "profile_missing": 403,
    # 404
    "not_found": 404,
    "product_not_found": 404,
    "file_missing": 404,
    "prescription_not_found": 404,  # Stage 7
    # 422 eligibility
    "not_eligible": 422,
    "driver_not_eligible": 422,
    "driver_unavailable": 422,
    "incompatible_truck": 422,
    # 503 dependency
    "service_unavailable": 503,
    "storage_unavailable": 503,
    # Stage 13: quota / abuse protection
    "quota_exceeded": 503,
    "rate_limited": 429,
    "payload_too_large": 413,
    "email_unverified": 403,
    "request_timeout": 504,
    # 500: stored file does not match its recorded checksum
    "file_integrity_error": 500,
}
# Every other code is a state conflict (409), e.g. duplicate_batch_number,
# already_dispatched, request_closed, idempotency_conflict, plan_changed and
# (Stage 4) already_reviewed, document_replaced, application_not_submitted,
# application_already_decided, application_locked, application_incomplete and
# (Stage 5) already_picked_up, not_pickupable, truck_mismatch, pickup_incomplete, carton_unavailable.


def status_for(code: str) -> int:
    return STATUS_BY_CODE.get(code, 409)


class ApiError(Exception):
    """A user-facing failure. Raising it inside a transaction aborts the transaction,
    so a failed operation changes nothing."""

    def __init__(
        self,
        code: str,
        message: str,
        field_errors: dict[str, str] | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.field_errors = dict(field_errors or {})
        self.status = status or status_for(code)

    def body(self) -> dict:
        out: dict = {"code": self.code, "message": self.message}
        if self.field_errors:
            out["fieldErrors"] = self.field_errors
        out["correlationId"] = correlation_id.get()
        return out


def _json(status: int, body: dict) -> JSONResponse:
    return JSONResponse(status_code=status, content=body, headers={"X-Correlation-Id": body["correlationId"]})


def install_error_handlers(app: FastAPI) -> None:
    @app.middleware("http")
    async def _correlation(request: Request, call_next):
        # Stage 13: a client-supplied id is only accepted if it is short and plain (no log / header injection).
        raw = request.headers.get("X-Correlation-Id") or ""
        cid = raw if _SAFE_CID.fullmatch(raw) else f"req-{uuid.uuid4().hex[:12]}"
        token = correlation_id.set(cid[:64])
        try:
            response = await call_next(request)
        finally:
            correlation_id.reset(token)
        response.headers["X-Correlation-Id"] = cid[:64]
        return response

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return _json(exc.status, exc.body())

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        fields: dict[str, str] = {}
        for err in exc.errors():
            loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
            fields[".".join(loc) or "body"] = err.get("msg", "Invalid value.")
        first = next(iter(fields.items()), ("body", "Invalid request."))
        return _json(
            400,
            {
                "code": "validation_failed",
                "message": f"{first[0]}: {first[1]}",
                "fieldErrors": fields,
                "correlationId": correlation_id.get(),
            },
        )

    from google.api_core import exceptions as _gexc

    @app.exception_handler(_gexc.ResourceExhausted)
    async def _quota(_: Request, exc: Exception):
        # Firebase RESOURCE_EXHAUSTED or our own local budget refusal (app.quota.QuotaBudgetExceeded).
        resp = _json(503, {"code": "quota_exceeded",
                           "message": "The free daily database quota is nearly used up. Nothing was changed; "
                                      "please try again later (resets at midnight US Pacific time).",
                           "correlationId": correlation_id.get()})
        resp.headers["Retry-After"] = "600"
        return resp

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed", 401: "unauthenticated"}.get(
            exc.status_code, "http_error"
        )
        return _json(
            exc.status_code,
            {"code": code, "message": str(exc.detail), "correlationId": correlation_id.get()},
        )

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):
        log.exception("Unhandled error (correlationId=%s)", correlation_id.get())
        return _json(
            500,
            {
                "code": "internal_error",
                "message": "Something went wrong on the server. Nothing was changed if the "
                "request was an operation. Check the backend log for this correlation ID.",
                "correlationId": correlation_id.get(),
            },
        )
