"""Firebase Admin SDK clients (development emulators or approved production Spark project)."""

from __future__ import annotations

import functools

import firebase_admin
from firebase_admin import auth as fb_auth
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from .config import Settings, load_settings


@functools.lru_cache(maxsize=1)
def settings() -> Settings:
    return load_settings()


@functools.lru_cache(maxsize=1)
def admin_app() -> firebase_admin.App:
    s = settings()
    from .quota import install_rtdb_accounting

    install_rtdb_accounting()
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass
    if s.is_production:
        cred = firebase_admin.credentials.Certificate(s.credentials_path)
    else:
        cred = _EmulatorCredential()
    return firebase_admin.initialize_app(
        credential=cred,
        options={
            "projectId": s.project_id,
            "databaseURL": s.database_url,
            "storageBucket": s.storage_bucket,
        },
    )


class _EmulatorCredential(firebase_admin.credentials.Base):
    """Placeholder credential: the emulators do not check credentials."""

    def get_credential(self):
        return AnonymousCredentials()


@functools.lru_cache(maxsize=1)
def db() -> firestore.Client:
    s = settings()
    # Stage 13: every Firestore / RTDB operation of this process is counted (and budget-checked) at one choke point.
    from .quota import install_firestore_accounting, install_rtdb_accounting

    install_firestore_accounting()
    install_rtdb_accounting()
    if s.is_production:
        return firestore.Client.from_service_account_json(
            s.credentials_path, project=s.project_id
        )
    # FIRESTORE_EMULATOR_HOST is set → the client talks to the emulator.
    return firestore.Client(project=s.project_id, credentials=AnonymousCredentials())


def auth_client():
    """The firebase_admin.auth module bound to the configured Firebase app."""
    admin_app()
    return fb_auth
