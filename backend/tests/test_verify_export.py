"""The save verifier (tools/verify_export.py) refuses incomplete exports – Stage 4 persistence."""

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND / "tools"))

import verify_export  # noqa: E402


def make_export(root: Path, *, storage=True, blob_ok=True, size_ok=True) -> Path:
    meta = {"version": "15.37.0", "firestore": {"path": "firestore_export"}, "auth": {"path": "auth_export"},
            "database": {"path": "database_export"}}
    for part in ("firestore_export", "auth_export", "database_export"):
        (root / part).mkdir(parents=True)
    if storage:
        meta["storage"] = {"path": "storage_export"}
        (root / "storage_export" / "metadata").mkdir(parents=True)
        (root / "storage_export" / "blobs").mkdir(parents=True)
        data = b"%PDF-1.4 sample"
        (root / "storage_export" / "metadata" / "abc.json").write_text(json.dumps(
            {"name": "documents/ORG-M01/x.pdf", "size": len(data) if size_ok else 999}), encoding="utf-8")
        if blob_ok:
            (root / "storage_export" / "blobs" / "abc").write_bytes(data)
    (root / "firebase-export-metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    return root


def test_complete_export_passes(tmp_path):
    assert verify_export.main([str(make_export(tmp_path / "ok"))]) == 0


def test_export_without_storage_is_a_failure(tmp_path, capsys):
    assert verify_export.main([str(make_export(tmp_path / "nostorage", storage=False))]) == 1
    assert "storage is missing" in capsys.readouterr().out


def test_missing_or_damaged_files_are_failures(tmp_path):
    assert verify_export.main([str(make_export(tmp_path / "noblob", blob_ok=False))]) == 1
    assert verify_export.main([str(make_export(tmp_path / "size", size_ok=False))]) == 1
    assert verify_export.main([str(tmp_path / "does-not-exist")]) == 1
