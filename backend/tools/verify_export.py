"""Verifies an emulator export folder BEFORE it replaces the previous save (Stage 4).

    python tools/verify_export.py <export folder> [--live]

Checks
1. firebase-export-metadata.json lists Firestore, Auth, Realtime Database AND Storage
   (a save without Storage is a failure – it would lose uploaded documents);
2. every exported Storage object has its blob file with the recorded size;
3. with --live (emulators running): every object in the live Storage emulator is in
   the export with the same size, and every document record's file in the export has
   the SHA-256 checksum stored in Firestore.

Exit code 0 = complete and consistent, 1 = problems (printed), 2 = usage error.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))


def exported_objects(folder: Path) -> dict[str, dict]:
    meta_dir = folder / "storage_export" / "metadata"
    out = {}
    for f in sorted(meta_dir.glob("*.json")) if meta_dir.exists() else []:
        m = json.loads(f.read_text(encoding="utf-8"))
        blob = folder / "storage_export" / "blobs" / f.stem
        out[m["name"]] = {"size": int(m.get("size", -1)), "blob": blob}
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    folder = Path(argv[0])
    live = "--live" in argv
    problems: list[str] = []
    meta_file = folder / "firebase-export-metadata.json"
    if not meta_file.exists():
        print(f"[X] {meta_file} is missing - the export did not complete.")
        return 1
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    for part in ("firestore", "auth", "database", "storage"):
        if part not in meta or not (folder / meta[part]["path"]).exists():
            problems.append(f"{part} is missing from the export")
    objects = exported_objects(folder)
    for name, o in objects.items():
        if not o["blob"].exists():
            problems.append(f"file of {name} is missing in the export")
        elif o["blob"].stat().st_size != o["size"]:
            problems.append(f"file of {name} has the wrong size in the export")
    checked_docs = 0
    if live and not problems:
        from app.firebase import db
        from seed.loader import storage_client

        for obj in storage_client().list(prefix=""):
            e = objects.get(obj.name)
            if e is None:
                problems.append(f"live object {obj.name} is not in the export")
            elif e["size"] != obj.size:
                problems.append(f"live object {obj.name} has a different size in the export")
        for snap in db().collection("documents").stream():
            d = snap.to_dict()
            path, digest = d.get("storagePath"), d.get("sha256")
            if not path or not digest:
                continue
            e = objects.get(path)
            if e is None or not e["blob"].exists():
                problems.append(f"{d['id']}: its file {path} is not in the export")
                continue
            if hashlib.sha256(e["blob"].read_bytes()).hexdigest() != digest:
                problems.append(f"{d['id']}: exported file checksum does not match the record")
            checked_docs += 1
    if problems:
        print("[X] The export is NOT complete:")
        for p in problems:
            print("    -", p)
        return 1
    extra = f", {checked_docs} document files match their SHA-256 checksums" if live else ""
    print(f"[ok] Export complete: Firestore, Auth, Realtime Database and Storage ({len(objects)} files){extra}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
