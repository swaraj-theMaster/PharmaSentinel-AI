"""Stage 13 Phase C: focused regression tests for every corrected defect.

1. writer bypass (chain 2026118 always needs authority; live chain id; contracts; canonical lock)
2. quota accounting at the Firestore / RTDB choke point, budgets per priority, persistence, concurrency, migration
3. API hardening (rate limits incl. trusted-gateway rule, body limits, timeout, headers, docs off, quiesce isolation)
4. verified-email registration (no Firestore write for unverified sign-ups)
All isolated: tmp files, TEST emulators, no credentials, no operational chain.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import Request

from app import quota as Q
from app.chain import exclusive_writer as XW
from app.chain.exclusive_writer import ExclusiveWriterError, assert_exclusive_writer

LEDGER = "0x67FEF6e8dE2B33dFe85821c98FE5970Cfc1817E5"
RECON = "0x509c9ab5Bf0961802Aa22f58b3eB75e17fF72DcC"


# ====================================================================== 1. writer protection
def _app(env="production", project="pharmasentinel-ai"):
    return SimpleNamespace(env=env, is_production=env == "production", project_id=project)


def _ledger(tmp_path, chain_id=2026118, contract=LEDGER, recon=RECON):
    m = tmp_path / "besu-local.json"
    m.write_text(json.dumps({"contractAddress": contract, "chainId": chain_id}), encoding="utf-8")
    r = tmp_path / "besu-local-reconciliation.json"
    r.write_text(json.dumps({"contractAddress": recon, "chainId": chain_id}), encoding="utf-8")
    return SimpleNamespace(chain_id=chain_id, manifest_path=m, recon_path=r)


def _authority(tmp_path, folder="priv", **over):
    d = tmp_path / folder
    d.mkdir(exist_ok=True)
    p = d / "chain_writer_authority.json"
    body = {"authorizedEnv": "production", "authorizedProjectId": "pharmasentinel-ai", "chainId": 2026118,
            "ledgerContract": LEDGER, "reconciliationContract": RECON, **over}
    p.write_text(json.dumps(body), encoding="utf-8")
    return p


def test_development_process_without_authority_is_refused_on_operational_chain(tmp_path, monkeypatch):
    monkeypatch.delenv("CHAIN_WRITER_AUTHORITY_FILE", raising=False)
    for env, project in (("development", "demo-pharmasentinel-ai"), ("production", "pharmasentinel-ai")):
        with pytest.raises(ExclusiveWriterError, match="required before ANY process"):
            assert_exclusive_writer(_app(env, project), _ledger(tmp_path))


def test_live_chain_id_must_match_configuration(tmp_path):
    # configured as a disposable test chain but the node is the operational chain -> refused
    with pytest.raises(ExclusiveWriterError, match="node reports chain 2026118"):
        assert_exclusive_writer(_app("development", "demo-x"), _ledger(tmp_path, chain_id=2026119),
                                live_chain_id=2026118)
    # a genuine disposable chain needs no authority
    assert assert_exclusive_writer(_app("development", "demo-x"), _ledger(tmp_path, chain_id=2026119),
                                   live_chain_id=2026119) is None


def test_wrong_project_env_or_contracts_are_refused(tmp_path):
    auth = _authority(tmp_path)
    with pytest.raises(ExclusiveWriterError, match="NOT authorized"):
        assert_exclusive_writer(_app("production", "some-other-project"), _ledger(tmp_path), authority_file=auth)
    with pytest.raises(ExclusiveWriterError, match="Reconciliation contract mismatch"):
        assert_exclusive_writer(_app(), _ledger(tmp_path, recon="0x" + "11" * 20), authority_file=auth)
    with pytest.raises(ExclusiveWriterError, match="Ledger contract mismatch"):
        assert_exclusive_writer(_app(), _ledger(tmp_path), authority_file=_authority(tmp_path, "priv2", ledgerContract=""))
    assert assert_exclusive_writer(_app(), _ledger(tmp_path), authority_file=auth) == auth.resolve()


def test_canonical_lock_is_independent_of_environment_and_blocks_a_second_writer(tmp_path, monkeypatch):
    auth = _authority(tmp_path)
    monkeypatch.setenv("CHAIN_WRITER_AUTHORITY_FILE", str(auth))
    monkeypatch.setattr(XW, "_process_lock", None)
    XW.authorize_operational_writer(_app(), _ledger(tmp_path), live_chain_id=2026118)
    try:
        lock = XW.canonical_lock_path(auth.resolve())
        assert lock == auth.resolve().parent / "system" / "chain_writer.lock" and lock.exists()
        XW.authorize_operational_writer(_app(), _ledger(tmp_path))      # idempotent inside one process
        with pytest.raises(ExclusiveWriterError, match="already holds"):
            XW.WriterProcessLock(lock).acquire()                           # = a second backend process
    finally:
        XW._process_lock.release()
        monkeypatch.setattr(XW, "_process_lock", None)


def test_signing_path_rechecks_authority():
    import inspect

    from app.chain import ledger, worker

    assert "authorize_operational_writer" in inspect.getsource(ledger.BlockchainLedger.build_anchor_tx)
    assert "authorize_operational_writer" in inspect.getsource(worker.LedgerWorker.start)


# ====================================================================== 2. quota
@pytest.fixture
def tracker(tmp_path, monkeypatch):
    t = Q.QuotaTracker(state_path=tmp_path / "q.json")
    monkeypatch.setattr(Q, "quota", t)
    monkeypatch.setenv("QUOTA_ENFORCE", "1")     # emulators are only counted by default; enforce for these tests
    return t


def test_concurrent_admission_cannot_overshoot_the_budget(tracker):
    import threading

    tracker.record("writes", Q.PLANNING_WRITE_BUDGET - 10, "load")
    ok, refused, start = [], [], threading.Barrier(40)

    def worker():
        start.wait()
        try:
            tracker.reserve("writes", 1)
            ok.append(1)
        except Q.QuotaBudgetExceeded:
            refused.append(1)

    threads = [threading.Thread(target=worker) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 10 and len(refused) == 30
    assert tracker.snapshot()["estimated"]["writes"] == Q.PLANNING_WRITE_BUDGET       # exactly at, never above
    tracker.release("writes", 3)                                                       # a failed commit gives back
    assert tracker.snapshot()["estimated"]["writes"] == Q.PLANNING_WRITE_BUDGET - 3


def test_budget_levels_background_normal_critical(tracker):
    tracker.record("writes", int(Q.PLANNING_WRITE_BUDGET * 0.85), "load")
    with pytest.raises(Q.QuotaBudgetExceeded):
        tracker.check("writes", 1, "background")
    tracker.check("writes", 1, "normal")
    tracker.record("writes", Q.PLANNING_WRITE_BUDGET - tracker.snapshot()["estimated"]["writes"], "load")
    with pytest.raises(Q.QuotaBudgetExceeded):
        tracker.check("writes", 1, "normal")
    tracker.check("writes", 1, "critical")                         # safety work still allowed
    tracker.record("writes", int(Q.SPARK_WRITE_LIMIT * 0.95) - tracker.snapshot()["estimated"]["writes"], "load")
    with pytest.raises(Q.QuotaBudgetExceeded):
        tracker.check("writes", 1, "critical")                     # never beyond 95 % of the real Spark limit
    assert tracker.snapshot()["estimated"]["refused"] == 3
    # deletes and RTDB download have their own budgets
    tracker.record("deletes", Q.PLANNING_DELETE_BUDGET, "load")
    with pytest.raises(Q.QuotaBudgetExceeded):
        tracker.check("deletes", 1, "normal")


def test_enforcement_policy(monkeypatch):
    monkeypatch.setenv("PHARMA_ENV", "development")
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:18080")
    monkeypatch.delenv("QUOTA_ENFORCE", raising=False)
    assert not Q.enforcing()                                   # emulators: counted, not limited
    monkeypatch.setenv("PHARMA_ENV", "production")
    monkeypatch.setenv("QUOTA_ENFORCE", "0")
    assert Q.enforcing()                                       # production can never switch it off


def test_local_refusal_never_triggers_the_firebase_exhaustion_cooldown(tracker):
    tracker.mark_exhausted(f"{Q.LOCAL_BUDGET_PREFIX}: test")
    assert not tracker.is_exhausted()
    tracker.mark_exhausted("429 Quota exceeded", cooldown_s=30)
    assert tracker.is_exhausted()


def test_priority_context_and_thread_isolation():
    assert Q.current_priority() == "normal"
    with Q.priority("critical", "x"):
        assert Q.current_priority() == "critical"
        seen = []
        th = threading.Thread(target=lambda: seen.append(Q.current_priority()))
        th.start()
        th.join()
        assert seen == ["normal"]                                 # new threads do not inherit
    assert Q.current_priority() == "normal"


def test_concurrent_and_cross_process_counting_is_exact(tmp_path):
    p = tmp_path / "shared.json"
    a, b = Q.QuotaTracker(state_path=p), Q.QuotaTracker(state_path=p)     # two "processes" sharing one file
    threads = [threading.Thread(target=lambda t=t: [t.record("writes", 1, "w") for _ in range(500)])
               for t in (a, b, a, b)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    a.flush()
    b.flush()
    assert Q.QuotaTracker(state_path=p).snapshot()["estimated"]["writes"] == 2000   # restart-safe, nothing lost


def test_state_lives_in_system_dir_and_legacy_counts_are_migrated(tmp_path, monkeypatch):
    docs = tmp_path / "PharmaSentinelPrivate" / "documents"
    docs.mkdir(parents=True)
    day = datetime.now(Q.PACIFIC_TZ).date().isoformat()
    (docs / "quota_state.json").write_text(json.dumps({"dayPacific": day, "estimated": {"reads": 321, "writes": 12},
                                                        "bySource": {"reads:x": 321}}), encoding="utf-8")
    monkeypatch.delenv("SYSTEM_STATE_DIR", raising=False)
    monkeypatch.setenv("PRIVATE_STORAGE_DIR", str(docs))
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "demo-quota-test")
    t = Q.QuotaTracker()
    snap = t.snapshot()
    assert Q.system_state_dir() == (tmp_path / "PharmaSentinelPrivate" / "system").resolve()
    assert snap["estimated"]["reads"] == 321 and snap["estimated"]["writes"] == 12 and snap["migratedFromLegacy"]
    assert not (docs / "quota_state.json").exists() and (docs / "quota_state.json.migrated-stage13").exists()
    assert (Q.system_state_dir() / "quota_state_demo-quota-test.json").exists()
    # a different project never sees these counters
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "demo-other-project")
    assert Q.QuotaTracker().snapshot()["estimated"]["reads"] == 0


def test_day_rolls_over_at_pacific_midnight(tracker, monkeypatch):
    tracker.record("reads", 50, "x")
    monkeypatch.setattr(Q.QuotaTracker, "_today", staticmethod(lambda: "2099-01-01"))
    assert tracker.snapshot()["estimated"]["reads"] == 0 and tracker.snapshot()["dayPacific"] == "2099-01-01"


@pytest.mark.emulator
def test_firestore_choke_point_counts_every_operation_type(tracker):
    from google.cloud import firestore

    from app.firebase import db

    c = db()
    col = c.collection("s13_quota_probe")
    base = dict(tracker.snapshot()["estimated"])

    b = c.batch()
    for i in range(3):
        b.set(col.document(f"d{i}"), {"i": i})
    b.commit()                                                                    # 3 writes
    col.document("d0").get()                                                      # 1 read
    assert len(list(col.where("i", ">=", 1).stream())) == 2                       # 2 reads
    assert list(col.where("i", "==", 99).stream()) == []                          # empty query = 1 read
    col.document("d2").delete()                                                   # 1 delete

    @firestore.transactional
    def txn(t):
        snap = col.document("d1").get(transaction=t)                              # 1 read
        t.update(col.document("d1"), {"i": snap.get("i") + 10})                   # 1 write
    txn(c.transaction())

    e = tracker.snapshot()["estimated"]
    assert e["writes"] - base["writes"] == 4
    assert e["reads"] - base["reads"] == 5
    assert e["deletes"] - base["deletes"] == 1
    # enforcement happens BEFORE sending: nothing is written when the budget is used up
    tracker.record("writes", Q.PLANNING_WRITE_BUDGET, "fill")
    with pytest.raises(Q.QuotaBudgetExceeded):
        col.document("blocked").set({"x": 1})
    assert not col.document("blocked").get().exists
    with Q.priority("critical"):
        col.document("allowed").set({"x": 1})                                     # safety work still passes
    assert col.document("allowed").get().exists


@pytest.mark.emulator
def test_rtdb_choke_point_counts_reads_writes_and_bytes(tracker):
    from firebase_admin import db as rtdb

    from app.firebase import admin_app, db

    db()     # installs accounting
    ref = rtdb.reference("/s13_probe", app=admin_app())
    before = dict(tracker.snapshot()["estimated"])
    ref.set({"lat": 18.5, "lng": 73.8})
    got = ref.get()
    e = tracker.snapshot()["estimated"]
    assert got == {"lat": 18.5, "lng": 73.8}
    assert e["rtdbWrites"] - before["rtdbWrites"] == 1 and e["rtdbReads"] - before["rtdbReads"] == 1
    assert e["rtdbDownloadBytes"] > before["rtdbDownloadBytes"] and e["rtdbUploadBytes"] > before["rtdbUploadBytes"]


# ====================================================================== 3. API hardening (middleware)
def _mini_app(production=False, max_upload=10_000):
    from fastapi import FastAPI

    from app.security import SecurityMiddleware

    app = FastAPI()

    @app.get("/api/v1/ping")
    def ping():
        return {"priority": Q.current_priority()}

    @app.post("/api/v1/shipments/S1/receipt")
    def receipt():
        return {"priority": Q.current_priority()}

    @app.post("/api/v1/orders")
    async def orders(request: Request):
        return {"n": len(await request.body())}

    @app.post("/api/v1/documents")
    async def upload(request: Request):
        return {"n": len(await request.body())}

    @app.get("/api/v1/slow")
    async def slow():
        await asyncio.sleep(5)
        return {}

    app.add_middleware(SecurityMiddleware, max_upload_bytes=max_upload, production=production)
    return app


@pytest.fixture
def limits(monkeypatch):
    from app import security

    security.limiter.reset()
    yield security
    security.limiter.reset()


def test_security_headers_and_no_store(limits):
    from fastapi.testclient import TestClient

    r = TestClient(_mini_app(production=True)).get("/api/v1/ping")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer" and h["cache-control"] == "no-store"
    assert "max-age" in h["strict-transport-security"] and "default-src 'none'" in h["content-security-policy"]


def test_per_ip_rate_limit_and_forwarded_headers_are_not_trusted(limits, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setitem(limits.LIMITS, "ip", (5, 60))
    c = TestClient(_mini_app())
    codes = [c.get("/api/v1/ping", headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(8)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429] * 3          # spoofed XFF does not create new identities
    r = c.get("/api/v1/ping")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1 and r.json()["code"] == "rate_limited"
    # the gateway's client address is only honoured together with the shared secret
    monkeypatch.setenv("PHARMA_GATEWAY_SHARED_KEY", "k" * 32)
    ok = c.get("/api/v1/ping", headers={"X-PS-Gateway-Key": "k" * 32, "X-PS-Client-IP": "203.0.113.7"})
    bad = c.get("/api/v1/ping", headers={"X-PS-Gateway-Key": "wrong", "X-PS-Client-IP": "203.0.113.8"})
    assert ok.status_code == 200 and bad.status_code == 429


def test_expensive_and_registration_limits(limits, monkeypatch):
    from app.security import limiter

    monkeypatch.setitem(limits.LIMITS, "expensive", (2, 60))
    monkeypatch.setitem(limits.LIMITS, "register", (1, 3600))
    assert [bool(limiter.check_request("1.2.3.4", "/api/v1/intel/graph/recompute")) for _ in range(3)] == \
        [False, False, True]
    assert [bool(limiter.check_request("1.2.3.5", "/api/v1/users/register")) for _ in range(2)] == [False, True]
    monkeypatch.setitem(limits.LIMITS, "user", (1, 60))
    limiter.hit_user("u1")
    from app.errors import ApiError

    with pytest.raises(ApiError, match="rate_limited"):
        limiter.hit_user("u1")


def test_body_limits_for_json_and_uploads_including_chunked(limits, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(limits, "JSON_BODY_LIMIT", 1000)
    c = TestClient(_mini_app(max_upload=2000))
    assert c.post("/api/v1/orders", content=b"x" * 999).status_code == 200
    r = c.post("/api/v1/orders", content=b"x" * 1001)
    assert r.status_code == 413 and r.json()["code"] == "payload_too_large"

    def chunks():
        for _ in range(5):
            yield b"y" * 400
    assert c.post("/api/v1/orders", content=chunks()).status_code == 413          # no Content-Length
    assert c.post("/api/v1/documents", content=b"z" * 2000).status_code == 200      # upload limit is larger
    assert c.post("/api/v1/documents", content=b"z" * (2000 + limits.UPLOAD_OVERHEAD + 1)).status_code == 413


def test_request_timeout_and_critical_priority(limits, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(limits, "REQUEST_TIMEOUT_S", 0.5)
    c = TestClient(_mini_app())
    r = c.get("/api/v1/slow")
    assert r.status_code == 504 and r.json()["code"] == "request_timeout"
    assert c.post("/api/v1/shipments/S1/receipt").json()["priority"] == "critical"
    assert c.get("/api/v1/ping").json()["priority"] == "normal"


def test_direct_local_detection():
    from app.security import is_direct_local

    assert is_direct_local({"client": ("127.0.0.1", 5), "headers": []})
    assert not is_direct_local({"client": ("127.0.0.1", 5), "headers": [(b"x-forwarded-for", b"1.2.3.4")]})
    assert not is_direct_local({"client": ("127.0.0.1", 5), "headers": [(b"x-ps-gateway-key", b"k")]})
    assert not is_direct_local({"client": ("192.168.1.5", 5), "headers": []})


def test_correlation_id_is_sanitised():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.errors import install_error_handlers

    app = FastAPI()
    install_error_handlers(app)

    @app.get("/x")
    def x():
        return {}
    c = TestClient(app)
    assert c.get("/x", headers={"X-Correlation-Id": "abc-123"}).headers["x-correlation-id"] == "abc-123"
    bad = c.get("/x", headers={"X-Correlation-Id": "evil\tvalue<script>"}).headers["x-correlation-id"]
    assert bad.startswith("req-")


@pytest.mark.emulator
def test_docs_can_be_switched_off_and_quiesce_refuses_proxied_calls(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("PHARMA_DISABLE_DOCS", "1")
    app = create_app()
    c = TestClient(app, client=("127.0.0.1", 50000))
    for p in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(p).status_code == 404
    r = c.post("/internal/quiesce", headers={"X-Quiesce-Token": app.state.quiesce_token,
                                              "X-Forwarded-For": "8.8.8.8"})
    assert r.status_code == 404 and app.state.quiescing is False


def test_production_system_status_is_valid_and_reveals_no_config(monkeypatch):
    """Found during Phase G external checks: the production branch returned projectId=None, which the response
    schema rejected (HTTP 500). It must answer 200, without project id / emulator details and without Firestore."""
    from fastapi.testclient import TestClient

    from app import main as M

    real = M.load_settings
    monkeypatch.setattr(M, "load_settings", lambda: replace(real(), env="production"))
    monkeypatch.setattr(M, "db", lambda: (_ for _ in ()).throw(AssertionError("no Firestore read allowed")))
    r = TestClient(M.create_app()).get("/api/v1/system/status")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["projectId"] is None and j["emulators"] == {} and j["mode"] == "cloud" and j["serverTime"]


# ====================================================================== 4. verified registration
@pytest.mark.emulator
def test_unverified_signup_cannot_create_a_profile(api, fresh_db, monkeypatch):
    import httpx

    from app import auth as A
    from app.firebase import auth_client, settings

    strict = replace(settings(), require_email_verified=True)
    monkeypatch.setattr(A, "settings", lambda: strict)
    host = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
    signup = httpx.post(f"http://{host}/identitytoolkit.googleapis.com/v1/accounts:signUp",
                        params={"key": "demo-local-key"},
                        json={"email": "new.s13@demo.example", "password": "Test-only-123!", "returnSecureToken": True})
    signup.raise_for_status()
    uid, tok = signup.json()["localId"], signup.json()["idToken"]
    body = {"role": "pharmacy", "displayName": "New Pharmacy", "details": {}}
    r = api.http.post(api.base + "/users/register", json=body, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403 and r.json()["code"] == "email_unverified", r.text
    assert fresh_db.get("users", uid) is None                                   # no write was made
    me = api.http.get(api.base + "/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 403 and me.json()["code"] == "email_unverified"   # refused before any profile read
    # the genuine flow: the user verifies the email (here: the TEST Auth emulator), signs in again, registers
    auth_client().update_user(uid, email_verified=True)
    tok2 = httpx.post(f"http://{host}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
                      params={"key": "demo-local-key"},
                      json={"email": "new.s13@demo.example", "password": "Test-only-123!",
                            "returnSecureToken": True}).json()["idToken"]
    ok = api.http.post(api.base + "/users/register", json=body, headers={"Authorization": f"Bearer {tok2}"})
    assert ok.status_code == 201, ok.text
    assert fresh_db.get("users", uid)["status"] == "pending"                    # still needs regulator approval
