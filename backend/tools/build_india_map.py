"""Builds the bundled offline India state / UT boundary asset (Stage 10, Module B).

Source (pinned): DataMeet "States/Admin2" shapefile, a community derivative of Survey of India boundaries
(states and UTs as of Jan 2020; J&K and Ladakh updated "as per latest SOI Map", Aug 2021), CC BY 4.0.
See docs/MAP_DATA_PROVENANCE.md. Steps:

1. verify the SHA-256 of the downloaded source files (they must match the pinned values);
2. simplify with mapshaper (topology-aware: shared borders are simplified once, so no gaps / overlaps appear
   between neighbours; ``keep-shapes`` keeps every small island state / UT);
3. attach the canonical PharmaSentinel state code (app.geo) to each feature – the build FAILS unless exactly the
   36 canonical regions come out, each once;
4. write ``frontend/assets/maps/india_states.geojson`` + a manifest with provenance, version and checksums.

    python tools/build_india_map.py --source <folder with Admin2.*> --mapshaper "npx --prefix <dir> mapshaper"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
from app import geo  # noqa: E402

OUT_DIR = BACKEND.parent / "frontend" / "assets" / "maps"
SOURCE_COMMIT = "b3fbbde595310b397a55d718e0958ce249a4fa1f"
PINNED = {
    "Admin2.shp": "b61ebc11a7487ce1c340d55fc9d0c1a2b63af1f73191fef691c11693c726130d",
    "Admin2.shx": "dc428a44ed20384b02c3c5971f2b200b15d429923b6cc770cae940d0af21016a",
    "Admin2.dbf": "4ec2f9b83263c85781bc9abf0d281d441b5e02377be124bda6b5d87bd9dc4ccd",
    "Admin2.prj": "a02a27b1d1982c8516d83398e85a3c8b1aef1713c13ef4d84d7bde17430c07c4",
}
SIMPLIFY = "2%"
PRECISION = 0.001          # degrees (≈ 110 m) – far below what a state-level map can show


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--mapshaper", required=True)
    a = ap.parse_args()
    src = Path(a.source)
    for f, want in PINNED.items():
        got = sha(src / f)
        if got != want:
            print(f"checksum mismatch for {f}: {got}")
            return 1
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "simplified.json"
        cmd = shlex.split(a.mapshaper, posix=False) + [str(src / "Admin2.shp"), "-simplify", SIMPLIFY, "keep-shapes",
                                                       "planar", "-clean", "-o", "format=geojson",
                                                       f"precision={PRECISION}", str(raw)]
        subprocess.run(cmd, check=True, shell=sys.platform == "win32")
        gj = json.loads(raw.read_text(encoding="utf-8"))
    feats, seen = [], {}
    for f in gj["features"]:
        props = f.get("properties") or {}
        src_name = next((str(v) for v in props.values() if isinstance(v, str) and v.strip()), "")
        code = geo.normalize(src_name)
        if code == geo.UNASSIGNED:
            print(f"unmapped source name: {src_name!r}")
            return 1
        if code in seen:
            print(f"duplicate region {code}: {src_name!r} and {seen[code]!r}")
            return 1
        seen[code] = src_name
        feats.append({"type": "Feature", "properties": {"code": code, "name": geo.name(code), "kind": geo.KINDS[code],
                                                        "sourceName": src_name},
                      "geometry": f["geometry"]})
    missing = sorted(set(geo.CODES) - set(seen))
    if missing or len(feats) != 36:
        print(f"expected the 36 canonical regions; missing {missing}, got {len(feats)}")
        return 1
    feats.sort(key=lambda x: x["properties"]["code"])
    out = {"type": "FeatureCollection", "features": feats}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asset = OUT_DIR / "india_states.geojson"
    asset.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    manifest = {
        "asset": "assets/maps/india_states.geojson", "assetSha256": sha(asset), "assetBytes": asset.stat().st_size,
        "version": "india-states-2021-psc1-s2", "regions": len(feats), "codeScheme": geo.SCHEME,
        "source": {"name": "DataMeet Community Maps – India State Boundaries (States/Admin2)",
                   "repository": "https://github.com/datameet/maps", "path": "States/Admin2.*",
                   "commit": SOURCE_COMMIT, "files": PINNED,
                   "lineage": "Community derivative of Survey of India boundaries; states/UTs updated to the Jan 2020 "
                              "status (PR #50); J&K and Ladakh updated 'as per latest SOI Map' (PR #70, Aug 2021); "
                              "Ladakh features merged (PR #73, Oct 2021)."},
        "license": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/",
                    "basis": "DataMeet maps README: 'Unless explicitly stated, all datasets in this repository is "
                             "shared under CC BY 4.0' (repository code: MIT).",
                    "attribution": "India state boundaries by DataMeet India community (CC BY 4.0), derived from "
                                   "Survey of India boundaries; simplified for PharmaSentinel AI."},
        "changes": f"Topology-aware simplification with mapshaper 0.6 (-simplify {SIMPLIFY} keep-shapes planar -clean), "
                   f"coordinates rounded to {PRECISION}°, canonical state codes added, original names kept as "
                   "sourceName.",
        "disclaimer": "Simplified display map for an academic prototype. Not an official Survey of India map; "
                      "boundaries are shown at small scale and are not authoritative.",
        "builtAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (OUT_DIR / "india_states.manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("assetSha256", "assetBytes", "regions", "version")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
