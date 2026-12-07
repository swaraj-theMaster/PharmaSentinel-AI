"""Shared fixtures.

* Unit tests run the business rules on :class:`MemoryData` (no emulator).
* Emulator tests (marker ``emulator``) talk to a SEPARATE emulator instance
  on test ports (firebase/firebase.test.json: Firestore 18080, Auth 19099,
  RTDB 19000, Storage 19199) so running the tests never wipes your demo data.
  ``scripts/run-tests.ps1`` starts that instance with ``emulators:exec``.
"""

from __future__ import annotations

import copy
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

TEST_HOSTS = {
    "FIRESTORE_EMULATOR_HOST": "127.0.0.1:18080",
    "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:19099",
    "FIREBASE_DATABASE_EMULATOR_HOST": "127.0.0.1:19000",
    "FIREBASE_STORAGE_EMULATOR_HOST": "127.0.0.1:19199",
}
for _k, _v in TEST_HOSTS.items():
    os.environ.setdefault(_k, _v)
os.environ.setdefault("FIREBASE_PROJECT_ID", "demo-pharmasentinel-ai")
# Tests drive the simulation engine explicitly (fake clock); no background loop.
os.environ.setdefault("PHARMA_SIM_AUTOSTART", "0")
os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
# Stage 8: tests NEVER talk to the development Besu network. The default ledger is an isolated
# Anvil test chain started per session (fixture ``anvil_chain``); no background worker unless a
# test creates one explicitly.
os.environ["PHARMA_LEDGER_MODE"] = "anvil"
os.environ["PHARMA_LEDGER_NETWORK"] = "anvil-test"
os.environ["PHARMA_LEDGER_AUTOSTART"] = "0"
for _k in ("PHARMA_LEDGER_RPC_URLS", "PHARMA_LEDGER_MANIFEST", "PHARMA_LEDGER_KEY_FILE"):
    os.environ.pop(_k, None)
# Stage 9: no background intelligence worker in tests (tests call the services directly), and models /
# reports go to a temporary folder – tests never touch the trusted backend/ml/models store.
import tempfile as _tempfile  # noqa: E402

os.environ["PHARMA_INTEL_AUTOSTART"] = "0"
_ML_TMP = _tempfile.mkdtemp(prefix="pharma-ml-tests-")
os.environ["PHARMA_ML_MODELS_DIR"] = os.path.join(_ML_TMP, "models")
os.environ["PHARMA_ML_REPORTS_DIR"] = os.path.join(_ML_TMP, "reports")
# Stage 13: the whole suite runs from one loopback address – abuse limits are raised here; the dedicated tests in
# test_stage13_hardening.py lower them explicitly. Quota state goes to a throw-away directory; the operational
# writer authority file is never visible to tests.
for _k, _v in (("RATE_LIMIT_IP_PER_MIN", "1000000"), ("RATE_LIMIT_IP_PER_DAY", "100000000"),
               ("RATE_LIMIT_USER_PER_MIN", "1000000"), ("RATE_LIMIT_USER_PER_DAY", "100000000"),
               ("RATE_LIMIT_GLOBAL_PER_MIN", "1000000"), ("RATE_LIMIT_EXPENSIVE_PER_MIN", "1000000"),
               ("RATE_LIMIT_REGISTER_PER_HOUR", "1000000")):
    os.environ.setdefault(_k, _v)
os.environ["SYSTEM_STATE_DIR"] = os.path.join(_ML_TMP, "system")
os.environ.pop("CHAIN_WRITER_AUTHORITY_FILE", None)

from app.clock import DEMO_NOW, FixedClock  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.operations import Actor, Ctx  # noqa: E402
from app.store import MemoryData  # noqa: E402
from seed.baseline import auth_accounts, build_baseline  # noqa: E402

DEV_PORTS = {"8080", "9099", "9000", "9199"}


# ------------------------------------------------------------------ memory (unit) helpers


class Mem:
    """MemoryData + fixed clock + transaction-like rollback on failure."""

    def __init__(self, extra: dict | None = None):
        col = build_baseline()
        for name, docs in (extra or {}).items():
            col.setdefault(name, []).extend(docs)
        self.data = MemoryData(col)
        self.clock = FixedClock(DEMO_NOW)

    def actor(self, uid: str) -> Actor:
        u = self.data.get("users", uid)
        return Actor(uid=u["uid"], role=u["role"], status=u["status"], displayName=u["displayName"],
                     email=u["email"], organizationId=u.get("organizationId"), driverId=u.get("driverId"))

    def ctx(self, uid: str | None = None) -> Ctx:
        return Ctx(self.data, self.clock, self.actor(uid) if uid else None)

    def run(self, uid: str, fn, *args):
        backup = copy.deepcopy(self.data._cols)
        try:
            return fn(self.ctx(uid), *args)
        except ApiError:
            self.data._cols = backup
            raise

    def fails(self, code: str, uid: str, fn, *args) -> ApiError:
        with pytest.raises(ApiError) as exc:
            self.run(uid, fn, *args)
        assert exc.value.code == code, f"expected {code}, got {exc.value.code}: {exc.value.message}"
        return exc.value

    def all(self, col):
        return self.data.all(col)

    def get(self, col, doc_id):
        return self.data.get(col, doc_id)


@pytest.fixture
def mem() -> Mem:
    return Mem()


# ------------------------------------------------------------------ emulator helpers


def _reachable(hostport: str) -> bool:
    host, port = hostport.rsplit(":", 1)
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            return True
    except OSError:
        return False


def pytest_collection_modifyitems(config, items):
    fs = os.environ["FIRESTORE_EMULATOR_HOST"]
    dev = fs.rsplit(":", 1)[1] in DEV_PORTS and not os.environ.get("PHARMA_TESTS_ALLOW_DEV_EMULATOR")
    up = all(_reachable(h) for h in (os.environ[k] for k in TEST_HOSTS))
    reason = None
    if dev:
        reason = ("emulator tests refuse to run against the development emulator ports (they wipe data); use "
                  "scripts/run-tests.ps1, which starts a separate test emulator")
    elif not up:
        reason = f"test emulators are not running on {fs} etc. – use scripts/run-tests.ps1"
    if reason:
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if "emulator" in item.keywords:
                item.add_marker(skip)


class LiveServer:
    def __init__(self, app, port: int):
        import uvicorn

        self.base = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                                    access_log=False))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self):
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                return self
            time.sleep(0.05)
        raise RuntimeError("API test server did not start")

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def live_api():
    """A real uvicorn server (own threads) on a free port with the fixed demo clock."""
    from app.main import create_app

    app = create_app(clock=FixedClock(DEMO_NOW))
    server = LiveServer(app, _free_port()).start()
    yield server
    server.stop()


class Api:
    """HTTP helper that signs in through the Auth emulator REST API like the Flutter app."""

    def __init__(self, base: str):
        import httpx

        self.base = base + "/api/v1"
        self.http = httpx.Client(timeout=60)
        self._tokens: dict[str, str] = {}

    def token(self, email: str, password: str = "DemoOnly123!") -> str:
        if email not in self._tokens:
            auth = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
            r = self.http.post(f"http://{auth}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
                               params={"key": "demo-local-key"},
                               json={"email": email, "password": password, "returnSecureToken": True})
            r.raise_for_status()
            self._tokens[email] = r.json()["idToken"]
        return self._tokens[email]

    def call(self, method: str, path: str, email: str | None = None, **kw):
        headers = kw.pop("headers", {})
        if email:
            headers["Authorization"] = f"Bearer {self.token(email)}"
        return self.http.request(method, self.base + path, headers=headers, **kw)

    def get(self, path, email=None, **kw):
        return self.call("GET", path, email, **kw)

    def post(self, path, email=None, **kw):
        return self.call("POST", path, email, **kw)

    def patch(self, path, email=None, **kw):
        return self.call("PATCH", path, email, **kw)

    def put(self, path, email=None, **kw):
        return self.call("PUT", path, email, **kw)

    def delete(self, path, email=None, **kw):
        return self.call("DELETE", path, email, **kw)


@pytest.fixture
def fresh_db():
    """Wipes the TEST emulators (incl. Storage) and loads the exact baseline (+ helper to add scenarios)."""
    from seed import loader

    loader.reset_all()
    col = build_baseline()
    loader.write_collections(col)
    loader.create_auth_accounts(auth_accounts(col))
    loader.upload_seed_files(col)  # Stage 4: the seeded documents' sample files

    class Db:
        @staticmethod
        def add(extra: dict[str, list[dict]]):
            from tests.scenarios import accounts_for

            loader.write_collections(extra)
            if extra.get("users"):
                loader.create_auth_accounts(accounts_for(extra))

        @staticmethod
        def all():
            return loader.read_all()

        @staticmethod
        def get(col, doc_id):
            from app.firebase import db

            snap = db().collection(col).document(doc_id).get()
            return snap.to_dict() if snap.exists else None

        @staticmethod
        def where(col, field, value):
            from app.firebase import db

            return [s.to_dict() for s in db().collection(col).where(field, "==", value).stream()]

    return Db()


@pytest.fixture
def api(live_api, fresh_db) -> Api:
    return Api(live_api.base)
