"""Stage 13 Phase C: API abuse protection (rate limits, body limits, timeouts, security headers, quota priority).

TRUST BOUNDARY
* The backend listens on 127.0.0.1 only. A tunnel / reverse proxy makes EVERY external request look local, so the
  peer address "127.0.0.1" is never treated as trusted by itself.
* Forwarding headers (X-Forwarded-For, Forwarded, X-Real-IP) are IGNORED. The client address is taken from
  `X-PS-Client-IP` only when the request also carries `X-PS-Gateway-Key` equal to the secret in the environment
  variable PHARMA_GATEWAY_SHARED_KEY (set by the launcher for the gateway and the API). Otherwise the TCP peer is used.
* Rate limits are in-memory per process (one API process) – they reset on restart. They are abuse protection, not
  billing control (quota budgets live in app.quota).
"""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import os
import re
import threading
import time

from starlette.responses import JSONResponse

from .errors import ApiError, correlation_id


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# Token buckets: (capacity, window seconds) -> refill = capacity / window. Every authenticated request costs at least
# one Firestore read (profile), so the DAILY caps keep a single account / address from draining the Spark read quota.
LIMITS = {
    # Per-IP is a coarse flood guard only: several sessions can share one address (a demo laptop, or ALL public
    # traffic while the Funnel forwarded-IP behaviour is unconfirmed). Stage 13 Phase E measured 193 refusals at
    # 120/min in the 6-session browser regression -> 600/min. Per-user (120/min) is the main per-person limit.
    "ip": (_env_int("RATE_LIMIT_IP_PER_MIN", 600), 60),
    "ip_day": (_env_int("RATE_LIMIT_IP_PER_DAY", 60000), 86400),
    "user": (_env_int("RATE_LIMIT_USER_PER_MIN", 120), 60),
    "user_day": (_env_int("RATE_LIMIT_USER_PER_DAY", 4000), 86400),
    "global": (_env_int("RATE_LIMIT_GLOBAL_PER_MIN", 1500), 60),
    "expensive": (_env_int("RATE_LIMIT_EXPENSIVE_PER_MIN", 10), 60),
    "register": (_env_int("RATE_LIMIT_REGISTER_PER_HOUR", 5), 3600),
}
JSON_BODY_LIMIT = _env_int("MAX_JSON_BODY_BYTES", 1024 * 1024)            # 1 MiB for ordinary requests
UPLOAD_OVERHEAD = 256 * 1024                                              # multipart framing on top of MAX_UPLOAD_BYTES
REQUEST_TIMEOUT_S = float(os.environ.get("REQUEST_TIMEOUT_S", "120"))

API = "/api/v1"
UPLOAD_PATHS = re.compile(r"^/api/v1/documents(/[^/]+/replace)?$")
EXPENSIVE = re.compile(r"^/api/v1/(documents(/[^/]+/replace)?|intel/.*|ledger/verify|assessment-jobs/[^/]+/retry|"
                       r"documents/expiry-check|reports/.*|onboarding/submit)$")
REGISTER = re.compile(r"^/api/v1/users/register$")
# Custody-completing and safety operations keep working under quota pressure (see app.quota).
CRITICAL = re.compile(r"^/api/v1/(shipments/[^/]+/receipt|deliveries/[^/]+/confirm|pickups/[^/]+/confirm|"
                      r"dispensing|quality-holds/[^/]+/decision|alerts/[^/]+)$")
FORWARD_HEADERS = (b"x-forwarded-for", b"forwarded", b"x-real-ip", b"x-ps-client-ip", b"x-ps-gateway-key")


class _Bucket:
    __slots__ = ("tokens", "stamp")

    def __init__(self, cap: float, now: float) -> None:
        self.tokens = cap
        self.stamp = now


class RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._b: dict[tuple[str, str], _Bucket] = {}
        self._last_gc = time.monotonic()

    def _take(self, kind: str, key: str) -> float:
        """Returns 0 when allowed, else seconds to wait."""
        capacity, window = LIMITS[kind]
        cap, rate = max(1.0, float(capacity)), float(capacity) / float(window)
        now = time.monotonic()
        with self._lock:
            if now - self._last_gc > 300:
                self._b = {k: v for k, v in self._b.items() if now - v.stamp < 600}
                self._last_gc = now
            b = self._b.get((kind, key))
            if b is None:
                b = self._b[(kind, key)] = _Bucket(cap, now)
            b.tokens = min(cap, b.tokens + max(0.0, now - b.stamp) * rate)
            b.stamp = now
            if b.tokens >= 1.0:
                b.tokens -= 1.0
                return 0.0
            return (1.0 - b.tokens) / rate if rate > 0 else 3600.0

    def check_request(self, ip: str, path: str) -> float:
        for kind, key in (("global", "*"), ("ip", ip), ("ip_day", ip)):
            wait = self._take(kind, key)
            if wait:
                return wait
        if EXPENSIVE.match(path):
            wait = self._take("expensive", ip)
            if wait:
                return wait
        if REGISTER.match(path):
            return self._take("register", ip)
        return 0.0

    def hit_user(self, uid: str) -> None:
        wait = self._take("user", uid) or self._take("user_day", uid)
        if wait:
            raise ApiError("rate_limited", f"Too many requests from this account. Wait {int(wait) + 1} s.")

    def reset(self) -> None:
        with self._lock:
            self._b.clear()


limiter = RateLimiter()


def _header(scope, name: bytes) -> str:
    for k, v in scope.get("headers") or []:
        if k == name:
            return v.decode("latin-1")
    return ""


def gateway_key() -> str:
    """Shared secret between gateway and API: PHARMA_GATEWAY_SHARED_KEY, or the file PHARMA_GATEWAY_KEY_FILE
    (preferred – keeps the secret off process command lines). Empty = never trust gateway headers."""
    key = os.environ.get("PHARMA_GATEWAY_SHARED_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PHARMA_GATEWAY_KEY_FILE", "").strip()
    if path:
        try:
            with open(path, encoding="utf-8") as fh:
                k = fh.read().strip()
            return k if len(k) >= 32 else ""
        except OSError:
            return ""
    return ""


def client_ip(scope) -> str:
    """The rate-limit identity. Forwarded headers are trusted ONLY with the gateway's shared secret."""
    peer = (scope.get("client") or ("unknown", 0))[0]
    key = gateway_key()
    sent = _header(scope, b"x-ps-gateway-key")
    if key and sent and hmac.compare_digest(key, sent):
        claimed = _header(scope, b"x-ps-client-ip").strip()
        try:
            return str(ipaddress.ip_address(claimed))
        except ValueError:
            return f"gateway-unknown:{peer}"
    return peer


def is_direct_local(scope) -> bool:
    """True only for a request made DIRECTLY on this machine (loopback peer AND no proxy/gateway headers)."""
    peer = (scope.get("client") or ("", 0))[0]
    if peer not in ("127.0.0.1", "::1"):
        return False
    return not any(k in FORWARD_HEADERS for k, _ in scope.get("headers") or [])


def _error(status: int, code: str, message: str, retry_after: float | None = None) -> JSONResponse:
    headers = {"X-Correlation-Id": correlation_id.get()}
    if retry_after:
        headers["Retry-After"] = str(int(retry_after) + 1)
    return JSONResponse(status_code=status, headers=headers,
                        content={"code": code, "message": message, "correlationId": correlation_id.get()})


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class _BodyTooLarge(Exception):
    pass


class SecurityMiddleware:
    """Pure ASGI middleware: body limits (also for chunked uploads), rate limits, timeout, headers, quota priority."""

    def __init__(self, app, *, max_upload_bytes: int, production: bool) -> None:
        self.app = app
        self.max_upload = max_upload_bytes + UPLOAD_OVERHEAD
        self.production = production

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        limit = self.max_upload if UPLOAD_PATHS.match(path) and method in ("POST", "PUT") else JSON_BODY_LIMIT

        if method != "OPTIONS":
            wait = limiter.check_request(client_ip(scope), path)
            if wait:
                return await _error(429, "rate_limited", "Too many requests. Please wait a moment and try again.",
                                    wait)(scope, receive, send)

        declared = _header(scope, b"content-length")
        if declared:
            try:
                if int(declared) > limit:
                    return await _error(413, "payload_too_large",
                                        f"The request is too large (limit {limit // 1024} KiB).")(scope, receive, send)
            except ValueError:
                return await _error(400, "validation_failed", "Invalid Content-Length.")(scope, receive, send)

        seen = 0

        async def limited_receive():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    raise _BodyTooLarge()
            return msg

        started = False

        async def send_with_headers(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = list(message.get("headers") or [])
                present = {k.lower() for k, _ in headers}
                for k, v in SECURITY_HEADERS.items():
                    if k.lower().encode() not in present:
                        headers.append((k.encode(), v.encode()))
                if path.startswith(API) and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
                if self.production:
                    headers.append((b"strict-transport-security", b"max-age=31536000"))
                    if b"content-security-policy" not in present:
                        headers.append((b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"))
                message = {**message, "headers": headers}
            await send(message)

        from .quota import priority

        level = "critical" if CRITICAL.match(path) else "normal"
        seg = path[len(API):].strip("/").split("/", 1)[0] if path.startswith(API) else path.strip("/") or "root"
        try:
            with priority(level, f"api:{seg[:32]}"):
                await asyncio.wait_for(self.app(scope, limited_receive, send_with_headers), REQUEST_TIMEOUT_S)
        except _BodyTooLarge:
            if not started:
                await _error(413, "payload_too_large", "The request body is too large.")(scope, receive, send)
        except asyncio.TimeoutError:
            if not started:
                await _error(504, "request_timeout", "The server took too long. If this was an operation, check "
                                                     "before repeating it.")(scope, receive, send)
