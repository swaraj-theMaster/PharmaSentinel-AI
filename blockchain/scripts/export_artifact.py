"""Copies the Foundry build output into the stable artifact the backend reads (Stage 8).

blockchain/artifacts/forge-out/PharmaSentinelLedger.sol/PharmaSentinelLedger.json
  -> blockchain/artifacts/PharmaSentinelLedger.json  {abi, bytecode, deployedBytecode, compiler, evmVersion}
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

BC = Path(__file__).resolve().parents[1]
NAME = "PharmaSentinelLedger"   # Stage 11: optional argument = contract name (e.g. PharmaSentinelReconciliation)


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else NAME
    SRC = BC / "artifacts" / "forge-out" / f"{name}.sol" / f"{name}.json"
    DST = BC / "artifacts" / f"{name}.json"
    art = json.loads(SRC.read_text(encoding="utf-8"))
    meta = art.get("metadata") or {}
    if isinstance(meta, str):
        meta = json.loads(meta)
    compiler = (meta.get("compiler") or {}).get("version") or "0.8.30"
    evm = ((meta.get("settings") or {}).get("evmVersion")) or "shanghai"
    out = {"contractName": name, "abi": art["abi"], "bytecode": art["bytecode"]["object"],
           "deployedBytecode": art["deployedBytecode"]["object"], "compiler": f"solc {compiler}",
           "evmVersion": evm, "source": f"blockchain/contracts/{name}.sol",
           "sourceSha256": hashlib.sha256((BC / "contracts" / f"{name}.sol").read_bytes()).hexdigest()}
    DST.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"ABI + bytecode exported to {DST.relative_to(BC.parent)} ({compiler}, evm {evm})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
