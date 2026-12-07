"""Stage 13 Phase E: security matrix sent THROUGH the allowlist gateway to a real API on the TEST emulators.

Every request goes gateway -> FastAPI -> test Auth/Firestore emulators. Nothing here touches the cloud or any chain.
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import replace

import httpx
import pytest

from gateway import app as GW

pytestmark = pytest.mark.emulator

MFG, WH, DIST, PHARM, REG = ("manufacturer@demo.example", "warehouse@demo.example", "distributor@demo.example",
                             "pharmacy@demo.example", "regulator@demo.example")
AUTH = f"http://{os.environ['FIREBASE_AUTH_EMULATOR_HOST']}/identitytoolkit.googleapis.com/v1"


@pytest.fixture
def gw(live_api, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("PHARMA_GATEWAY_SHARED_KEY", "k" * 40)
    monkeypatch.setattr(GW, "UPSTREAM", live_api.base)
    with TestClient(GW.app, base_url="http://gateway.test") as c:
        yield c


def b(tok):
    return {"Authorization": f"Bearer {tok}"}


def code(r, status, c=None):
    assert r.status_code == status, (r.status_code, r.text[:300])
    if c:
        body = r.json()
        assert body["code"] == c, body
        assert body.get("correlationId"), "errors carry a correlation id"
        assert "Traceback" not in r.text and "C:\\" not in r.text, "no internal details leak"


def sign_up(email, password="Test-only-123!"):
    r = httpx.post(f"{AUTH}/accounts:signUp", params={"key": "demo-local-key"},
                   json={"email": email, "password": password, "returnSecureToken": True})
    r.raise_for_status()
    return r.json()


def test_authentication_states_through_gateway(gw, api, fresh_db, monkeypatch):
    from app import auth as A
    from app.firebase import auth_client, db, settings

    # missing / malformed / expired tokens
    code(gw.get("/api/v1/dashboard"), 401, "unauthenticated")
    code(gw.get("/api/v1/dashboard", headers=b("not-a-token")), 401, "invalid_token")

    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    now = int(time.time())
    claims = {"iss": "https://securetoken.google.com/demo-pharmasentinel-ai", "aud": "demo-pharmasentinel-ai",
              "auth_time": now - 7200, "user_id": "USR-M01", "sub": "USR-M01", "iat": now - 7200, "exp": now - 3600,
              "firebase": {"sign_in_provider": "password"}}
    code(gw.get("/api/v1/dashboard", headers=b(f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims)}.")), 401,
         "token_expired")

    # disabled login with a still-valid token, suspended profile
    dist_tok = api.token(DIST)
    auth_client().update_user("USR-D01", disabled=True)
    code(gw.get("/api/v1/dashboard", headers=b(dist_tok)), 403, "account_suspended")
    db().collection("users").document("USR-P01").update({"status": "suspended"})
    code(gw.get("/api/v1/dashboard", headers=b(api.token(PHARM))), 403, "account_suspended")

    # unverified e-mail (production rule switched on for this test only)
    strict = replace(settings(), require_email_verified=True)
    with monkeypatch.context() as m:
        m.setattr(A, "settings", lambda: strict)
        u = sign_up("matrix.unverified@demo.example")
        code(gw.post("/api/v1/users/register", headers=b(u["idToken"]),
                     json={"role": "pharmacy", "displayName": "Unverified Shop", "details": {}}), 403,
             "email_unverified")
        assert fresh_db.get("users", u["localId"]) is None

    # pending account (registered, not yet approved by the regulator)
    p = sign_up("matrix.pending@demo.example")
    r = gw.post("/api/v1/users/register", headers=b(p["idToken"]),
                json={"role": "distributor", "displayName": "Pending Co", "details": {}})
    code(r, 201)
    code(gw.get("/api/v1/dashboard", headers=b(p["idToken"])), 403, "account_pending")
    code(gw.post("/api/v1/orders", headers=b(p["idToken"]),
                 json={"clientRequestId": "m1", "sellerOrgId": "ORG-W01",
                       "items": [{"productId": "PRD-01", "requestedUnits": 10}]}), 403, "account_pending")
    # self-promotion to regulator is impossible
    q = sign_up("matrix.boss@demo.example")
    code(gw.post("/api/v1/users/register", headers=b(q["idToken"]),
                 json={"role": "regulator", "displayName": "Boss", "details": {}}), 403, "forbidden")


def test_role_and_organisation_isolation_through_gateway(gw, api, fresh_db):
    body = {"clientRequestId": "x", "productId": "PRD-01", "batchNumber": "X-1", "manufacturedOn": "2026-11-28",
            "expiresOn": "2028-01-01", "totalUnits": 100, "cartonUnits": [100]}
    code(gw.post("/api/v1/batches", headers=b(api.token("driver2@demo.example")), json=body), 403, "forbidden")
    code(gw.post("/api/v1/batches", headers=b(api.token(MFG)), json={**body, "organizationId": "ORG-M02"}), 400,
         "validation_failed")
    code(gw.get("/api/v1/shipments/SHP-02/receipt", headers=b(api.token(DIST))), 404, "not_found")
    code(gw.get("/api/v1/batches/BAT-01", headers=b(api.token(PHARM))), 404, "not_found")
    code(gw.patch("/api/v1/alerts/ALT-01", headers=b(api.token(WH)), json={"status": "acknowledged"}), 403, "forbidden")
    code(gw.get("/api/v1/heatmap", headers=b(api.token(MFG))), 403, "forbidden")
    code(gw.get("/api/v1/heatmap", headers=b(api.token(REG))), 200)


def test_request_shape_attacks_through_gateway(gw, api, fresh_db):
    auth = b(api.token(MFG))
    # oversized JSON (gateway refuses before the API)
    code(gw.post("/api/v1/orders", headers={**auth, "Content-Type": "application/json"},
                 content=b"{" + b" " * (2 * 1024 * 1024) + b"}"), 413)
    # malformed JSON -> clean validation error, no stack trace
    r = gw.post("/api/v1/orders", headers={**auth, "Content-Type": "application/json"}, content=b"{not json")
    assert r.status_code in (400, 422) and "Traceback" not in r.text
    # malformed upload: wrong type / not multipart
    up = gw.post("/api/v1/documents", headers=auth, files={"file": ("x.exe", b"MZ\x90\x00", "application/x-msdownload")},
                 data={"metadata": "{}"})
    assert up.status_code in (400, 403, 404, 405, 413, 415, 422), up.status_code
    assert "Traceback" not in up.text
    # path tricks and unknown routes never reach the API
    for path in ("/api/v1/../docs", "/api/v1/%2e%2e/openapi.json", "/api/v1/me%00", "/api/v1//me", "/internal/quiesce",
                 "/api/v1/system/quota", "/redoc", "/api/v1/does-not-exist"):
        r = gw.get(path)
        assert r.status_code in (400, 404, 405), (path, r.status_code)
    # forged gateway / forwarding headers from the client are stripped (the API still sees a normal request)
    r = gw.get("/api/v1/me", headers={**auth, "X-PS-Gateway-Key": "forged", "X-PS-Client-IP": "1.2.3.4",
                                       "X-Forwarded-For": "1.2.3.4", "Forwarded": "for=1.2.3.4"})
    code(r, 200)
    # wrong HTTP method on an allowlisted path
    assert gw.delete("/api/v1/me", headers=auth).status_code in (404, 405)


def test_cors_through_gateway(gw):
    ok = gw.options("/api/v1/me", headers={"Origin": "http://localhost:7357", "Access-Control-Request-Method": "GET",
                                            "Access-Control-Request-Headers": "authorization"})
    assert ok.status_code == 200 and ok.headers.get("access-control-allow-origin") == "http://localhost:7357"
    for origin in ("https://evil.example", "null", "http://localhost.evil.example"):
        r = gw.options("/api/v1/me", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
        assert r.headers.get("access-control-allow-origin") is None, origin
    assert gw.get("/api/v1/me", headers={"Origin": "https://evil.example"}).headers.get(
        "access-control-allow-origin") is None
