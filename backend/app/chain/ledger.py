"""``BlockchainLedger`` – the one adapter between FastAPI and the smart contract (Stage 8).

The same class talks to Anvil (isolated tests) and Hyperledger Besu (the application):
only the settings differ (RPC URLs, chain ID, deployment manifest, key file).
All signing happens here, on the backend; users never need wallets.

Every value this module reports (transaction hash, block number / hash, log index,
gas, fee) is read back from the node – nothing is invented. Transactions use a
gas price of 0 (the Besu network is configured for free gas: ``zeroBaseFee`` +
``--min-gas-price=0``), so no cryptocurrency exists or is needed.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any

from eth_account import Account
from eth_hash.auto import keccak
from web3 import Web3
from web3.exceptions import BlockNotFound, ContractCustomError, ContractLogicError, TransactionNotFound
from web3.middleware import ExtraDataToPOAMiddleware

from .config import ABI_FILE, LedgerConfigError, LedgerSettings, read_private_key


class LedgerUnavailable(RuntimeError):
    """No configured node answered (stopped, timeout, no quorum …). Events stay pending."""


class LedgerIdentityError(RuntimeError):
    """Wrong chain or wrong contract behind the configured endpoint – never submit."""


@dataclass
class SubmittedTx:
    tx_hash: str
    raw_tx: str
    nonce: int
    sender: str


def _hex(b) -> str:
    if b is None:
        return None  # type: ignore[return-value]
    if isinstance(b, str):
        return b if b.startswith("0x") else "0x" + b
    return "0x" + bytes(b).hex()


def make_web3(url: str, timeout: float = 6) -> Web3:
    """Web3 for one local node. QBFT blocks carry the validator list / seals in ``extraData`` (more than
    32 bytes), so Web3.py's documented PoA middleware is required to read them (harmless on Anvil)."""
    w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": timeout}))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    return w3


def load_abi(name: str = "PharmaSentinelLedger") -> list[dict]:
    path = ABI_FILE if name == "PharmaSentinelLedger" else ABI_FILE.with_name(f"{name}.json")
    if not path.exists():
        raise LedgerConfigError(f"Contract ABI {path} is missing. Run scripts\\blockchain-setup.ps1 "
                                "(compiles the contract with Foundry).")
    return json.loads(path.read_text(encoding="utf-8"))["abi"]


def _error_selectors(abi: list[dict]) -> dict[str, str]:
    out = {}
    for item in abi:
        if item.get("type") == "error":
            sig = f"{item['name']}({','.join(i['type'] for i in item.get('inputs', []))})"
            out["0x" + keccak(sig.encode()).hex()[:8]] = item["name"]
    return out


class BlockchainLedger:
    """Web3.py implementation of the ledger port (Anvil + Besu)."""

    def __init__(self, settings: LedgerSettings, manifest: dict | None = None, writer_key: str | None = None,
                 contract: str = "ledger") -> None:
        """``contract`` = "ledger" (the deployed PharmaSentinelLedger) or "reconciliation" (Stage 11 companion
        PharmaSentinelReconciliation on the same chain; same interface, own manifest and sequence)."""
        self.settings = settings
        self.kind = contract
        self.contract_name = "PharmaSentinelReconciliation" if contract == "reconciliation" else "PharmaSentinelLedger"
        if manifest is not None:
            self.manifest = manifest
        else:
            self.manifest = settings.recon_manifest() if contract == "reconciliation" else settings.manifest()
        if self.manifest is None:
            where = settings.recon_path if contract == "reconciliation" else settings.manifest_path
            raise LedgerConfigError(f"No {self.contract_name} deployment manifest at {where}. Deploy the contract "
                                    "once with scripts\\blockchain-deploy.ps1.")
        self.abi = load_abi(self.contract_name)
        self.errors = _error_selectors(self.abi)
        self.address = Web3.to_checksum_address(self.manifest["contractAddress"])
        self._key = writer_key
        self._account = None
        self._w3: Web3 | None = None
        self._lock = threading.RLock()
        self._identity_checked_at = 0.0

    # ------------------------------------------------------------------ connection
    def _connect(self) -> Web3:
        last: Exception | None = None
        for url in self.settings.rpc_urls:
            w3 = make_web3(url)
            try:
                w3.eth.block_number  # noqa: B018 – a cheap liveness probe
                return w3
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise LedgerUnavailable(f"No blockchain node answered ({type(last).__name__ if last else 'no URL'}).")

    @property
    def w3(self) -> Web3:
        with self._lock:
            if self._w3 is None:
                self._w3 = self._connect()
            return self._w3

    def _call(self, fn):
        """Runs fn(w3); on a connection problem reconnects once (failover to the next URL)."""
        for attempt in (1, 2):
            try:
                return fn(self.w3)
            except (LedgerIdentityError, ContractLogicError, ContractCustomError, TransactionNotFound):
                raise
            except LedgerUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001 – network errors from requests/urllib3
                name = type(exc).__name__
                if not any(k in name for k in ("Connection", "Timeout", "HTTPError", "ProtocolError", "RemoteDisc")) \
                        and "connect" not in str(exc).lower() and "timed out" not in str(exc).lower():
                    raise
                with self._lock:
                    self._w3 = None
                if attempt == 2:
                    raise LedgerUnavailable(f"Blockchain node unavailable ({name}).") from exc
        raise LedgerUnavailable("unreachable")

    @property
    def contract(self):
        return self.w3.eth.contract(address=self.address, abi=self.abi)

    @property
    def account(self):
        if self._account is None:
            key = self._key or read_private_key(self.settings.key_file)
            self._account = Account.from_key(key)
        return self._account

    # ------------------------------------------------------------------ identity
    def check_identity(self, force: bool = False) -> dict:
        """Chain ID and deployed contract code must match the manifest (else LedgerIdentityError)."""
        if not force and time.monotonic() - self._identity_checked_at < 30:
            return {"ok": True, "cached": True}

        def fn(w3):
            cid = int(w3.eth.chain_id)
            if cid != int(self.manifest["chainId"]):
                raise LedgerIdentityError(f"Wrong chain: the node reports chain ID {cid}, the manifest expects "
                                          f"{self.manifest['chainId']}. Nothing was submitted.")
            code = bytes(w3.eth.get_code(self.address))
            if not code:
                raise LedgerIdentityError(f"No contract at {self.address} on chain {cid}. Nothing was submitted.")
            h = "0x" + keccak(code).hex()
            if h != self.manifest["runtimeCodeHash"]:
                raise LedgerIdentityError(f"The contract at {self.address} is not the deployed {self.contract_name} "
                                          "(runtime code hash differs). Nothing was submitted.")
            return {"ok": True, "chainId": cid, "codeHash": h}

        out = self._call(fn)
        self._identity_checked_at = time.monotonic()
        return out

    # ------------------------------------------------------------------ reads
    def status(self) -> dict:
        def fn(w3):
            latest = w3.eth.get_block("latest")
            out = {"chainId": int(w3.eth.chain_id), "latestBlock": int(latest["number"]),
                   "latestBlockHash": _hex(latest["hash"]), "latestBlockTime": int(latest["timestamp"]),
                   "gasPrice": int(w3.eth.gas_price), "peerCount": None, "validators": None,
                   "eventCount": int(self.contract.functions.eventCount().call())}
            try:
                out["peerCount"] = int(w3.net.peer_count)
            except Exception:  # noqa: BLE001 – Anvil has no peers
                pass
            try:
                resp = w3.provider.make_request("qbft_getValidatorsByBlockNumber", ["latest"])
                if "result" in resp:
                    out["validators"] = [Web3.to_checksum_address(v) for v in resp["result"]]
            except Exception:  # noqa: BLE001 – not a QBFT node (Anvil)
                pass
            return out

        return self._call(fn)

    def event_count(self) -> int:
        return int(self._call(lambda w3: self.contract.functions.eventCount().call()))

    def exists(self, event_id: str) -> bool:
        return bool(self._call(lambda w3: self.contract.functions.exists(bytes.fromhex(event_id[2:])).call()))

    def get_event(self, event_id: str) -> dict | None:
        def fn(w3):
            c = self.contract
            if not c.functions.exists(bytes.fromhex(event_id[2:])).call():
                return None
            r = c.functions.getEvent(bytes.fromhex(event_id[2:])).call()
            return {"payloadHash": _hex(r[0]), "entityRef": _hex(r[1]), "sequence": int(r[2]),
                    "operationTime": int(r[3]), "anchoredAt": int(r[4]), "blockNumber": int(r[5]),
                    "eventType": int(r[6]), "schemaVersion": int(r[7]), "origin": int(r[8]), "writer": r[9]}

        return self._call(fn)

    def find_anchor_log(self, event_id: str) -> dict | None:
        """The LifecycleEventAnchored log of an event (used to recover lost confirmations)."""
        def fn(w3):
            ev = self.contract.events.LifecycleEventAnchored
            logs = ev.get_logs(argument_filters={"eventId": bytes.fromhex(event_id[2:])},
                               from_block=int(self.manifest.get("deployBlock", 0)), to_block="latest")
            return self._log_json(logs[0]) if logs else None

        return self._call(fn)

    def _log_json(self, lg) -> dict:
        a = lg["args"]
        return {"eventId": _hex(a["eventId"]), "sequence": int(a["sequence"]), "eventType": int(a["eventType"]),
                "payloadHash": _hex(a["payloadHash"]), "entityRef": _hex(a["entityRef"]),
                "operationTime": int(a["operationTime"]), "origin": int(a["origin"]),
                "schemaVersion": int(a["schemaVersion"]), "writer": a["writer"],
                "txHash": _hex(lg["transactionHash"]), "blockNumber": int(lg["blockNumber"]),
                "blockHash": _hex(lg["blockHash"]), "logIndex": int(lg["logIndex"]), "address": lg["address"]}

    def receipt(self, tx_hash: str) -> dict | None:
        def fn(w3):
            try:
                r = w3.eth.get_transaction_receipt(tx_hash)
            except TransactionNotFound:
                return None
            logs = []
            if int(r["status"]) == 1:
                for lg in self.contract.events.LifecycleEventAnchored().process_receipt(r):
                    logs.append(self._log_json(lg))
            gas_used = int(r["gasUsed"])
            price = int(r.get("effectiveGasPrice", 0) or 0)
            return {"txHash": _hex(r["transactionHash"]), "status": int(r["status"]),
                    "blockNumber": int(r["blockNumber"]), "blockHash": _hex(r["blockHash"]),
                    "gasUsed": gas_used, "effectiveGasPrice": price, "feeWei": gas_used * price,
                    "from": r["from"], "to": r["to"], "contractAddress": r.get("contractAddress"), "logs": logs}

        return self._call(fn)

    def transaction(self, tx_hash: str) -> dict | None:
        def fn(w3):
            try:
                t = w3.eth.get_transaction(tx_hash)
            except TransactionNotFound:
                return None
            return {"txHash": _hex(t["hash"]), "from": t["from"], "to": t.get("to"), "nonce": int(t["nonce"]),
                    "gas": int(t["gas"]), "gasPrice": int(t.get("gasPrice") or 0),
                    "blockNumber": None if t.get("blockNumber") is None else int(t["blockNumber"]),
                    "input": _hex(t["input"])[:10] + "…", "value": int(t["value"])}

        return self._call(fn)

    def block(self, number: int | str) -> dict | None:
        def fn(w3):
            b = w3.eth.get_block(number)
            return {"number": int(b["number"]), "hash": _hex(b["hash"]), "parentHash": _hex(b["parentHash"]),
                    "timestamp": int(b["timestamp"]), "transactionCount": len(b["transactions"]),
                    "transactions": [_hex(t) for t in b["transactions"]][:50], "gasUsed": int(b["gasUsed"]),
                    "gasLimit": int(b["gasLimit"]), "miner": b.get("miner"),
                    "baseFeePerGas": int(b.get("baseFeePerGas") or 0),
                    # The PoA middleware moves QBFT's extraData (validators + seals) to proofOfAuthorityData.
                    "extraDataBytes": len(bytes(b.get("proofOfAuthorityData") or b.get("extraData") or b""))}

        try:
            return self._call(fn)
        except LedgerUnavailable:
            raise
        except BlockNotFound:
            return None

    # ------------------------------------------------------------------ writes
    def nonce(self) -> int:
        return int(self._call(lambda w3: w3.eth.get_transaction_count(self.account.address, "pending")))

    def build_anchor_tx(self, events: list[dict], nonce: int) -> SubmittedTx:
        """Signs (does NOT send) one anchorEvents transaction. The hash is known before broadcasting,
        so it can be stored durably first (recovery after a crash)."""
        items = [(bytes.fromhex(e["eventId"][2:]), int(e["sequence"]), int(e["eventType"]), int(e["schemaVersion"]),
                  int(e["origin"]), bytes.fromhex(e["payloadHash"][2:]), bytes.fromhex(e["entityRef"][2:]),
                  int(e["operationTime"])) for e in events]

        def fn(w3):
            # Stage 13: every signing path re-checks writer authority against the LIVE chain id (fail-closed).
            from ..firebase import settings as app_settings
            from .exclusive_writer import authorize_operational_writer

            authorize_operational_writer(app_settings(), self.settings, live_chain_id=int(w3.eth.chain_id))
            fn_call = self.contract.functions.anchorEvents(items)
            gas = int(fn_call.estimate_gas({"from": self.account.address}) * 1.25) + 20_000
            tx = fn_call.build_transaction({"from": self.account.address, "nonce": nonce, "gas": gas, "gasPrice": 0,
                                            "chainId": int(self.manifest["chainId"])})
            signed = self.account.sign_transaction(tx)
            return SubmittedTx(tx_hash=_hex(signed.hash), raw_tx=_hex(signed.raw_transaction), nonce=nonce,
                               sender=self.account.address)

        return self._call(fn)

    def broadcast(self, raw_tx: str) -> str:
        def fn(w3):
            try:
                return _hex(w3.eth.send_raw_transaction(raw_tx))
            except Exception as exc:  # noqa: BLE001 – Web3RPCError / ValueError depending on the node
                # "already known" / "nonce too low": the same signed transaction was sent before –
                # the caller looks up the receipt / the contract instead of sending anything new.
                msg = str(exc).lower()
                if "known" in msg or "nonce too low" in msg or "already" in msg or "replacement" in msg:
                    return None
                raise

        return self._call(fn)

    def wait_receipt(self, tx_hash: str, timeout_s: float | None = None) -> dict | None:
        deadline = time.monotonic() + (timeout_s if timeout_s is not None else self.settings.receipt_timeout_s)
        while time.monotonic() < deadline:
            r = self.receipt(tx_hash)
            if r is not None:
                return r
            time.sleep(0.4)
        return None

    def explain_revert(self, events: list[dict]) -> str:
        """Re-simulates the call to decode the custom error (e.g. DuplicateEvent, OutOfOrder, InvalidInput)."""
        items = [(bytes.fromhex(e["eventId"][2:]), int(e["sequence"]), int(e["eventType"]), int(e["schemaVersion"]),
                  int(e["origin"]), bytes.fromhex(e["payloadHash"][2:]), bytes.fromhex(e["entityRef"][2:]),
                  int(e["operationTime"])) for e in events]
        try:
            self._call(lambda w3: self.contract.functions.anchorEvents(items).call({"from": self.account.address}))
            return "no revert on re-simulation"
        except ContractCustomError as exc:
            data = exc.data if isinstance(exc.data, str) else str(exc)
            return self.errors.get(data[:10], data[:10])
        except ContractLogicError as exc:
            return str(exc)[:200]

    def call_as(self, sender: str, events: list[dict]) -> str:
        """Simulates anchorEvents from another address (used to prove unauthorized writers are refused)."""
        items = [(bytes.fromhex(e["eventId"][2:]), int(e["sequence"]), int(e["eventType"]), int(e["schemaVersion"]),
                  int(e["origin"]), bytes.fromhex(e["payloadHash"][2:]), bytes.fromhex(e["entityRef"][2:]),
                  int(e["operationTime"])) for e in events]
        try:
            self._call(lambda w3: self.contract.functions.anchorEvents(items).call({"from": sender}))
            return "accepted"
        except ContractCustomError as exc:
            data = exc.data if isinstance(exc.data, str) else str(exc)
            return self.errors.get(data[:10], data[:10])


def is_writer(ledger: BlockchainLedger, address: str) -> bool:
    return bool(ledger._call(lambda w3: ledger.contract.functions.isWriter(Web3.to_checksum_address(address)).call()))


def to_unix(dt: Any) -> int:
    return int(dt.timestamp())
