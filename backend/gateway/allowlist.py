"""Public API allowlist (Stage 13 Phase D).

ONLY these (method, path template) pairs are forwarded from the public gateway to FastAPI (prefix /api/v1).
Derived from the Flutter app's real calls (frontend/lib/repositories). `{id}` = exactly ONE path segment of safe
characters. Anything not listed – /docs, /redoc, /openapi.json, /internal/*, /system/quota, /auth/demo-accounts,
/journeys/{id}/sync-final, test helpers – is answered 404 by the gateway itself and never reaches the backend.
Tests: tests/test_stage13_gateway.py checks (a) every frontend call is allowed, (b) every entry exists in FastAPI.
"""

from __future__ import annotations

import re

ROUTES: dict[str, tuple[str, ...]] = {
    "GET": (
        "/me", "/reference-data", "/dashboard", "/system/status", "/alerts", "/audit", "/notifications",
        "/account-applications", "/account-applications/{id}", "/assessment-jobs",
        "/batches", "/batches/{id}", "/batches/eligibility", "/batches/{id}/labels.pdf", "/batches/{id}/qr.png",
        "/packages/{id}/label.pdf", "/packages/{id}/qr.png", "/packages/{id}/trace",
        "/catalogue/products", "/catalogue/products/{id}", "/clarifications/mine", "/compliance/{id}/compare",
        "/deliveries/{id}", "/dispensing", "/dispensing/stock",
        "/documents", "/documents/{id}", "/documents/types", "/documents/{id}/file",
        "/drivers/me/work", "/facilities/mine", "/heatmap",
        "/intel/assessments", "/intel/compliance", "/intel/compliance/{id}", "/intel/compliance/{id}/history",
        "/intel/findings", "/intel/findings/{id}", "/intel/graph", "/intel/models", "/intel/ocr", "/intel/overview",
        "/inventory", "/inventory/cartons", "/investigations", "/investigations/{id}",
        "/ledger/blocks/{id}", "/ledger/events", "/ledger/events/{id}", "/ledger/evidence", "/ledger/status",
        "/ledger/timeline/{id}", "/ledger/tx/{id}",
        "/onboarding", "/orders", "/orders/{id}", "/orders/{id}/reservation-plan", "/organizations",
        "/patients", "/patients/{id}", "/pickups/{id}", "/quality-holds", "/registry",
        "/registry/{id}/sample-document", "/regulators", "/reports/{id}", "/setup/checklist",
        "/shipments", "/shipments/{id}/receipt", "/shipments/dispatch-options",
        "/simulation/journeys", "/simulation/journeys/{id}", "/simulation/journeys/{id}/live",
        "/simulation/network", "/simulation/sensors",
        "/suppliers", "/suppliers/{id}/quote", "/supply-links", "/supply-links/candidates",
        "/surveillance/map", "/surveillance/regions", "/surveillance/states/{id}", "/surveillance/summary",
        "/telemetry", "/transport-requests", "/transport-requests/{id}",
        "/triage", "/triage/{id}/{id}/history", "/triage/escalated",
    ),
    "POST": (
        "/users/register", "/onboarding/submit", "/identity-confirmations",
        "/account-applications/{id}/decision",
        "/batches", "/catalogue/products", "/catalogue/products/{id}/status",
        "/clarifications/{id}/respond", "/clarifications/{id}/review",
        "/deliveries/{id}/confirm", "/deliveries/{id}/discrepancies", "/deliveries/{id}/scans",
        "/dispensing", "/dispensing/preview",
        "/documents", "/documents/{id}/replace", "/documents/{id}/review", "/documents/{id}/start-review",
        "/documents/expiry-check",
        "/intel/assessments/reassess", "/intel/compliance/{id}/assess", "/intel/graph/recompute",
        "/intel/ocr/{id}/retry",
        "/investigations", "/investigations/{id}/assign", "/investigations/{id}/clarifications",
        "/investigations/{id}/decisions", "/investigations/{id}/evidence", "/investigations/{id}/notes",
        "/investigations/{id}/transition",
        "/ledger/verify", "/notifications/read-all",
        "/orders", "/orders/{id}/review", "/patients",
        "/pickups/{id}/confirm", "/pickups/{id}/discrepancies", "/pickups/{id}/scans",
        "/prescriptions/check", "/quality-holds/{id}/decision", "/registry",
        "/shipments/{id}/receipt", "/shipments/{id}/scans", "/shipments/dispatch",
        "/simulation/journeys/{id}/commands", "/simulation/journeys/{id}/issues", "/simulation/sensors/{id}/scenario",
        "/supply-links/{id}/deactivate", "/supply-links/requests",
        "/supply-links/requests/{id}/authorize", "/supply-links/requests/{id}/respond",
        "/supply-links/requests/{id}/withdraw",
        "/transport-requests/{id}/accept", "/triage/action",
        # Stage 13 Phase E review: /assessment-jobs/{id}/retry removed - not used by the web app (local only)
    ),
    "PATCH": (
        "/alerts/{id}", "/catalogue/products/{id}", "/drivers/me/availability", "/facilities/{id}",
        "/intel/findings/{id}", "/me", "/notifications/{id}", "/patients/{id}", "/registry/{id}", "/trucks/me",
    ),
    "PUT": ("/onboarding/profile",),
    "DELETE": ("/deliveries/{id}/scans", "/pickups/{id}/scans", "/shipments/{id}/scans"),
}

PREFIX = "/api/v1"
SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._~@:+-]{0,127}"     # one segment, no '%', no '/', no leading '.'


def _compile(t: str) -> re.Pattern:
    parts = [SEGMENT if p == "{id}" else re.escape(p) for p in t.strip("/").split("/")]
    return re.compile("^" + re.escape(PREFIX) + "/" + "/".join(parts) + "$")


COMPILED: dict[str, list[tuple[str, re.Pattern]]] = {m: [(t, _compile(t)) for t in ts] for m, ts in ROUTES.items()}


def match(method: str, path: str) -> str | None:
    """Returns the matching template or None. OPTIONS (CORS preflight) is allowed for any allowlisted path."""
    methods = list(COMPILED) if method == "OPTIONS" else [method]
    for m in methods:
        for t, rx in COMPILED.get(m, ()):
            if rx.match(path):
                return t
    return None


def allowed_methods(path: str) -> list[str]:
    return [m for m, items in COMPILED.items() if any(rx.match(path) for _, rx in items)]
