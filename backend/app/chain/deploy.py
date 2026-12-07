"""Contract deployment + manifest (Stage 8). Used by scripts\\blockchain-deploy.ps1 and the tests.

A deployment is done ONCE per network. The manifest records only real values read back
from the node (transaction hash, block, contract address, runtime-code hash, gas used).
Deploying again is refused while the manifest's contract still exists on that chain.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from eth_account import Account
from eth_hash.auto import keccak
from web3 import Web3

from .config import ABI_FILE, check_local_url
from .ledger import make_web3


class DeployRefused(RuntimeError):
    pass


def artifact(name: str = "PharmaSentinelLedger") -> dict:
    """Stage 11: also the companion PharmaSentinelReconciliation artifact."""
    path = ABI_FILE if name == "PharmaSentinelLedger" else ABI_FILE.with_name(f"{name}.json")
    return json.loads(path.read_text(encoding="utf-8"))


def deploy(rpc_url: str, admin_key: str, writer_address: str, *, network: str, expected_chain_id: int,
           manifest_path: Path | None, extra: dict | None = None, recover: bool = True,
           contract_name: str = "PharmaSentinelLedger") -> dict:
    check_local_url(rpc_url)
    w3 = make_web3(rpc_url, 15)
    chain_id = int(w3.eth.chain_id)
    if chain_id != expected_chain_id:
        raise DeployRefused(f"The node reports chain {chain_id}, expected {expected_chain_id}. Not deploying.")
    if manifest_path is not None and manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if bytes(w3.eth.get_code(Web3.to_checksum_address(old["contractAddress"]))):
            raise DeployRefused(f"A {contract_name} is already deployed at {old['contractAddress']} on this chain "
                                "(see the manifest). Deployments are never repeated on startup.")
        raise DeployRefused(f"The manifest {manifest_path} exists but its contract is not on this chain. Refusing to "
                            "deploy silently – this looks like a different / reset chain. Move the old manifest away "
                            "only if you intentionally start a new chain (and label any re-anchoring).")
    art = artifact(contract_name)
    admin = Account.from_key(admin_key)
    found = find_existing_deployment(w3, admin.address, art, writer_address) if recover else None
    if found is not None:
        # An earlier deployment by this admin is already on chain (e.g. its manifest could not be written):
        # record THAT contract instead of deploying a second one.
        rc = found
        return _manifest(w3, rc, admin, writer_address, chain_id, art, network, manifest_path,
                         {**(extra or {}), "recoveredFromChain": True}, contract_name)
    c = w3.eth.contract(abi=art["abi"], bytecode=art["bytecode"])
    ctor = c.constructor(Web3.to_checksum_address(writer_address))
    gas = int(ctor.estimate_gas({"from": admin.address}) * 1.2) + 50_000
    tx = ctor.build_transaction({"from": admin.address, "nonce": w3.eth.get_transaction_count(admin.address, "pending"),
                                 "gas": gas, "gasPrice": 0, "chainId": chain_id})
    signed = admin.sign_transaction(tx)
    h = w3.eth.send_raw_transaction(signed.raw_transaction)
    rc = w3.eth.wait_for_transaction_receipt(h, timeout=120, poll_latency=0.5)
    if int(rc["status"]) != 1:
        raise RuntimeError("The deployment transaction reverted.")
    return _manifest(w3, rc, admin, writer_address, chain_id, art, network, manifest_path, extra, contract_name)


def find_existing_deployment(w3, admin_address: str, art: dict, writer_address: str, max_blocks: int = 5000):
    """The admin's contract-creation receipt whose runtime code equals the compiled artifact AND that trusts
    the expected writer, or None."""
    if int(w3.eth.get_transaction_count(admin_address, "latest")) == 0:
        return None
    want = bytes.fromhex(art["deployedBytecode"].removeprefix("0x"))
    latest = int(w3.eth.block_number)
    for n in range(max(0, latest - max_blocks), latest + 1):
        b = w3.eth.get_block(n, full_transactions=True)
        for tx in b["transactions"]:
            if tx["from"].lower() == admin_address.lower() and tx.get("to") is None:
                rc = w3.eth.get_transaction_receipt(tx["hash"])
                if int(rc["status"]) == 1 and bytes(w3.eth.get_code(rc["contractAddress"])) == want:
                    c = w3.eth.contract(address=rc["contractAddress"], abi=art["abi"])
                    if c.functions.isWriter(Web3.to_checksum_address(writer_address)).call():
                        return rc
    return None


def _manifest(w3, rc, admin, writer_address, chain_id, art, network, manifest_path, extra,
              contract_name: str = "PharmaSentinelLedger") -> dict:
    address = rc["contractAddress"]
    code = bytes(w3.eth.get_code(address))
    block = w3.eth.get_block(rc["blockNumber"])
    manifest = {
        "network": network, "chainId": chain_id, "contract": contract_name,
        "contractAddress": address, "deployTxHash": "0x" + bytes(rc["transactionHash"]).hex(),
        "deployBlock": int(rc["blockNumber"]), "deployBlockHash": "0x" + bytes(block["hash"]).hex(),
        "deployBlockTime": int(block["timestamp"]), "deployGasUsed": int(rc["gasUsed"]),
        "deployEffectiveGasPrice": int(rc.get("effectiveGasPrice", 0) or 0),
        "adminAddress": admin.address, "writerAddress": Web3.to_checksum_address(writer_address),
        "runtimeCodeHash": "0x" + keccak(code).hex(), "compiler": art.get("compiler"),
        "evmVersion": art.get("evmVersion"), "abiFile": f"blockchain/artifacts/{contract_name}.json",
        "deployedAt": datetime.now(timezone.utc).isoformat(), **(extra or {}),
    }
    if manifest_path is not None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
