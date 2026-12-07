"""PharmaSentinel public API gateway (Stage 13 Phase D) – the ONLY process a future tunnel may point at.

    python -m gateway.app            (run from backend/, normally via scripts/start-gateway.ps1)

* Listens on 127.0.0.1 (GATEWAY_PORT, default 8088). FastAPI stays on 127.0.0.1:8000 and is never exposed.
* Forwards ONLY allowlisted (method, path) pairs (gateway/allowlist.py) to UPSTREAM (default http://127.0.0.1:8000).
* Rejects ambiguous paths BEFORE matching: percent-encoded '/', '.', '\\' or '%' (double encoding), '..', '//',
  backslashes, control / non-ASCII characters, over-long paths or queries.
* Removes client-supplied forwarding headers, adds X-PS-Client-IP + X-PS-Gateway-Key (shared secret
  PHARMA_GATEWAY_SHARED_KEY) so the API rate-limits per real client, never per tunnel.
* Body limits (JSON 1 MiB, uploads MAX_UPLOAD_BYTES + 256 KiB), upstream timeout, concurrency cap, streamed
  responses (file downloads), generic upstream errors (no internal details), security headers.
* Client address: the TCP peer; a forwarded-for value is used only if GATEWAY_TRUST_XFF_FROM lists the peer
  (e.g. 127.0.0.1 when Tailscale Funnel is the only thing that can reach this port) – off by default.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import re
import uuid

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from .allowlist import PREFIX, match

UPSTREAM = os.environ.get("GATEWAY_UPSTREAM", "http://127.0.0.1:8000").rstrip("/")
MAX_JSON = int(os.environ.get("MAX_JSON_BODY_BYTES", str(1024 * 1024)))
MAX_UPLOAD = int(os.environ.get("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))) + 256 * 1024
TIMEOUT_S = float(os.environ.get("GATEWAY_UPSTREAM_TIMEOUT_S", "130"))
MAX_CONCURRENT = int(os.environ.get("GATEWAY_MAX_CONCURRENT", "64"))
MAX_PATH, MAX_QUERY = 512, 2048
TRUST_XFF_FROM = {p.strip() for p in os.environ.get("GATEWAY_TRUST_XFF_FROM", "").split(",") if p.strip()}
UPLOAD_RX = re.compile(r"^/api/v1/documents(/[^/]+/replace)?$")

# headers never forwarded upstream (hop-by-hop + anything that could spoof identity or reach internals)
DROP_REQ = {"host", "connection", "keep-alive", "proxy-authorization", "proxy-connection", "te", "trailer",
            "transfer-encoding", "upgrade", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
            "x-forwarded-port", "forwarded", "x-real-ip", "x-ps-client-ip", "x-ps-gateway-key", "x-quiesce-token",
            "content-length", "cookie"}
DROP_RESP = {"connection", "keep-alive", "transfer-encoding", "content-length", "server", "date"}
SEC_HEADERS = {"x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": "no-referrer",
               "strict-transport-security": "max-age=31536000",
               "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()"}
BAD_RAW = re.compile(r"%(2[eEfF]|5[cC]|25|00)|\\|//|/\.{1,2}(/|$)|[^\x21-\x7e]")

_sem: asyncio.Semaphore | None = None
_client: httpx.AsyncClient | None = None


def _err(status: int, code: str, message: str) -> JSONResponse:
    r = JSONResponse({"code": code, "message": message, "correlationId": f"gw-{uuid.uuid4().hex[:12]}"},
                     status_code=status)
    for k, v in SEC_HEADERS.items():
        r.headers[k] = v
    r.headers["cache-control"] = "no-store"
    return r


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    # Stage 13 Phase I (verified on the live Funnel): Funnel REPLACES X-Forwarded-For with the visitor address
    # (a forged value from the client is discarded) and marks its requests with Tailscale-Funnel-Request.
    if peer in TRUST_XFF_FROM and request.headers.get("tailscale-funnel-request"):
        xff = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        try:
            return str(ipaddress.ip_address(xff))
        except ValueError:
            pass
    return peer


def check_path(raw_path: str, query: str) -> str | None:
    """Returns an error message or None. Works on the RAW (still percent-encoded) path."""
    if len(raw_path) > MAX_PATH or len(query) > MAX_QUERY:
        return "Request URL too long."
    if BAD_RAW.search(raw_path):
        return "Malformed path."
    if any(c in query for c in "\r\n\x00"):
        return "Malformed query."
    return None


async def _proxy(request: Request) -> Response:
    raw = request.scope.get("raw_path", b"").decode("latin-1") or request.url.path
    raw_path = raw.split("?", 1)[0]
    query = request.scope.get("query_string", b"").decode("latin-1")
    if raw_path == "/healthz":
        return _err(200, "ok", "ok") if request.method in ("GET", "HEAD") else _err(405, "method_not_allowed", "")
    problem = check_path(raw_path, query)
    if problem:
        return _err(400, "bad_request", problem)
    if not raw_path.startswith(PREFIX + "/") or match(request.method, raw_path) is None:
        return _err(404, "not_found", "Not found.")

    limit = MAX_UPLOAD if UPLOAD_RX.match(raw_path) and request.method == "POST" else MAX_JSON
    declared = request.headers.get("content-length")
    if declared and (not declared.isdigit() or int(declared) > limit):
        return _err(413, "payload_too_large", "The request is too large.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return _err(413, "payload_too_large", "The request is too large.")

    headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQ}
    headers["x-ps-client-ip"] = _client_ip(request)
    from app.security import gateway_key

    key = gateway_key()
    if key:
        headers["x-ps-gateway-key"] = key
    url = f"{UPSTREAM}{raw_path}" + (f"?{query}" if query else "")

    assert _sem is not None
    try:
        await asyncio.wait_for(_sem.acquire(), timeout=5)
    except asyncio.TimeoutError:
        return _err(503, "busy", "The server is busy. Please try again shortly.")
    try:
        assert _client is not None
        upstream = await _client.send(_client.build_request(request.method, url, headers=headers,
                                                            content=bytes(body)), stream=True)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        _sem.release()
        return _err(503, "service_unavailable", "The PharmaSentinel server is not running right now.")
    except httpx.TimeoutException:
        _sem.release()
        return _err(504, "request_timeout", "The server took too long to answer.")
    except httpx.HTTPError:
        _sem.release()
        return _err(502, "bad_gateway", "The server could not be reached.")

    out_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in DROP_RESP}
    for k, v in SEC_HEADERS.items():
        out_headers.setdefault(k, v)

    async def body_iter():
        try:
            async for part in upstream.aiter_raw():
                yield part
        finally:
            await upstream.aclose()
            _sem.release()

    return StreamingResponse(body_iter(), status_code=upstream.status_code, headers=out_headers)


async def _startup() -> None:
    global _client, _sem
    _sem = asyncio.Semaphore(MAX_CONCURRENT)
    _client = httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_S, connect=5.0), follow_redirects=False,
                                trust_env=False)


async def _shutdown() -> None:
    if _client is not None:
        await _client.aclose()


@contextlib.asynccontextmanager
async def _lifespan(_app):
    await _startup()
    try:
        yield
    finally:
        await _shutdown()


METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
app = Starlette(routes=[Route("/{path:path}", _proxy, methods=METHODS)], lifespan=_lifespan)


def main() -> None:
    import uvicorn

    host = os.environ.get("GATEWAY_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise SystemExit("The gateway must listen on loopback only; the tunnel connects to it locally.")
    from app.security import gateway_key

    if not gateway_key():
        raise SystemExit("No gateway key (PHARMA_GATEWAY_KEY_FILE / PHARMA_GATEWAY_SHARED_KEY) - use scripts/start-public.ps1.")
    uvicorn.run(app, host=host, port=int(os.environ.get("GATEWAY_PORT", "8088")), proxy_headers=False,
                server_header=False, date_header=False, log_level="info", access_log=True)


if __name__ == "__main__":
    main()
