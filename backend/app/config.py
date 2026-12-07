"""Backend settings and strict environment separation (development vs production).

* ``PHARMA_ENV=development`` (default): talks ONLY to the local Firebase
  Emulator Suite with a ``demo-`` project ID, loopback emulator hosts, and
  no service-account credentials.
* ``PHARMA_ENV=production``: talks ONLY to the approved real Firebase Spark
  project with a service-account JSON key stored outside the repository,
  private filesystem document storage (``PRIVATE_STORAGE_DIR``) outside the
  repository, ``https://`` RTDB URL, and refuses any emulator host variables
  or ``demo-`` project IDs. FastAPI still binds strictly to loopback in
  Stage 12.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

DEFAULT_PROJECT_ID = "demo-pharmasentinel-ai"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

# Emulator host variables read by the Firebase Admin SDK / Google clients.
EMULATOR_VARS = {
    "FIRESTORE_EMULATOR_HOST": "127.0.0.1:8080",
    "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:9099",
    "FIREBASE_DATABASE_EMULATOR_HOST": "127.0.0.1:9000",
    "FIREBASE_STORAGE_EMULATOR_HOST": "127.0.0.1:9199",
}


# Stage 4 document uploads: 10 MiB unless MAX_UPLOAD_BYTES says otherwise.
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class ConfigError(RuntimeError):
    """The configuration is unsafe or incomplete. The message says how to fix it."""


def load_env_file(path: Path | None = None) -> None:
    """Loads ``backend/.env`` (KEY=VALUE lines) without overriding real env vars."""
    path = path or BACKEND_DIR / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _host_of(value: str) -> str:
    value = value.strip()
    if value.startswith("["):  # [::1]:8080
        return value[: value.index("]") + 1]
    return value.rsplit(":", 1)[0] if ":" in value else value


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


@dataclass(frozen=True)
class Settings:
    env: str
    project_id: str
    emulator_hosts: dict[str, str]
    api_host: str
    api_port: int
    clock: str
    cors_origin_regex: str
    storage_bucket: str
    database_url: str
    max_transaction_attempts: int = 60
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    storage_backend: str = "emulator"
    private_storage_dir: str = ""
    credentials_path: str = ""
    require_email_verified: bool = False
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def storage_host(self) -> str:
        return self.emulator_hosts.get("FIREBASE_STORAGE_EMULATOR_HOST", "")

    @property
    def firestore_host(self) -> str:
        return self.emulator_hosts.get("FIRESTORE_EMULATOR_HOST", "")

    @property
    def auth_host(self) -> str:
        return self.emulator_hosts.get("FIREBASE_AUTH_EMULATOR_HOST", "")


def load_settings(*, require_emulators: bool = True) -> Settings:
    """Reads and validates the configuration. Raises :class:`ConfigError`."""
    load_env_file()
    env = os.environ.get("PHARMA_ENV", "development").strip().lower()
    if env not in ("development", "production"):
        raise ConfigError(
            f"PHARMA_ENV={env!r} is not supported. Use 'development' (local emulators) "
            "or 'production' (approved Firebase Spark project)."
        )

    api_host = os.environ.get("API_HOST", "127.0.0.1").strip()
    if api_host not in LOOPBACK_HOSTS:
        raise ConfigError(
            f"API_HOST={api_host!r} is not a local address. Stage 12 keeps the API on "
            "127.0.0.1 / localhost."
        )
    clock = os.environ.get("PHARMA_CLOCK", "system").strip()
    try:
        max_upload = int(os.environ.get("MAX_UPLOAD_BYTES", str(DEFAULT_MAX_UPLOAD_BYTES)))
    except ValueError:
        raise ConfigError("MAX_UPLOAD_BYTES must be a whole number of bytes (default 10485760 = 10 MiB).")
    if not 1024 <= max_upload <= 50 * 1024 * 1024:
        raise ConfigError("MAX_UPLOAD_BYTES must be between 1024 bytes and 50 MiB (default 10 MiB).")

    storage_backend = os.environ.get(
        "STORAGE_BACKEND", "filesystem" if env == "production" else "emulator"
    ).strip().lower()
    if storage_backend not in ("emulator", "filesystem"):
        raise ConfigError(
            f"STORAGE_BACKEND={storage_backend!r} is not supported. Use 'emulator' or 'filesystem'."
        )
    private_storage_dir = os.environ.get("PRIVATE_STORAGE_DIR", "").strip()

    if env == "development":
        if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
            raise ConfigError(
                "GOOGLE_APPLICATION_CREDENTIALS is set. Development mode never uses a "
                "service-account key. Unset it before starting the backend."
            )

        project_id = os.environ.get("FIREBASE_PROJECT_ID", DEFAULT_PROJECT_ID).strip()
        if not project_id.startswith("demo-"):
            raise ConfigError(
                f"FIREBASE_PROJECT_ID={project_id!r} does not start with 'demo-'. Only "
                "emulator-only demo projects are allowed in development mode "
                f"(expected {DEFAULT_PROJECT_ID!r})."
            )
        os.environ["GCLOUD_PROJECT"] = project_id
        os.environ["GOOGLE_CLOUD_PROJECT"] = project_id

        hosts: dict[str, str] = {}
        missing = []
        for var, example in EMULATOR_VARS.items():
            value = os.environ.get(var, "").strip()
            if not value:
                missing.append(f"{var} (for example {example})")
                continue
            if _host_of(value) not in LOOPBACK_HOSTS:
                raise ConfigError(
                    f"{var}={value!r} is not a local address. Emulators must run on "
                    "127.0.0.1 / localhost."
                )
            hosts[var] = value
        if missing and require_emulators:
            raise ConfigError(
                "The Firebase emulator settings are missing: "
                + ", ".join(missing)
                + ". Copy backend/.env.example to backend/.env, or start the backend "
                "with scripts/start-backend.ps1 which sets them for you."
            )
        if "FIREBASE_STORAGE_EMULATOR_HOST" in hosts:
            os.environ.setdefault(
                "STORAGE_EMULATOR_HOST", "http://" + hosts["FIREBASE_STORAGE_EMULATOR_HOST"]
            )
        db_host = hosts.get("FIREBASE_DATABASE_EMULATOR_HOST", "127.0.0.1:9000")
        return Settings(
            env=env,
            project_id=project_id,
            emulator_hosts=hosts,
            api_host=api_host,
            api_port=int(os.environ.get("API_PORT", "8000")),
            clock=clock,
            cors_origin_regex=os.environ.get(
                "CORS_ORIGIN_REGEX", r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
            ),
            storage_bucket=os.environ.get(
                "FIREBASE_STORAGE_BUCKET", f"{project_id}.appspot.com"
            ),
            database_url=f"http://{db_host}/?ns={project_id}-default-rtdb",
            max_transaction_attempts=int(os.environ.get("MAX_TRANSACTION_ATTEMPTS", "60")),
            max_upload_bytes=max_upload,
            storage_backend=storage_backend,
            private_storage_dir=private_storage_dir,
            credentials_path="",
            # Stage 13: opt-in for isolated tests of the production verification rule (default off in development).
            require_email_verified=os.environ.get("REQUIRE_EMAIL_VERIFIED", "0").strip() == "1",
        )

    # ---- PHARMA_ENV == "production" (fail-closed) ----
    for var in (*EMULATOR_VARS.keys(), "STORAGE_EMULATOR_HOST"):
        if os.environ.get(var, "").strip():
            raise ConfigError(
                f"{var} is set while PHARMA_ENV=production. Production mode refuses all "
                "Firebase emulator host variables."
            )

    project_id = os.environ.get("FIREBASE_PROJECT_ID", "").strip()
    if not project_id or project_id.startswith("demo-"):
        raise ConfigError(
            "FIREBASE_PROJECT_ID must be set to your real approved Firebase project ID "
            "(cannot be empty or start with 'demo-') in production mode."
        )
    os.environ["GCLOUD_PROJECT"] = project_id
    os.environ["GOOGLE_CLOUD_PROJECT"] = project_id

    creds_raw = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if not creds_raw:
        raise ConfigError(
            "GOOGLE_APPLICATION_CREDENTIALS is required in production mode and must point "
            "to your service-account JSON file outside the repository."
        )
    creds_path = Path(creds_raw).expanduser().resolve()
    if not creds_path.is_file():
        raise ConfigError(
            "GOOGLE_APPLICATION_CREDENTIALS does not point to an existing file."
        )
    if _is_within(creds_path, REPO_ROOT):
        raise ConfigError(
            "GOOGLE_APPLICATION_CREDENTIALS must be stored outside the project repository."
        )

    database_url = os.environ.get("FIREBASE_DATABASE_URL", "").strip()
    if not database_url.startswith("https://"):
        raise ConfigError(
            "FIREBASE_DATABASE_URL must be an https:// URL in production mode."
        )

    if storage_backend != "filesystem":
        raise ConfigError(
            "Production mode requires STORAGE_BACKEND=filesystem (Firebase Cloud Storage "
            "is disabled on the zero-cost Spark plan)."
        )
    if not private_storage_dir:
        raise ConfigError(
            "PRIVATE_STORAGE_DIR is required in production mode."
        )
    storage_path = Path(private_storage_dir).expanduser().resolve()
    if _is_within(storage_path, REPO_ROOT):
        raise ConfigError(
            "PRIVATE_STORAGE_DIR must be outside the project repository."
        )

    require_verified = os.environ.get("REQUIRE_EMAIL_VERIFIED", "1").strip() != "0"
    return Settings(
        env=env,
        project_id=project_id,
        emulator_hosts={},
        api_host=api_host,
        api_port=int(os.environ.get("API_PORT", "8000")),
        clock=clock,
        cors_origin_regex=os.environ.get(
            "CORS_ORIGIN_REGEX", r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
        ),
        storage_bucket=os.environ.get(
            "FIREBASE_STORAGE_BUCKET", f"{project_id}.appspot.com"
        ),
        database_url=database_url,
        max_transaction_attempts=int(os.environ.get("MAX_TRANSACTION_ATTEMPTS", "60")),
        max_upload_bytes=max_upload,
        storage_backend="filesystem",
        private_storage_dir=str(storage_path),
        credentials_path=str(creds_path),
        require_email_verified=require_verified,
    )
