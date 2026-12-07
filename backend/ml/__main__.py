"""Stage 9 research commands (run from backend/ with the venv Python; scripts\\ml-*.ps1 wrap them):

    python -m ml generate  --mode small|medium|full [--seed 20261201]
    python -m ml check     --dataset full-s20261201
    python -m ml train     --dataset full-s20261201 [--activate]
    python -m ml models                      # list versions + the active one per kind
    python -m ml validate  --kind shipment --version <v>
    python -m ml activate  --kind shipment --version <v>
    python -m ml batch     --dataset full-s20261201      # batch research inference with the ACTIVE models
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config as C


def _ds(name: str) -> Path:
    p = Path(name)
    return p if p.is_absolute() else C.DATASETS_DIR / name


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")   # Windows consoles default to cp1252
    ap = argparse.ArgumentParser(prog="python -m ml")
    ap.add_argument("cmd", choices=["generate", "check", "train", "models", "validate", "activate", "batch", "backup"])
    ap.add_argument("--mode", default="full", choices=list(C.SIZES))
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--dataset")
    ap.add_argument("--kind", choices=list(C.KINDS))
    ap.add_argument("--version")
    ap.add_argument("--activate", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "generate":
        from .generator import generate

        r = generate(a.mode, a.seed)
        print(json.dumps({"dir": r["dir"], "seconds": r["seconds"],
                          "rows": {k: v["rows"] for k, v in r["files"].items()}}, indent=1))
    elif a.cmd == "check":
        from . import checks

        v = checks.validate(_ds(a.dataset))
        e = checks.eda(_ds(a.dataset))
        for c in v["checks"]:
            print(("PASS " if c["passed"] else "FAIL ") + c["check"], c["detail"])
        print(json.dumps(e, indent=1))
        return 0 if v["passed"] else 1
    elif a.cmd == "train":
        from .train import train_all

        r = train_all(_ds(a.dataset), activate=a.activate)
        print(json.dumps({"run": r["run"], **{k: {x: s[x] for x in ("version", "split", "threshold", "test",
                                                                     "rules_test", "activated")}
                                              for k, s in r["summary"].items()}}, indent=1, default=str))
    elif a.cmd == "models":
        from . import registry as R

        print(json.dumps({k: {"active": (R.registry().get(k) or {}).get("active"), "versions": R.versions(k)}
                          for k in C.KINDS}, indent=1))
    elif a.cmd == "validate":
        from . import registry as R

        v = R.validate(a.kind, a.version)
        print(json.dumps(v, indent=1))
        return 0 if v["valid"] else 1
    elif a.cmd == "activate":
        from . import registry as R

        print(json.dumps(R.activate(a.kind, a.version, note="manual activation"), indent=1))
    elif a.cmd == "backup":
        from . import registry as R

        r = R.backup()
        print(json.dumps(r, indent=1))
        return 0 if r["ok"] else 1
    elif a.cmd == "batch":
        from .inference import batch_research

        print(json.dumps(batch_research(_ds(a.dataset)), indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
