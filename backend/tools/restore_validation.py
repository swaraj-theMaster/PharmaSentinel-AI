"""Stage 11 (Module AB): ISOLATED restore validation of a coordinated save – nothing of the development data is
changed.

Part 1 (chain, this script): copies the VERIFIED chain backup (blockchain/backups/latest, written by stop-all) to a
temporary folder, starts ONE Besu node from that copy on separate ports (RPC 28545, P2P 32303, no peers, discovery
off) and checks: chain ID, the runtime code of BOTH contracts against their manifests, the event counts of both
contracts, and the receipts of given transaction hashes. Then the node is stopped and the copy deleted.

Part 2 (Firestore + documents): run `restore_validation.py --firestore EXPORT_COPY` inside
`firebase emulators:exec --config firebase.test.json --import EXPORT_COPY …` – it counts every collection and
re-hashes every stored document file against the SHA-256 recorded in its document record.

    backend\\.venv\\Scripts\\python backend\\tools\\restore_validation.py --chain --tx 0x… --tx 0x…
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "blockchain" / "scripts"))


def rpc(url, method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        out = json.loads(r.read())
    if "error" in out:
        raise RuntimeError(out["error"])
    return out["result"]


def chain(tx_hashes: list[str]) -> dict:
    import besunet as B
    from eth_hash.auto import keccak

    src = ROOT / "blockchain" / "backups" / "latest"
    sums = json.loads((src / "checksums.json").read_text(encoding="utf-8"))["files"]
    tmp = Path(tempfile.mkdtemp(prefix="restore-chain-"))
    report: dict = {"source": str(src), "backupFiles": len(sums)}
    proc = None
    try:
        net = tmp / "network-data"
        shutil.copytree(src / "network-data", net)
        copied = {p.relative_to(net).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in net.rglob("*") if p.is_file()}
        report["copyMatchesChecksums"] = all(copied.get(k) == v for k, v in sums.items())
        node = net / "node1"
        cfg = node / "restore-config.toml"
        cfg.write_text("\n".join([
            f'data-path="{(node / "data").as_posix()}"', f'genesis-file="{(net / "genesis.json").as_posix()}"',
            f'node-private-key-file="{(node / "key").as_posix()}"', 'p2p-host="127.0.0.1"', 'p2p-interface="127.0.0.1"',
            "p2p-port=32303", "discovery-enabled=false", 'nat-method="NONE"', "max-peers=0",
            "rpc-http-enabled=true", 'rpc-http-host="127.0.0.1"', "rpc-http-port=28545",
            'rpc-http-api=["ETH","NET","WEB3","QBFT"]', 'host-allowlist=["localhost","127.0.0.1"]',
            "min-gas-price=0", 'sync-mode="FULL"', 'logging="WARN"']) + "\n", encoding="utf-8")
        proc = subprocess.Popen(B.besu_cmd([f"--config-file={cfg}"]), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, cwd=str(tmp))
        url = "http://127.0.0.1:28545"
        for _ in range(240):
            try:
                rpc(url, "eth_blockNumber")
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        report["chainId"] = int(rpc(url, "eth_chainId"), 16)
        report["latestBlock"] = int(rpc(url, "eth_blockNumber"), 16)
        contracts = {}
        for name in ("besu-local.json", "besu-local-reconciliation.json"):
            m = json.loads((src / name).read_text(encoding="utf-8"))
            code = bytes.fromhex(rpc(url, "eth_getCode", [m["contractAddress"], "latest"])[2:])
            sel = "0x" + keccak(b"eventCount()").hex()[:8]
            count = int(rpc(url, "eth_call", [{"to": m["contractAddress"], "data": sel}, "latest"]), 16)
            contracts[m["contract"]] = {"address": m["contractAddress"],
                                        "codeMatchesManifest": "0x" + keccak(code).hex() == m["runtimeCodeHash"],
                                        "eventCount": count}
        report["contracts"] = contracts
        rcs = {}
        for h in tx_hashes:
            rc = rpc(url, "eth_getTransactionReceipt", [h])
            rcs[h] = None if rc is None else {"status": int(rc["status"], 16), "blockNumber": int(rc["blockNumber"], 16),
                                              "to": rc["to"]}
        report["receipts"] = rcs
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(30)
            except subprocess.TimeoutExpired:
                proc.kill()
        time.sleep(2)
        shutil.rmtree(tmp, ignore_errors=True)
    return report


def firestore(export_dir: str) -> dict:
    from app.config import load_settings
    from app.firebase import db
    from app.storage import get_storage_client

    cfg = load_settings()
    store = get_storage_client(cfg)

    client = db()
    counts = {}
    for c in client.collections():
        counts[c.id] = sum(1 for _ in c.list_documents())
    files_ok, files_bad, checked = 0, [], 0
    for d in client.collection("documents").stream():
        x = d.to_dict()
        if not x.get("storagePath"):
            continue
        checked += 1
        data = store.download(x["storagePath"])
        if hashlib.sha256(data).hexdigest() == x.get("sha256"):
            files_ok += 1
        else:
            files_bad.append(d.id)
    meta = json.loads((Path(export_dir) / "firebase-export-metadata.json").read_text(encoding="utf-8"))
    return {"importedFrom": export_dir, "exportMetadata": meta, "collections": len(counts),
            "documentCounts": counts, "storedFilesChecked": checked, "filesMatchingSha256": files_ok,
            "filesMismatching": files_bad}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chain", action="store_true")
    ap.add_argument("--tx", action="append", default=[])
    ap.add_argument("--firestore")
    ap.add_argument("--out")
    a = ap.parse_args()
    res = chain(a.tx) if a.chain else firestore(a.firestore)
    text = json.dumps(res, indent=1, default=str)
    print(text)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
