"""Direct client access to the databases is denied by the security rules.

The Flutter app only talks to FastAPI. A signed-in user who tries to read or
write Firestore, the Realtime Database or Storage directly (bypassing the API)
is refused by firebase/firestore.rules, database.rules.json and storage.rules.
The Admin SDK ("owner") still works – which is exactly why every API endpoint
enforces authorisation itself.
"""

import os

import httpx
import pytest

pytestmark = pytest.mark.emulator

PROJECT = "demo-pharmasentinel-ai"
FS = f"http://{os.environ['FIRESTORE_EMULATOR_HOST']}/v1/projects/{PROJECT}/databases/(default)/documents"
RTDB = f"http://{os.environ['FIREBASE_DATABASE_EMULATOR_HOST']}"
STORAGE = f"http://{os.environ['FIREBASE_STORAGE_EMULATOR_HOST']}"


@pytest.fixture
def user_token(api):
    return api.token("manufacturer@demo.example")


def test_firestore_denies_direct_reads_and_writes(user_token):
    h = {"Authorization": f"Bearer {user_token}"}
    for url in [f"{FS}/users/USR-M01", f"{FS}/batches/BAT-01", f"{FS}/packages"]:
        assert httpx.get(url, headers=h).status_code == 403
        assert httpx.get(url).status_code == 403  # not signed in either
    w = httpx.patch(f"{FS}/batches/BAT-01", headers=h, json={"fields": {"status": {"stringValue": "created"}}})
    assert w.status_code == 403
    # The Admin path (rules bypassed) still works, proving the rules are what blocks clients.
    assert httpx.get(f"{FS}/batches/BAT-01", headers={"Authorization": "Bearer owner"}).status_code == 200


def test_realtime_database_denies_direct_access(user_token):
    from seed import loader
    from seed.baseline import build_baseline

    loader.mirror_rtdb(build_baseline())
    ns = f"{PROJECT}-default-rtdb"
    # The admin write above landed (owner access) …
    owner = httpx.get(f"{RTDB}/telemetry/DEV-W01-AMB/latest/label.json", params={"ns": ns},
                      headers={"Authorization": "Bearer owner"})
    assert owner.status_code == 200 and "Bhiwandi" in owner.text
    # … but a signed-in user (or anonymous) is refused by database.rules.json.
    for params in ({"ns": ns, "auth": user_token}, {"ns": ns}):
        assert httpx.get(f"{RTDB}/telemetry.json", params=params).status_code in (401, 403)
        assert httpx.put(f"{RTDB}/telemetry/x.json", params=params, json={"t": 1}).status_code in (401, 403)


def test_storage_denies_direct_access(user_token):
    from seed import loader

    loader.storage_connection_test()  # admin upload works
    bucket = f"{PROJECT}.appspot.com"
    r = httpx.get(f"{STORAGE}/v0/b/{bucket}/o/system%2Fconnection-test.txt",
                  headers={"Authorization": f"Firebase {user_token}"})
    assert r.status_code in (401, 403)
