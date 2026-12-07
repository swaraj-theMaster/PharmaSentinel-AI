"""API + Auth emulator + Firestore emulator integration tests (real HTTP server)."""

import base64
import json
import os
import time

import httpx
import pytest

from tests.conftest import Api

pytestmark = pytest.mark.emulator

MFG, WH, DIST, PHARM, REG = ("manufacturer@demo.example", "warehouse@demo.example", "distributor@demo.example",
                             "pharmacy@demo.example", "regulator@demo.example")
AUTH = f"http://{os.environ['FIREBASE_AUTH_EMULATOR_HOST']}/identitytoolkit.googleapis.com/v1"


def sign_up(email, password="DemoOnly123!"):
    r = httpx.post(f"{AUTH}/accounts:signUp", params={"key": "demo-local-key"},
                   json={"email": email, "password": password, "returnSecureToken": True})
    r.raise_for_status()
    return r.json()["idToken"]


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def err(r, status, code):
    assert r.status_code == status, (r.status_code, r.text)
    body = r.json()
    assert body["code"] == code, body
    assert body["correlationId"], "every error carries a correlation ID"
    return body


# ------------------------------------------------------------------ authentication


def test_missing_and_invalid_tokens(api: Api):
    err(api.get("/dashboard"), 401, "unauthenticated")
    err(api.get("/dashboard", headers={"Authorization": "Bearer not-a-token"}), 401, "invalid_token")
    err(api.get("/dashboard", headers={"Authorization": "Basic abc"}), 401, "unauthenticated")


def test_expired_token_is_refused(api: Api):
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    now = int(time.time())
    claims = {"iss": "https://securetoken.google.com/demo-pharmasentinel-ai", "aud": "demo-pharmasentinel-ai",
              "auth_time": now - 7200, "user_id": "USR-M01", "sub": "USR-M01", "iat": now - 7200, "exp": now - 3600,
              "firebase": {"sign_in_provider": "password"}}
    token = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims)}."
    err(api.get("/dashboard", headers=bearer(token)), 401, "token_expired")


def test_demo_login_and_me(api: Api):
    me = api.get("/me", MFG).json()
    assert (me["uid"], me["role"], me["organizationId"], me["status"]) == ("USR-M01", "manufacturer", "ORG-M01",
                                                                           "active")
    assert "password" not in json.dumps(me)
    accounts = api.get("/auth/demo-accounts").json()
    assert len(accounts) == 11 and sum(a["group"] == "main" for a in accounts) == 6


def test_wrong_password_is_rejected_by_auth_emulator(api: Api):
    with pytest.raises(httpx.HTTPStatusError):
        api.token(MFG, "wrong-password")


def test_registration_is_pending_and_never_regulator(api: Api, fresh_db):
    tok = sign_up("new.buyer@demo.example")
    err(api.get("/me", headers=bearer(tok)), 403, "profile_missing")  # login without profile: no privileges
    err(api.get("/dashboard", headers=bearer(tok)), 403, "profile_missing")
    err(api.post("/users/register", headers=bearer(tok), json={"displayName": "Boss", "role": "regulator"}),
        403, "forbidden")
    r = api.post("/users/register", headers=bearer(tok),
                 json={"displayName": "New Buyer (demo)", "role": "distributor", "details": {"org": "X Ltd"}})
    assert r.status_code == 201 and r.json()["status"] == "pending" and r.json()["organizationId"] is None
    err(api.post("/users/register", headers=bearer(tok), json={"displayName": "Again", "role": "pharmacy"}),
        409, "conflict")
    assert api.get("/me", headers=bearer(tok)).json()["status"] == "pending"
    err(api.get("/dashboard", headers=bearer(tok)), 403, "account_pending")
    err(api.post("/orders", headers=bearer(tok), json={"clientRequestId": "x", "sellerOrgId": "ORG-W01",
                                                        "items": [{"productId": "PRD-01", "requestedUnits": 100}]}),
        403, "account_pending")
    assert fresh_db.get("users", api.get("/me", headers=bearer(tok)).json()["uid"])["registration"] == {"org": "X Ltd"}


def test_suspended_and_disabled_accounts(api: Api, fresh_db):
    from app.firebase import auth_client, db

    db().collection("users").document("USR-P01").update({"status": "suspended"})
    err(api.get("/dashboard", PHARM), 403, "account_suspended")
    assert api.get("/me", PHARM).json()["status"] == "suspended"
    api.token(DIST)  # signed in before the login is disabled (a still-valid token)
    auth_client().update_user("USR-D01", disabled=True)
    err(api.get("/dashboard", DIST), 403, "account_suspended")  # the backend re-checks on every request
    with pytest.raises(httpx.HTTPStatusError):
        Api(api.base.rsplit("/api/v1", 1)[0]).token(DIST)  # and new sign-ins are refused by Auth


def test_profile_update(api: Api):
    r = api.patch("/me", MFG, json={"displayName": "Asha K (demo)", "phone": "+91 1"})
    assert r.status_code == 200 and r.json()["displayName"] == "Asha K (demo)"
    err(api.patch("/me", MFG, json={"displayName": "A"}), 400, "validation_failed")


# ------------------------------------------------------------------ authorisation


def test_cross_role_and_cross_org_access(api: Api):
    body = {"clientRequestId": "x", "productId": "PRD-01", "batchNumber": "X-1", "manufacturedOn": "2026-11-28",
            "expiresOn": "2028-01-01", "totalUnits": 100, "cartonUnits": [100]}
    err(api.post("/batches", "driver2@demo.example", json=body), 403, "forbidden")
    err(api.post("/batches", MFG, json={**body, "organizationId": "ORG-M02"}), 400, "validation_failed")
    err(api.get("/shipments/SHP-02/receipt", DIST), 404, "not_found")
    err(api.get("/batches/BAT-01", PHARM), 404, "not_found")
    err(api.patch("/alerts/ALT-01", WH, json={"status": "acknowledged"}), 403, "forbidden")
    err(api.get("/heatmap", MFG), 403, "forbidden")
    assert api.get("/heatmap", REG).status_code == 200
    err(api.post("/orders/ORD-05/review", DIST, json={"clientRequestId": "x", "decision": "reject",
                                                      "reason": "not mine"}), 403, "forbidden")
    err(api.get("/orders/ORD-01", PHARM), 404, "not_found")


def test_every_portal_read_works_for_its_role(api: Api):
    paths = ["/reference-data", "/dashboard", "/alerts", "/audit", "/notifications", "/batches", "/inventory",
             "/orders?direction=purchases", "/orders?direction=sales", "/documents", "/telemetry", "/dispensing",
             "/organizations", "/transport-requests", "/transport-requests?shape=records"]
    for email in [MFG, WH, DIST, PHARM, REG, "driver@demo.example"]:
        for p in paths:
            r = api.get(p, email)
            assert r.status_code == 200, (email, p, r.text)
        for scope in ["incoming", "outgoing", "ownProducts", "ownJourneys", "all"]:
            assert api.get(f"/shipments?scope={scope}", email).status_code == 200
    assert api.get("/drivers/me/work", "driver@demo.example").json()["active"]["shipment"]["id"] == "SHP-01"
    assert api.get("/batches/BAT-01", REG).json()["cartonsByLocation"] == {"On a truck (in transit)": 4,
                                                                           "Bhiwandi Storage Hub": 8}
    kpis = {k["id"]: k["value"] for k in api.get("/dashboard", WH).json()["kpis"]}
    assert kpis["available"] == "600" and kpis["reserved"] == "200"


# ------------------------------------------------------------------ the complete Stage 2 workflow


def test_complete_workflow_over_http(api: Api, fresh_db):
    # A. manufacturer creates a batch
    assert api.get("/batches/eligibility", MFG).json()["eligible"]
    batch = {"clientRequestId": "wf-batch", "productId": "PRD-01", "batchNumber": "trm-2611-d",
             "manufacturedOn": "2026-11-28", "expiresOn": "2028-11-27", "totalUnits": 1000, "cartonUnits": [100] * 10}
    r = api.post("/batches", MFG, json=batch)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["batch"]["id"] == "BAT-05" and created["batch"]["batchNumber"] == "TRM-2611-D"
    assert created["packages"][0]["qrId"] == "QR-PKG-028" and created["batch"]["ledgerTxRef"] is None
    assert api.post("/batches", MFG, json=batch).json() == created  # idempotent replay
    err(api.post("/batches", MFG, json={**batch, "totalUnits": 900, "cartonUnits": [900]}), 409,
        "idempotency_conflict")
    err(api.post("/batches", MFG, json={**batch, "clientRequestId": "wf-batch-2"}), 409, "duplicate_batch_number")
    assert len(fresh_db.where("batches", "manufacturerId", "ORG-M01")) == 5

    # B. dispatch to the warehouse (no driver)
    opts = api.get("/shipments/dispatch-options", MFG).json()
    assert opts["batches"][0]["batch"]["id"] == "BAT-05" and opts["destinations"][0]["id"] == "FAC-W01"
    pkgs = [p["id"] for p in created["packages"]]
    d = api.post("/shipments/dispatch", MFG, json={"clientRequestId": "wf-d", "batchId": "BAT-05",
                                                   "destinationFacilityId": "FAC-W01", "packageIds": pkgs})
    assert d.status_code == 201 and d.json()["shipment"]["id"] == "SHP-07" and d.json()["batchStatus"] == "dispatched"
    err(api.post("/shipments/dispatch", MFG, json={"clientRequestId": "wf-d2", "batchId": "BAT-05",
                                                   "destinationFacilityId": "FAC-W01", "packageIds": pkgs}),
        409, "already_dispatched")

    # C. warehouse scans (duplicate + wrong carton) and receives
    outcomes = [api.post("/shipments/SHP-07/scans", WH, json={"code": c}).json()["attempt"]["outcome"]
                for c in ["QR-PKG-028", "qr-pkg-028", "PKG-001", "BOGUS"]]
    assert outcomes == ["accepted", "duplicate_scan", "unexpected_carton", "unknown_code"]
    for p in pkgs[1:]:
        assert api.post("/shipments/SHP-07/scans", WH, json={"code": p}).status_code == 200
    view = api.get("/shipments/SHP-07/receipt", WH).json()
    assert view["receivable"] and all(l["scanned"] for l in view["expected"]) and len(view["session"]["attempts"]) == 13
    rc = api.post("/shipments/SHP-07/receipt", WH, json={"clientRequestId": "wf-r"})
    assert rc.status_code == 200 and rc.json()["creditedUnits"] == 1000 and rc.json()["shipment"]["status"] == "received"
    err(api.post("/shipments/SHP-07/receipt", WH, json={"clientRequestId": "wf-r2"}), 409, "already_received")
    assert fresh_db.get("packages", "PKG-030")["ownerOrgId"] == "ORG-W01"
    assert fresh_db.get("batches", "BAT-05")["status"] == "at_warehouse"
    assert len(fresh_db.where("scan_events", "shipmentId", "SHP-07")) == 13  # rejected scans kept for audit

    # D. distributor purchase request: whole cartons only, never rounded
    q = api.get("/suppliers/ORG-W01/quote", DIST, params={"productId": "PRD-01", "units": 750}).json()
    assert (q["lowerUnits"], q["higherUnits"], q["exact"]) == (700, 800, False)
    err(api.post("/orders", DIST, json={"clientRequestId": "wf-o1", "sellerOrgId": "ORG-W01",
                                        "items": [{"productId": "PRD-01", "requestedUnits": 750}]}),
        400, "quantity_not_whole_cartons")
    o = api.post("/orders", DIST, json={"clientRequestId": "wf-o2", "sellerOrgId": "ORG-W01",
                                        "items": [{"productId": "PRD-01", "requestedUnits": 800}]})
    assert o.status_code == 201 and o.json()["order"]["id"] == "ORD-06"

    # E. warehouse FEFO review → reservation → transport request
    plan = api.get("/orders/ORD-06/reservation-plan", WH).json()
    ids = [c["packageId"] for c in plan["cartons"]]
    assert ids == [f"PKG-{n:03d}" for n in range(7, 13)] + ["PKG-028", "PKG-029"]  # BAT-01 expires first
    rv = api.post("/orders/ORD-06/review", WH, json={"clientRequestId": "wf-rv", "decision": "accept",
                                                     "plannedPackageIds": ids})
    assert rv.status_code == 200, rv.text
    assert rv.json()["transportRequestId"] == "TRQ-04" and rv.json()["reservationId"] == "RSV-04"

    # F. drivers accept (FIFO): Meena 4, Sunil min(6, 4) = 4, Farah refused
    a1 = api.post("/transport-requests/TRQ-04/accept", "driver3@demo.example", json={"clientRequestId": "wf-a1"})
    a2 = api.post("/transport-requests/TRQ-04/accept", "driver2@demo.example", json={"clientRequestId": "wf-a2"})
    assert (a1.json()["allocatedCartons"], a2.json()["allocatedCartons"]) == (4, 4)
    assert a2.json()["requestStatus"] == "filled" and a2.json()["remainingCartons"] == 0
    err(api.post("/transport-requests/TRQ-04/accept", "driver5@demo.example", json={"clientRequestId": "wf-a3"}),
        409, "request_closed")
    err(api.get("/transport-requests/TRQ-04", "driver5@demo.example"), 404, "not_found")
    work = api.get("/drivers/me/work", "driver3@demo.example").json()
    assert [l["package"]["id"] for l in work["manifest"]] == ids[:4]
    board = api.get("/transport-requests", WH).json()
    trq = next(b for b in board if b["request"]["id"] == "TRQ-04")
    assert [x["allocation"]["packageIds"] for x in trq["allocations"]] == [ids[:4], ids[4:]]
    assert api.get("/orders/ORD-06", DIST).json()["order"]["status"] == "allocated"
    assert all(fresh_db.get("packages", p)["state"] == "reserved" for p in ids)  # acceptance ≠ pickup

    # Side effects: one audit record per operation, notifications to the right people.
    events = api.get("/audit", REG).json()
    assert sum(e["entityId"] == "TRQ-04" and e["action"].startswith("Accepted TRQ-04") for e in events) == 2
    assert any("TRQ-04" in n["targetRoute"] for n in api.get("/notifications", "driver4@demo.example").json())

    # "Browser refresh": a brand-new session (new tokens) sees the same shared data.
    other = Api(api.base.rsplit("/api/v1", 1)[0])
    assert other.get("/orders/ORD-06", WH).json()["order"]["status"] == "allocated"


def test_alert_review_and_notification_read(api: Api):
    r = api.patch("/alerts/ALT-01", REG, json={"status": "acknowledged"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    err(api.patch("/alerts/ALT-01", REG, json={"status": "open"}), 409, "conflict")
    assert api.patch("/notifications/NTF-01", MFG).status_code == 200
    notes = {n["id"]: n["read"] for n in api.get("/notifications", MFG).json()}
    assert notes["NTF-01"] is True and notes["NTF-02"] is False
    assert api.post("/notifications/read-all", MFG).json()["count"] == 1


def test_driver_availability(api: Api):
    r = api.patch("/drivers/me/availability", "driver2@demo.example", json={"available": False})
    assert r.status_code == 200 and r.json()["available"] is False
    err(api.patch("/drivers/me/availability", "driver@demo.example", json={"available": True}), 409,
        "active_allocation_exists")


def test_partial_receipt_raises_alert(api: Api):
    for c in ["PKG-013", "PKG-014"]:
        api.post("/shipments/SHP-02/scans", WH, json={"code": c})
    err(api.post("/shipments/SHP-02/receipt", WH, json={"clientRequestId": "p1"}), 409, "partial_not_confirmed")
    r = api.post("/shipments/SHP-02/receipt", WH, json={"clientRequestId": "p2", "acceptPartial": True})
    assert r.json()["alertId"] == "ALT-11" and r.json()["shipment"]["status"] == "partially_received"
    assert any(a["id"] == "ALT-11" for a in api.get("/alerts", MFG).json())
    assert api.delete("/shipments/SHP-02/scans", WH).json()["scannedPackageIds"] == []


def test_system_status_reports_emulator_mode(api: Api):
    s = api.get("/system/status").json()
    assert s["projectId"] == "demo-pharmasentinel-ai" and s["mode"] == "emulator"
    assert "periodic" in s["liveUpdates"]
