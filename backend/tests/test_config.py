"""Environment separation tests (development emulators vs production Firebase Spark)."""

import json
import pytest

from app.config import ConfigError, load_settings

GOOD = {
    "PHARMA_ENV": "development",
    "FIREBASE_PROJECT_ID": "demo-pharmasentinel-ai",
    "FIRESTORE_EMULATOR_HOST": "127.0.0.1:8080",
    "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099",
    "FIREBASE_DATABASE_EMULATOR_HOST": "127.0.0.1:9000",
    "FIREBASE_STORAGE_EMULATOR_HOST": "127.0.0.1:9199",
}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr("app.config.BACKEND_DIR", tmp_path)  # ignore any real backend/.env
    for k, v in GOOD.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("STORAGE_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("FIREBASE_DATABASE_URL", raising=False)
    monkeypatch.delenv("PRIVATE_STORAGE_DIR", raising=False)
    monkeypatch.delenv("STORAGE_BACKEND", raising=False)
    return monkeypatch


@pytest.fixture
def prod_env(monkeypatch, tmp_path):
    monkeypatch.setattr("app.config.BACKEND_DIR", tmp_path / "repo" / "backend")
    monkeypatch.setattr("app.config.REPO_ROOT", tmp_path / "repo")
    for k in (*GOOD.keys(), "STORAGE_EMULATOR_HOST"):
        monkeypatch.delenv(k, raising=False)
    sa_file = tmp_path / "external" / "sa.json"
    sa_file.parent.mkdir(parents=True, exist_ok=True)
    sa_file.write_text(json.dumps({"type": "service_account", "project_id": "pharma-prod-123"}), encoding="utf-8")
    storage_dir = tmp_path / "external" / "private_docs"
    storage_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PHARMA_ENV", "production")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "pharma-prod-123")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(sa_file))
    monkeypatch.setenv("FIREBASE_DATABASE_URL", "https://pharma-prod-123-default-rtdb.firebaseio.com")
    monkeypatch.setenv("STORAGE_BACKEND", "filesystem")
    monkeypatch.setenv("PRIVATE_STORAGE_DIR", str(storage_dir))
    return monkeypatch


def test_good_configuration_loads(env):
    s = load_settings()
    assert s.project_id == "demo-pharmasentinel-ai" and s.api_host == "127.0.0.1"
    assert s.database_url == "http://127.0.0.1:9000/?ns=demo-pharmasentinel-ai-default-rtdb"
    assert s.is_production is False


@pytest.mark.parametrize("var,value,needle", [
    ("FIREBASE_PROJECT_ID", "pharmasentinel-prod", "demo-"),
    ("FIRESTORE_EMULATOR_HOST", "firestore.googleapis.com:443", "local"),
    ("FIREBASE_AUTH_EMULATOR_HOST", "10.0.0.5:9099", "local"),
    ("PHARMA_ENV", "staging", "not supported"),
    ("API_HOST", "0.0.0.0", "local"),
    ("GOOGLE_APPLICATION_CREDENTIALS", "C:/keys/sa.json", "service-account"),
])
def test_unsafe_settings_are_refused(env, var, value, needle):
    env.setenv(var, value)
    with pytest.raises(ConfigError) as exc:
        load_settings()
    assert needle in str(exc.value)


def test_missing_emulator_settings_fail_safely(env):
    env.delenv("FIRESTORE_EMULATOR_HOST")
    with pytest.raises(ConfigError) as exc:
        load_settings()
    assert "FIRESTORE_EMULATOR_HOST" in str(exc.value)


def test_production_configuration_loads(prod_env):
    s = load_settings()
    assert s.is_production is True
    assert s.project_id == "pharma-prod-123"
    assert s.storage_backend == "filesystem"
    assert s.require_email_verified is True
    assert s.emulator_hosts == {}


@pytest.mark.parametrize("var,value,needle", [
    ("FIREBASE_PROJECT_ID", "demo-pharmasentinel-ai", "demo-"),
    ("FIREBASE_PROJECT_ID", "", "approved Firebase project ID"),
    ("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080", "refuses all Firebase emulator"),
    ("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099", "refuses all Firebase emulator"),
    ("FIREBASE_DATABASE_URL", "http://127.0.0.1:9000", "https://"),
    ("STORAGE_BACKEND", "emulator", "filesystem"),
    ("API_HOST", "0.0.0.0", "local"),
])
def test_production_rejects_unsafe_settings(prod_env, var, value, needle):
    prod_env.setenv(var, value)
    with pytest.raises(ConfigError) as exc:
        load_settings()
    assert needle in str(exc.value)


def test_production_rejects_credentials_or_storage_inside_repo(prod_env, tmp_path):
    inside = tmp_path / "repo" / "sa.json"
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_text("{}", encoding="utf-8")
    prod_env.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(inside))
    with pytest.raises(ConfigError) as exc:
        load_settings()
    assert "outside the project repository" in str(exc.value)
