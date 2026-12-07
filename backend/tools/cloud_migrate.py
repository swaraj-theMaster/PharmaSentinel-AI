"""Typed, quota-aware Firestore export and import tool for Stage 12 (no paid GCS export).

Preserves Firestore types (timestamps, integers vs floats, bytes, GeoPoints,
DocumentReferences, nulls, nested maps/arrays, and subcollections).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

SCHEMA_VERSION = "stage12-typed-v1"
EXPECTED_CHAIN_ID = 2026118
EXPECTED_LEDGER_CONTRACT = "0x67FEF6e8dE2B33dFe85821c98FE5970Cfc1817E5"
EXPECTED_RECON_CONTRACT = "0x509c9ab5Bf0961802Aa22f58b3eB75e17fF72DcC"


def encode_value(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, datetime):
        dt = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return {"__type__": "timestamp", "value": dt.astimezone(timezone.utc).isoformat()}
    if isinstance(val, (bytes, bytearray)):
        return {"__type__": "bytes", "value": base64.b64encode(bytes(val)).decode("ascii")}
    if hasattr(val, "latitude") and hasattr(val, "longitude"):
        return {"__type__": "geopoint", "lat": float(val.latitude), "lng": float(val.longitude)}
    if hasattr(val, "path") and hasattr(val, "id") and hasattr(val, "parent"):
        return {"__type__": "docref", "path": val.path}
    if isinstance(val, list):
        return [encode_value(x) for x in val]
    if isinstance(val, dict):
        return {str(k): encode_value(v) for k, v in val.items()}
    return str(val)


def decode_value(val: Any, client: Any = None) -> Any:
    if isinstance(val, list):
        return [decode_value(x, client) for x in val]
    if isinstance(val, dict):
        t = val.get("__type__")
        if t == "timestamp":
            return datetime.fromisoformat(val["value"])
        if t == "bytes":
            return base64.b64decode(val["value"].encode("ascii"))
        if t == "geopoint":
            from google.cloud.firestore_v1 import GeoPoint

            return GeoPoint(val["lat"], val["lng"])
        if t == "docref":
            path = val["path"]
            if "/documents/" in path:
                path = path.split("/documents/", 1)[1]
            if client is not None:
                return client.document(path)
            return path
        return {k: decode_value(v, client) for k, v in val.items()}
    return val


def _export_collection(col_ref, prefix: str = "") -> list[dict]:
    records: list[dict] = []
    for snap in col_ref.stream():
        path = f"{prefix}{col_ref.id}/{snap.id}"
        records.append({"path": path, "data": encode_value(snap.to_dict() or {})})
        for sub in snap.reference.collections():
            records.extend(_export_collection(sub, prefix=f"{path}/"))
    return records


def export_firestore(client, out_dir: Path, *, source_project: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    all_records: list[dict] = []
    counts: dict[str, int] = {}
    for col in sorted(client.collections(), key=lambda c: c.id):
        recs = _export_collection(col)
        counts[col.id] = len(recs)
        all_records.extend(recs)
    all_records.sort(key=lambda r: r["path"])

    data_file = out_dir / "firestore_typed.json"
    payload = json.dumps({"schemaVersion": SCHEMA_VERSION, "records": all_records}, indent=1).encode("utf-8")
    data_file.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "sourceProject": source_project,
        "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "collectionCount": len(counts),
        "totalDocuments": len(all_records),
        "countsByCollection": counts,
        "dataSha256": digest,
        "expectedChainId": EXPECTED_CHAIN_ID,
        "expectedContracts": {
            "PharmaSentinelLedger": EXPECTED_LEDGER_CONTRACT,
            "PharmaSentinelReconciliation": EXPECTED_RECON_CONTRACT,
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def import_firestore(
    client,
    export_dir: Path,
    *,
    dest_project: str,
    dry_run: bool = False,
    batch_size: int = 250,
    max_writes: int = 12_000,
    overwrite: bool = False,
    checkpoint_file: Path | None = None,
) -> dict:
    manifest = json.loads((export_dir / "manifest.json").read_text(encoding="utf-8"))
    data_bytes = (export_dir / "firestore_typed.json").read_bytes()
    if hashlib.sha256(data_bytes).hexdigest() != manifest["dataSha256"]:
        raise ValueError("Export data SHA-256 mismatch; refusing import.")
    if manifest.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError(f"Unsupported schemaVersion: {manifest.get('schemaVersion')}")
    if not dest_project:
        raise ValueError("Destination project ID is required.")

    records = json.loads(data_bytes.decode("utf-8"))["records"]
    done_paths: set[str] = set()
    if checkpoint_file and checkpoint_file.is_file():
        done_paths = set(json.loads(checkpoint_file.read_text(encoding="utf-8")).get("done", []))

    pending = [r for r in records if r["path"] not in done_paths]
    if dry_run:
        return {
            "dryRun": True,
            "destProject": dest_project,
            "totalInExport": len(records),
            "alreadyDone": len(done_paths),
            "writesPlanned": len(pending),
            "fitsDailyBudget": len(pending) <= max_writes,
        }

    written = 0
    for i in range(0, len(pending), batch_size):
        if written >= max_writes:
            break
        chunk = pending[i : i + min(batch_size, max_writes - written)]
        if not overwrite:
            for r in chunk:
                if client.document(r["path"]).get().exists:
                    raise RuntimeError(f"Conflict: destination document already exists at {r['path']}")
        batch = client.batch()
        for r in chunk:
            batch.set(client.document(r["path"]), decode_value(r["data"], client))
        batch.commit()
        for r in chunk:
            done_paths.add(r["path"])
        written += len(chunk)
        if checkpoint_file:
            checkpoint_file.write_text(json.dumps({"done": sorted(done_paths)}), encoding="utf-8")

    # Read-back spot check on up to 5 newly written documents
    verified = 0
    for r in pending[: min(5, written)]:
        if client.document(r["path"]).get().exists:
            verified += 1

    return {
        "dryRun": False,
        "destProject": dest_project,
        "written": written,
        "remaining": len(records) - len(done_paths),
        "spotVerified": verified,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--out", required=True)
    im = sub.add_parser("import")
    im.add_argument("--source", required=True)
    im.add_argument("--dest-project", required=True)
    im.add_argument("--dry-run", action="store_true")
    im.add_argument("--overwrite", action="store_true")
    im.add_argument("--checkpoint")
    im.add_argument("--max-writes", type=int, default=12_000)
    args = ap.parse_args(argv)

    from app.firebase import db, settings

    s = settings()
    if args.cmd == "export":
        print(json.dumps(export_firestore(db(), Path(args.out), source_project=s.project_id), indent=2))
        return 0
    if args.dest_project != s.project_id:
        raise SystemExit(f"Destination project {args.dest_project!r} does not match active config {s.project_id!r}.")
    res = import_firestore(
        db(),
        Path(args.source),
        dest_project=args.dest_project,
        dry_run=args.dry_run,
        overwrite=args.overwrite,
        max_writes=args.max_writes,
        checkpoint_file=Path(args.checkpoint) if args.checkpoint else None,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
