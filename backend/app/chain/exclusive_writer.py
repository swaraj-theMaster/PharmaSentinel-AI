"""Stage 12 exclusive-writer enforcement for the operational Besu chain (2026118).

Prevents:
1. An archived emulator (`development` / `demo-*`) from writing to chain 2026118 after cloud cutover.
2. A second backend process on the same host from becoming a competing writer (OS file lock).
3. Wrong chain ID or wrong contract address from writing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .config import LedgerSettings
from ..config import Settings

OPERATIONAL_CHAIN_ID = 2026118
DEFAULT_AUTHORITY_FILE = os.environ.get("CHAIN_WRITER_AUTHORITY_FILE", "").strip()


class ExclusiveWriterError(RuntimeError):
    """Raised when a process is not authorized to write to the operational blockchain."""


class WriterProcessLock:
    """Non-blocking exclusive OS file lock so only one backend process can run the ledger worker."""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._fh = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.lock_path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._fh.close()
            self._fh = None
            raise ExclusiveWriterError(
                f"Another backend process already holds the exclusive blockchain writer lock ({self.lock_path})."
            ) from exc

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None


def assert_exclusive_writer(
    app_settings: Settings,
    ledger_settings: LedgerSettings,
    *,
    authority_file: Path | None = None,
    live_chain_id: int | None = None,
) -> Path | None:
    """Validates that this environment is the sole authorized writer for the target chain.

    Stage 13: fail-closed in EVERY environment. Chain 2026118 (configured OR reported live by the node) always needs a
    valid authority file matching env + Firebase project + chain + contracts. Returns the authority path (None for
    disposable test chains)."""
    if live_chain_id is not None and int(live_chain_id) != int(ledger_settings.chain_id):
        raise ExclusiveWriterError(f"Configured chain {ledger_settings.chain_id} but the node reports chain "
                                   f"{live_chain_id}. Nothing will be submitted.")
    # Disposable test chains (anvil-test 31337, besu-test 2026119) do not require cutover authority.
    if ledger_settings.chain_id != OPERATIONAL_CHAIN_ID:
        return None

    raw_path = str(authority_file) if authority_file else os.environ.get("CHAIN_WRITER_AUTHORITY_FILE", "").strip()
    if not raw_path:
        raise ExclusiveWriterError(
            f"CHAIN_WRITER_AUTHORITY_FILE is required before ANY process (env {app_settings.env!r}) may write to the "
            f"operational chain {OPERATIONAL_CHAIN_ID}."
        )

    auth_path = Path(raw_path).expanduser().resolve()
    if not auth_path.is_file():
        raise ExclusiveWriterError(f"Exclusive-writer authority file not found: {auth_path}")

    auth = json.loads(auth_path.read_text(encoding="utf-8"))
    if auth.get("authorizedEnv") != app_settings.env or auth.get("authorizedProjectId") != app_settings.project_id:
        raise ExclusiveWriterError(
            f"Environment ({app_settings.env}, {app_settings.project_id}) is NOT authorized to write to chain "
            f"{OPERATIONAL_CHAIN_ID}. Authorized writer: ({auth.get('authorizedEnv')}, {auth.get('authorizedProjectId')})."
        )
    if int(auth.get("chainId") or 0) != ledger_settings.chain_id:
        raise ExclusiveWriterError(
            f"Chain ID mismatch: expected {auth.get('chainId')}, got {ledger_settings.chain_id}."
        )
    manifest = json.loads(ledger_settings.manifest_path.read_text(encoding="utf-8"))
    expected_ledger = (auth.get("ledgerContract") or "").lower()
    actual_ledger = (manifest.get("contractAddress") or "").lower()
    if not expected_ledger or actual_ledger != expected_ledger:
        raise ExclusiveWriterError(
            f"Ledger contract mismatch: expected {expected_ledger}, got {actual_ledger}."
        )
    expected_recon = (auth.get("reconciliationContract") or "").lower()
    recon_path = getattr(ledger_settings, "recon_path", None)
    if expected_recon and recon_path is not None and Path(recon_path).exists():
        actual_recon = (json.loads(Path(recon_path).read_text(encoding="utf-8")).get("contractAddress") or "").lower()
        if actual_recon != expected_recon:
            raise ExclusiveWriterError(
                f"Reconciliation contract mismatch: expected {expected_recon}, got {actual_recon}."
            )
    return auth_path


def canonical_lock_path(authority_path: Path) -> Path:
    """ONE lock per operational chain, independent of env / private-storage settings: next to the authority file."""
    return authority_path.parent / "system" / "chain_writer.lock"


_process_lock: WriterProcessLock | None = None


def authorize_operational_writer(app_settings: Settings, ledger_settings: LedgerSettings,
                                 live_chain_id: int | None = None) -> None:
    """Called by EVERY submission path (worker start and transaction signing). For chain 2026118 it validates the
    authority file and holds the canonical process lock for the life of the process (idempotent)."""
    global _process_lock
    auth_path = assert_exclusive_writer(app_settings, ledger_settings, live_chain_id=live_chain_id)
    if auth_path is None:
        return
    if _process_lock is None:
        lk = WriterProcessLock(canonical_lock_path(auth_path))
        lk.acquire()
        _process_lock = lk
