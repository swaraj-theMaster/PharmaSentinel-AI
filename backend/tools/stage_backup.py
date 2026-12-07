"""Verified project backup (Stage 11). Run ONLY while scripts\\stop-all.ps1 has stopped the services, so the
Besu databases and the emulator export are closed and consistent.

    backend\\.venv\\Scripts\\python backend\\tools\\stage_backup.py backups\\stage10_before_stage11_2026-12-02
    backend\\.venv\\Scripts\\python backend\\tools\\stage_backup.py --verify backups\\stage10_before_stage11_2026-12-02

Copies: source code + docs + scripts, the saved Firebase emulator data (Firestore incl. investigations and durable
jobs, Auth, RTDB, Storage document files), the Besu node data + genesis + keys of the DEVELOPMENT chain, the
contract deployment manifest, the ML model store, research exports and the bundled map assets. Writes
MANIFEST.json (SHA-256 of every file) and then re-reads every copied file to verify it. Never deletes anything.
Excluded: .git (never touched), virtual environments, node_modules, Flutter build caches, tool binaries,
the isolated Besu TEST network and other backups.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INCLUDE = ["README.md", ".gitignore", "PharmaSentinel_AI_Master_Blueprint_V2.docx", "backend", "frontend",
           "blockchain", "firebase", "scripts", "docs"]
EXCLUDE_DIRS = {".git", ".venv", "venv", "node_modules", "build", ".dart_tool", "__pycache__", ".pytest_cache",
                "test-network-data", ".test-tmp", "model-backups", ".idea", ".gradle", "cache", "out"}
EXCLUDE_PREFIX = ("blockchain/test-network-data", "blockchain/lib", "firebase/.test-tmp")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def files() -> list[Path]:
    out = []
    for name in INCLUDE:
        p = ROOT / name
        if p.is_file():
            out.append(p)
            continue
        for d, dirs, fs in os.walk(p):
            rel = Path(d).relative_to(ROOT).as_posix()
            dirs[:] = [x for x in dirs if x not in EXCLUDE_DIRS and not f"{rel}/{x}".startswith(EXCLUDE_PREFIX)]
            # blockchain/out is the Foundry build output; backend/exports/cache etc. are reproducible
            for f in fs:
                if f.endswith((".log", ".lock")) and "network-data" not in rel:
                    continue
                out.append(Path(d) / f)
    return out


def verify(dest: Path) -> dict:
    man = json.loads((dest / "MANIFEST.json").read_text(encoding="utf-8"))
    bad = [r for r, h in man["files"].items() if not (dest / r).is_file() or sha256(dest / r) != h["sha256"]]
    return {"files": len(man["files"]), "mismatched": bad}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dest")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    dest = (ROOT / a.dest).resolve() if not Path(a.dest).is_absolute() else Path(a.dest)
    if a.verify:
        r = verify(dest)
        print(json.dumps(r, indent=1))
        return 1 if r["mismatched"] else 0
    if dest.exists():
        print(f"{dest} already exists – choose a new name (backups are never overwritten).")
        return 2
    t0 = time.time()
    entries = {}
    total = 0
    for src in files():
        rel = src.relative_to(ROOT).as_posix()
        dst = dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        size = src.stat().st_size
        total += size
        entries[rel] = {"sha256": sha256(src), "bytes": size}
    groups: dict[str, int] = {}
    for rel in entries:
        top = "/".join(rel.split("/")[:2]) if rel.count("/") else rel
        groups[top] = groups.get(top, 0) + 1
    key = {k: entries[k]["sha256"] for k in entries if k.endswith((
        "blockchain/deployment/ledger-deployment.json", "network-data/genesis.json", "registry.json",
        "frontend/assets/maps/india_states.geojson", "firebase-export-metadata.json"))}
    manifest = {"created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "root": str(ROOT), "fileCount": len(entries),
                "bytes": total, "groups": groups, "keyChecksums": key, "files": entries,
                "excluded": sorted(EXCLUDE_DIRS) + list(EXCLUDE_PREFIX)}
    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    r = verify(dest)
    print(json.dumps({"dest": str(dest), "files": len(entries), "MB": round(total / 1e6, 1),
                      "seconds": round(time.time() - t0, 1), "verified": not r["mismatched"],
                      "mismatched": r["mismatched"][:5], "keyChecksums": key}, indent=1))
    return 1 if r["mismatched"] else 0


if __name__ == "__main__":
    sys.exit(main())
