"""Phase J tests for exclusive-writer enforcement and conflicting-writer rejection."""

import json
from types import SimpleNamespace
import pytest

from app.chain.exclusive_writer import (
    ExclusiveWriterError,
    WriterProcessLock,
    assert_exclusive_writer,
)


def _app_settings(env: str, project_id: str):
    return SimpleNamespace(env=env, is_production=(env == "production"), project_id=project_id)


def _ledger_settings(tmp_path, chain_id: int = 2026118, contract: str = "0x67FEF6e8dE2B33dFe85821c98FE5970Cfc1817E5"):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"contractAddress": contract, "chainId": chain_id}), encoding="utf-8")
    return SimpleNamespace(chain_id=chain_id, manifest_path=manifest)


def _authority(tmp_path):
    p = tmp_path / "authority.json"
    p.write_text(
        json.dumps({
            "authorizedEnv": "production",
            "authorizedProjectId": "pharmasentinel-ai",
            "chainId": 2026118,
            "ledgerContract": "0x67FEF6e8dE2B33dFe85821c98FE5970Cfc1817E5",
        }),
        encoding="utf-8",
    )
    return p


def test_authorized_cloud_writer_passes(tmp_path):
    assert_exclusive_writer(
        _app_settings("production", "pharmasentinel-ai"),
        _ledger_settings(tmp_path),
        authority_file=_authority(tmp_path),
    )


def test_unauthorized_emulator_writer_rejected(tmp_path):
    with pytest.raises(ExclusiveWriterError, match="NOT authorized"):
        assert_exclusive_writer(
            _app_settings("development", "demo-pharmasentinel-ai"),
            _ledger_settings(tmp_path),
            authority_file=_authority(tmp_path),
        )


def test_wrong_chain_or_contract_rejected(tmp_path):
    with pytest.raises(ExclusiveWriterError, match="Ledger contract mismatch"):
        assert_exclusive_writer(
            _app_settings("production", "pharmasentinel-ai"),
            _ledger_settings(tmp_path, contract="0x000000000000000000000000000000000000dead"),
            authority_file=_authority(tmp_path),
        )


def test_missing_authority_in_production_rejected(tmp_path, monkeypatch):
    monkeypatch.delenv("CHAIN_WRITER_AUTHORITY_FILE", raising=False)
    with pytest.raises(ExclusiveWriterError, match="CHAIN_WRITER_AUTHORITY_FILE"):
        assert_exclusive_writer(
            _app_settings("production", "pharmasentinel-ai"),
            _ledger_settings(tmp_path),
        )


def test_duplicate_backend_process_lock_rejected(tmp_path):
    lock_file = tmp_path / "writer.lock"
    l1 = WriterProcessLock(lock_file)
    l2 = WriterProcessLock(lock_file)
    l1.acquire()
    try:
        with pytest.raises(ExclusiveWriterError, match="already holds"):
            l2.acquire()
    finally:
        l1.release()
