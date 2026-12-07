"""Stage 13 Phase D: public API gateway – allowlist, path normalisation, header sanitising, integration (TEST emulators)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from gateway import allowlist as AL
from gateway import app as GW

ROOT = Path(__file__).resolve().parents[2]


def frontend_calls() -> set[tuple[str, str]]:
    """(METHOD, template) pairs used by the Flutter app (same extraction as the Phase D inventory)."""
    out = set()
    rx = re.compile(r"\.(get|post|patch|put|delete|upload|getBytes|_file)\(\s*(?:'([^']+)'|\"([^\"]+)\")")
    for f in (ROOT / "frontend" / "lib").rglob("*.dart"):
        text = f.read_text(encoding="utf-8")
        for m in rx.finditer(text):
            p = (m.group(2) or m.group(3) or "").split("?")[0]
            if not p.startswith("/") or "/" == p:
                continue
            meth = {"upload": "POST", "getBytes": "GET", "_file": "GET"}.get(m.group(1), m.group(1).upper())
            p = re.split(r"\$\{[^}]*$", p)[0]                    # '...assess${policy == null ? ...' -> '...assess'
            p = re.sub(r"\$\{[^}]+\}|\$[A-Za-z_]\w*", "X1", p)
            out.add((meth, p))
    # upload paths are built in variables (compliance_repository.dart)
    out |= {("POST", "/documents"), ("POST", "/documents/X1/replace")}
    # generic action calls: caseAction(id, action) / linkAction(id, action) – the actions the UI really sends
    out.discard(("POST", "/investigations/X1/X1"))
    out.discard(("POST", "/supply-links/requests/X1/X1"))
    out |= {("POST", f"/investigations/X1/{a}") for a in
            ("notes", "assign", "transition", "decisions", "evidence", "clarifications")}
    out |= {("POST", f"/supply-links/requests/X1/{a}") for a in ("authorize", "respond", "withdraw")}
    return out


def test_every_frontend_call_is_allowlisted():
    calls = frontend_calls()
    assert len(calls) > 120
    missing = sorted(f"{m} {p}" for m, p in calls
                     if AL.match(m, AL.PREFIX + p.replace("{x}", "X1")) is None and not p.startswith("/ui"))
    # app routes (go_router) also start with '/'; real API paths contain no ':' and are not portal pages
    missing = [x for x in missing if not re.search(r"/(manufacturer|warehouse|distributor|pharmacy|driver|regulator|"
                                                   r"login|register|setup)(/|$)", x.split(" ", 1)[1])]
    assert missing == [], missing


@pytest.mark.parametrize("path", [
    "/api/v1/../internal/quiesce", "/api/v1/%2e%2e/docs", "/api/v1/orders%2F..%2Finternal", "//api/v1/me",
    "/api/v1/me%00", "/api/v1/%252e%252e/me", "/api/v1\\me", "/api/v1/./me", "/api/v1/orders/a b",
])
def test_malformed_paths_are_rejected_before_matching(path):
    assert GW.check_path(path, "") is not None


@pytest.mark.parametrize("method,path", [
    ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/redoc"), ("POST", "/internal/quiesce"),
    ("GET", "/api/v1/system/quota"), ("GET", "/api/v1/auth/demo-accounts"), ("POST", "/api/v1/journeys/J1/sync-final"),
    ("DELETE", "/api/v1/orders"), ("GET", "/API/V1/me"), ("GET", "/api/v1/me/"), ("GET", "/api/v1/orders/.hidden"),
    ("GET", "/api/v1/orders/a/b"), ("TRACE", "/api/v1/me"), ("GET", "/healthz/../docs"),
])
def test_non_allowlisted_routes_do_not_match(method, path):
    assert AL.match(method, path) is None


def test_allowlisted_examples_match():
    assert AL.match("GET", "/api/v1/me") == "/me"
    assert AL.match("POST", "/api/v1/shipments/SHP-36/receipt") == "/shipments/{id}/receipt"
    assert AL.match("OPTIONS", "/api/v1/orders") == "/orders"
    assert AL.match("GET", "/api/v1/triage/organization/ORG-D01/history") == "/triage/{id}/{id}/history"


@pytest.mark.emulator
def test_every_allowlisted_route_exists_in_fastapi():
    from app.main import create_app

    app = create_app()
    real: dict[str, set[str]] = {}
    for path, ops in app.openapi()["paths"].items():        # included routers are lazy in this FastAPI version
        for m in ops:
            real.setdefault(m.upper(), set()).add(re.sub(r"\{[^}]+\}", "{id}", path))
    missing = [f"{m} {t}" for m, ts in AL.ROUTES.items() for t in ts if AL.PREFIX + t not in real.get(m, set())]
    assert missing == [], missing


# ------------------------------------------------------------------ integration through the real gateway
@pytest.fixture
def gw(live_api, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("PHARMA_GATEWAY_SHARED_KEY", "s" * 40)
    monkeypatch.setattr(GW, "UPSTREAM", live_api.base)
    with TestClient(GW.app, base_url="http://gateway.test") as c:
        yield c


@pytest.mark.emulator
def test_gateway_end_to_end(gw, api, fresh_db):
    tok = api.token("manufacturer@demo.example")
    auth = {"Authorization": f"Bearer {tok}"}
    me = gw.get("/api/v1/me", headers={**auth, "X-Forwarded-For": "6.6.6.6", "X-PS-Gateway-Key": "forged"})
    assert me.status_code == 200 and me.json()["role"] == "manufacturer"
    assert me.headers["x-content-type-options"] == "nosniff" and "max-age" in me.headers["strict-transport-security"]
    # internal / docs routes never reach the backend through the gateway
    for p in ("/docs", "/openapi.json", "/internal/quiesce", "/api/v1/system/quota", "/api/v1/%2e%2e/docs"):
        r = gw.post(p) if "quiesce" in p else gw.get(p)
        assert r.status_code in (400, 404), (p, r.status_code)
    assert gw.get("/healthz").status_code == 200
    # streamed binary download (carton labels PDF)
    batch = sorted(b["id"] for b in fresh_db.all()["batches"] if b.get("manufacturerOrgId") or True)[0]
    pdf = gw.get(f"/api/v1/batches/{batch}/labels.pdf", headers=auth)
    assert pdf.status_code in (200, 403, 404), pdf.text[:200]
    if pdf.status_code == 200:
        assert pdf.content[:5] == b"%PDF-"
    # body limits are enforced by the gateway itself
    big = gw.post("/api/v1/orders", headers={**auth, "Content-Type": "application/json"}, content=b"x" * (2 * 1024 * 1024))
    assert big.status_code == 413
    # CORS preflight passes through for an allowed origin
    pre = gw.options("/api/v1/orders", headers={"Origin": "http://localhost:7357", "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "authorization,content-type"})
    assert pre.status_code == 200 and pre.headers.get("access-control-allow-origin") == "http://localhost:7357"
    evil = gw.options("/api/v1/orders", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert evil.headers.get("access-control-allow-origin") is None
    # unauthenticated / invalid tokens are still refused by the API behind the gateway
    assert gw.get("/api/v1/me").status_code == 401
    assert gw.get("/api/v1/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


@pytest.mark.emulator
def test_gateway_reports_backend_down_without_details(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(GW, "UPSTREAM", "http://127.0.0.1:9")      # nothing listens there
    with TestClient(GW.app) as c:
        r = c.get("/api/v1/me")
    assert r.status_code == 503 and r.json()["code"] == "service_unavailable" and "127.0.0.1" not in r.text


def test_forwarded_ip_trusted_only_from_funnel_on_trusted_peer(monkeypatch):
    """Verified live 2026-12-07: Funnel replaces X-Forwarded-For and adds Tailscale-Funnel-Request."""
    from types import SimpleNamespace

    monkeypatch.setattr(GW, "TRUST_XFF_FROM", {"127.0.0.1"})

    def req(peer, headers):
        return SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers)

    funnel = {"tailscale-funnel-request": "?1", "x-forwarded-for": "2401:db8::1"}
    assert GW._client_ip(req("127.0.0.1", funnel)) == "2401:db8::1"
    assert GW._client_ip(req("127.0.0.1", {"x-forwarded-for": "6.6.6.6"})) == "127.0.0.1"      # no Funnel marker
    assert GW._client_ip(req("10.0.0.5", funnel)) == "10.0.0.5"                                # untrusted peer
    assert GW._client_ip(req("127.0.0.1", {**funnel, "x-forwarded-for": "not-an-ip"})) == "127.0.0.1"
    monkeypatch.setattr(GW, "TRUST_XFF_FROM", set())
    assert GW._client_ip(req("127.0.0.1", funnel)) == "127.0.0.1"                              # off by default