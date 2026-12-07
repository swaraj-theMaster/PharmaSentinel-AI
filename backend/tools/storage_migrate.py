"""Migrate document blobs from a Firebase Storage emulator export to PrivateFileStorage.

Usage:
    python backend/tools/storage_migrate.py --source-export firebase/emulator-data --dest-dir C:\YOUR_PRIVATE_DIRECTORY\documents --dry-run
    python backend/tools/storage_migrate.py --source-export firebase/emulator-data --dest-dir C:\YOUR_PRIVATE_DIRECTORY\documents
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.storage import PrivateFileStorage


def load_export_objects(export_dir: Path) -> list[dict]:
    meta_dir = export_dir / "storage_export" / "metadata"
    blobs_dir = export_dir / "storage_export" / "blobs"
    if not meta_dir.is_dir():
        raise FileNotFoundError(f"Storage export metadata not found: {meta_dir}")
    out = []
    for meta_file in sorted(meta_dir.glob("*.json")):
        m = json.loads(meta_file.read_text(encoding="utf-8"))
        blob_file = blobs_dir / meta_file.stem
        if not blob_file.is_file():
            raise FileNotFoundError(f"Missing blob for {m.get('name')}: {blob_file}")
        data = blob_file.read_bytes()
        expected_size = int(m.get("size", -1))
        if expected_size >= 0 and len(data) != expected_size:
            raise ValueError(f"Size mismatch for {m['name']}: expected {expected_size}, got {len(data)}")
        out.append({
            "name": m["name"],
            "contentType": m.get("contentType", "application/octet-stream"),
            "metadata": m.get("metadata") or {},
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "blob": blob_file,
        })
    return out


def migrate_from_export(export_dir: Path, dest_dir: Path, *, dry_run: bool = False) -> dict:
    objects = load_export_objects(export_dir)
    if dry_run:
        return {
            "dryRun": True,
            "sourceExport": str(export_dir),
            "destDir": str(dest_dir),
            "totalFiles": len(objects),
            "totalBytes": sum(o["size"] for o in objects),
            "verified": True,
        }

    store = PrivateFileStorage(dest_dir)
    migrated = 0
    verified = 0
    for obj in objects:
        data = obj["blob"].read_bytes()
        store.upload(obj["name"], data, obj["contentType"], obj["metadata"])
        migrated += 1
        if not store.verify_checksum(obj["name"], obj["sha256"]):
            raise RuntimeError(f"Checksum verification failed after migration for {obj['name']}")
        verified += 1
    return {
        "dryRun": False,
        "sourceExport": str(export_dir),
        "destDir": str(dest_dir),
        "totalFiles": len(objects),
        "migrated": migrated,
        "verifiedChecksums": verified,
        "totalBytes": sum(o["size"] for o in objects),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-export", required=True)
    ap.add_argument("--dest-dir", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    res = migrate_from_export(Path(args.source_export), Path(args.dest_dir), dry_run=args.dry_run)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
