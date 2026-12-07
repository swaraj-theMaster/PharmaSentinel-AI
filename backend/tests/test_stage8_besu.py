"""Stage 8 – MANDATORY tests on a real Hyperledger Besu QBFT network (4 validators).

Runs only against the ISOLATED Besu test network (profile "test": chain ID 2026119, RPC
127.0.0.1:18545-18548, data in blockchain/test-network-data) – never the development chain –
and the isolated Firebase TEST emulators. Started by scripts\\blockchain-test-besu.ps1, which
sets PHARMA_BESU_TESTS=1. Every number written to backend/exports/stage8-besu-evidence.json is
measured here, on this machine.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from eth_account import Account
from web3 import Web3

from app.chain import events as E
from app.chain import verify as V
from app.chain.config import LedgerSettings
from app.chain.deploy import deploy
from app.chain.ledger import BlockchainLedger, is_writer, make_web3
from app.chain.worker import LedgerWorker
from app.firebase import db
from tests.test_api import err  # noqa: F401
from tests.test_stage8_ledger import all_events, new_batch, open_events

pytestmark = [pytest.mark.emulator, pytest.mark.besu,
              pytest.mark.skipif(os.environ.get("PHARMA_BESU_TESTS") != "1",
                                 reason="run scripts\\blockchain-test-besu.ps1 (isolated Besu test network)")]

REPO = Path(__file__).resolve().parents[2]
NET = REPO / "blockchain" / "test-network-data"
BESUNET = REPO / "blockchain" / "scripts" / "besunet.py"
EVIDENCE = REPO / "backend" / "exports" / "stage8-besu-evidence.json"
CHAIN_ID = 2026119
RPC = [f"http://127.0.0.1:{18545 + i}" for i in range(4)]


def record(key: str, value) -> None:
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(EVIDENCE.read_text(encoding="utf-8")) if EVIDENCE.exists() else {}
    data[key] = value
    data["_updatedAt"] = datetime.now(timezone.utc).isoformat()
    EVIDENCE.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def besunet(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, "PHARMA_BESU_PROFILE": "test"}
    r = subprocess.run([sys.executable, str(BESUNET), *args], env=env, capture_output=True, text=True, timeout=400)
    if check and r.returncode:
        raise AssertionError(f"besunet {args} failed: {r.stdout}\n{r.stderr}")
    return r


def w3(i: int = 0) -> Web3:
    return make_web3(RPC[i], 5)   # QBFT blocks need the PoA extraData middleware


def head(i: int = 0) -> int:
    return int(w3(i).eth.block_number)


def wait_blocks(n: int = 2, node: int = 0, timeout: float = 40) -> bool:
    start = head(node)
    t = time.time() + timeout
    while time.time() < t:
        if head(node) >= start + n:
            return True
        time.sleep(0.5)
    return False


class BesuChain:
    """A FRESH contract per test on the shared isolated network (deterministic event IDs restart with
    every wiped test database, so contracts are never shared between tests)."""

    def __init__(self, tmp: Path):
        keys = NET / "keys"
        self.admin_key = (keys / "admin.key").read_text().strip()
        self.writer_key = (keys / "writer.key").read_text().strip()
        self.writer = Account.from_key(self.writer_key)
        self.auditor = Account.from_key((keys / "auditor.key").read_text().strip())
        t0 = time.monotonic()
        self.manifest = deploy(RPC[0], self.admin_key, self.writer.address, network="besu-test",
                               expected_chain_id=CHAIN_ID, manifest_path=tmp / "besu-test.json", recover=False)
        self.deploy_seconds = round(time.monotonic() - t0, 2)
        self.settings = LedgerSettings(mode="besu", network="besu-test", chain_id=CHAIN_ID, consensus="QBFT",
                                       rpc_urls=tuple(RPC[:2]), manifest_path=tmp / "besu-test.json",
                                       key_file=keys / "writer.key", batch_size=20, receipt_timeout_s=30,
                                       unavailable_alert_after_s=3600)
        self.ledger = BlockchainLedger(self.settings)

    def worker(self, wid="besu-w") -> LedgerWorker:
        return LedgerWorker(db(), self.settings, BlockchainLedger(self.settings), worker_id=wid)

    def drain(self, w=None, cycles=30):
        w = w or self.worker()
        for _ in range(cycles):
            if not open_events():
                break
            w.run_cycle()
        w._release_lease()
        return w


def all_nodes_ready(timeout: float = 180) -> bool:
    """A restarted Besu node needs a few seconds before its RPC port answers."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if all(head(i) >= 0 for i in range(4)):
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    return False


@pytest.fixture
def besu(tmp_path, fresh_db):
    assert all_nodes_ready(), "all four validators must be running before the Besu tests"
    return BesuChain(tmp_path)


# ------------------------------------------------------------------ 1. QBFT consensus
def wait_full_mesh(timeout: float = 60.0) -> tuple[bool, float]:
    """Stage 13: a fresh network can still be dialling peers. Bounded polling until every validator sees all 3 others
    (the assertion itself is unchanged: 3 peers each)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if all(int(w3(i).net.peer_count) == 3 for i in range(4)):
            return True, time.time() - t0
        time.sleep(1.0)
    return False, time.time() - t0


def test_qbft_consensus_four_validators_produce_blocks():
    meshed, waited = wait_full_mesh()
    record("peerMesh", {"fullMeshReached": meshed, "secondsWaited": round(waited, 1), "boundS": 60})
    rows = []
    for i in range(4):
        c = w3(i)
        vals = c.provider.make_request("qbft_getValidatorsByBlockNumber", ["latest"])["result"]
        rows.append({"node": i + 1, "chainId": int(c.eth.chain_id), "validators": len(vals),
                     "peers": int(c.net.peer_count), "head": int(c.eth.block_number)})
        assert rows[-1]["chainId"] == CHAIN_ID and rows[-1]["validators"] == 4 and rows[-1]["peers"] == 3
    t0, b0 = time.time(), head()
    assert wait_blocks(5)
    period = (time.time() - t0) / max(1, head() - b0)
    latest = head()
    proposers = {w3().eth.get_block(n)["miner"] for n in range(max(1, latest - 15), latest + 1)}
    assert len(proposers) >= 3, "QBFT rotates the block proposer among the validators"
    same = {w3(i).eth.get_block(latest - 1)["hash"] for i in range(4)}
    assert len(same) == 1, "all validators agree on the same block"
    genesis = json.loads((NET / "genesis.json").read_text())
    assert genesis["config"]["qbft"]["blockperiodseconds"] == 2 and genesis["config"]["zeroBaseFee"] is True
    record("consensus", {"nodes": rows, "measuredBlockPeriodS": round(period, 2), "distinctProposersLast16": len(proposers),
                         "validators": vals})


# ------------------------------------------------------------------ 2. deploy + real application transactions
def test_deploy_and_application_transactions_with_zero_fee(besu, api):
    m = besu.manifest
    assert m["deployEffectiveGasPrice"] == 0 and m["chainId"] == CHAIN_ID
    w = besu.worker()
    w.start()
    t0 = time.monotonic()
    created = new_batch(api, "BESU-01", units=(100, 100))
    t_api = time.monotonic() - t0
    deadline = time.time() + 60
    while time.time() < deadline and any(e["status"] != "confirmed" for e in all_events()):
        time.sleep(0.25)
    latency = time.monotonic() - t0
    w.stop()
    evs = sorted(all_events(), key=lambda e: e["sequence"])
    assert [e["status"] for e in evs] == ["confirmed", "confirmed"]
    tx_hash = evs[0]["tx"]["hash"]
    receipts = [w3(i).eth.get_transaction_receipt(tx_hash) for i in range(4)]   # replicated on every validator
    assert {r["blockHash"] for r in receipts} == {receipts[0]["blockHash"]} and receipts[0]["status"] == 1
    rc = receipts[0]
    assert rc["effectiveGasPrice"] == 0 and evs[0]["tx"]["feeWei"] == 0
    assert int(w3().eth.get_balance(besu.writer.address)) == 0, "the writer owns no cryptocurrency at all"
    assert int(w3().eth.gas_price) == 0
    logs = besu.ledger.receipt(tx_hash)["logs"]
    assert {lg["eventId"] for lg in logs} == {e["id"] for e in evs}
    rep = V.Verifier(db(), besu.ledger).verify("batch", created["batch"]["id"])
    assert rep["status"] == V.OK
    record("application", {"contractAddress": m["contractAddress"], "deployTxHash": m["deployTxHash"],
                           "deployBlock": m["deployBlock"], "deployGasUsed": m["deployGasUsed"],
                           "deploySeconds": besu.deploy_seconds, "anchorTxHash": tx_hash,
                           "anchorBlock": rc["blockNumber"], "anchorGasUsed": rc["gasUsed"],
                           "eventsInTx": len(logs), "gasPerEventApprox": rc["gasUsed"] // len(logs),
                           "effectiveGasPrice": rc["effectiveGasPrice"], "feeWei": evs[0]["tx"]["feeWei"],
                           "writerBalanceWei": 0, "apiResponseS": round(t_api, 3),
                           "endToEndAnchoringLatencyS": round(latency, 2), "workerMetrics": w.metrics,
                           "verificationMs": rep["durationMs"]})


# ------------------------------------------------------------------ 3. unauthorized writers
def test_unauthorized_writers_are_refused_on_besu(besu):
    item = {"eventId": "0x" + "ab" * 32, "sequence": 1, "eventType": 1, "schemaVersion": 1, "origin": 1,
            "payloadHash": "0x" + "cd" * 32, "entityRef": "0x" + "ef" * 32, "operationTime": 1_700_000_000}
    assert not is_writer(besu.ledger, besu.auditor.address)
    assert besu.ledger.call_as(besu.auditor.address, [item]) == "NotWriter"
    c = w3()
    contract = c.eth.contract(address=besu.manifest["contractAddress"], abi=besu.ledger.abi)
    args = [(bytes.fromhex(item["eventId"][2:]), 1, 1, 1, 1, bytes.fromhex(item["payloadHash"][2:]),
             bytes.fromhex(item["entityRef"][2:]), item["operationTime"])]
    tx = contract.functions.anchorEvents(args).build_transaction(
        {"from": besu.auditor.address, "nonce": c.eth.get_transaction_count(besu.auditor.address), "gas": 400_000,
         "gasPrice": 0, "chainId": CHAIN_ID})
    signed = besu.auditor.sign_transaction(tx)
    rc = c.eth.wait_for_transaction_receipt(c.eth.send_raw_transaction(signed.raw_transaction), timeout=60)
    assert rc["status"] == 0, "mined but reverted by the contract (NotWriter)"
    assert besu.ledger.event_count() == 0
    # An account that is not on the network's account allowlist cannot even submit a transaction.
    stranger = Account.create()
    tx2 = {**tx, "from": stranger.address, "nonce": 0}
    with pytest.raises(Exception) as exc:
        c.eth.send_raw_transaction(stranger.sign_transaction(tx2).raw_transaction)
    record("unauthorized", {"auditorRevertTx": "0x" + bytes(rc["transactionHash"]).hex(), "auditorRevertStatus": 0,
                            "strangerRejectedByNode": str(exc.value)[:200]})


# ------------------------------------------------------------------ 4. one validator down
def test_one_validator_stopped_network_continues(besu, api):
    besunet("stop", "--nodes", "4")
    try:
        assert wait_blocks(3, timeout=40), "3 of 4 validators keep producing blocks"
        new_batch(api, "BESU-02")
        besu.drain()
        assert {e["status"] for e in all_events()} == {"confirmed"}
    finally:
        besunet("start", "--nodes", "4")
    t = time.time() + 120
    while time.time() < t:
        try:
            if head(3) >= head(0) - 1:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    n = head(0) - 2
    assert w3(3).eth.get_block(n)["hash"] == w3(0).eth.get_block(n)["hash"], "restarted validator re-synced"
    record("oneValidatorDown", {"blocksContinued": True, "eventsConfirmedWithThreeValidators": len(all_events()),
                                "node4ResyncedTo": n})


# ------------------------------------------------------------------ 5. quorum loss + recovery
def test_quorum_loss_then_recovery_confirms_exactly_once(besu, api):
    besunet("stop", "--nodes", "3,4")
    try:
        time.sleep(3)
        stalled_at = head()
        time.sleep(10)
        assert head() == stalled_at, "2 of 4 validators cannot reach the QBFT quorum (3) – no new blocks"
        created = new_batch(api, "BESU-03")             # business operation still succeeds
        assert created["batch"]["id"]
        w = besu.worker("quorum")
        w.settings = replace(w.settings, receipt_timeout_s=5)
        w.run_cycle()
        w._release_lease()   # "crash": the next worker takes over
        st = {e["status"] for e in all_events()}
        assert st <= {"pending", "submitted"} and "confirmed" not in st, "never marked confirmed without a block"
        submitted = {e["tx"]["hash"] for e in all_events() if e.get("tx")}
        count_before = besu.ledger.event_count()
    finally:
        restart_t0 = time.monotonic()
        besunet("start", "--nodes", "3,4")
        start_cmd_s = time.monotonic() - restart_t0
    # Stage 13: NETWORK recovery = from the restart command until the first NEW block (quorum restored),
    # measured separately from the application queue drain below. The 240 s bound is unchanged.
    resume_head = head()
    first_block_s = None
    while time.monotonic() - restart_t0 < 240:
        if head() > resume_head:
            first_block_s = time.monotonic() - restart_t0
            break
        time.sleep(0.25)
    assert first_block_s is not None, "quorum restored -> blocks resume within 240 s"
    assert wait_blocks(2, timeout=240), "quorum restored -> blocks resume"
    t0 = time.monotonic()
    besu.drain(besu.worker("after-quorum"))
    recovery = time.monotonic() - t0
    evs = all_events()
    assert {e["status"] for e in evs} == {"confirmed"}
    assert besu.ledger.event_count() == count_before + 2, "anchored exactly once"
    if submitted:
        assert {e["tx"]["hash"] for e in evs} == submitted, "the ORIGINAL transaction was confirmed"
    record("quorumLoss", {"stalledAtBlock": stalled_at, "noBlocksFor": "10 s", "submittedBeforeRecovery": list(submitted),
                          "recoverySeconds": round(recovery, 2),   # application queue drain only (kept for history)
                          "queueDrainSeconds": round(recovery, 2),
                          "restartCommandSeconds": round(start_cmd_s, 1),
                          "networkRecoverySeconds": round(first_block_s, 1),   # restart -> first new block
                          "confirmedTx": sorted({e["tx"]["hash"] for e in evs})})


# ------------------------------------------------------------------ 6. full restart persistence
def test_full_network_restart_preserves_contract_and_history(besu, api):
    new_batch(api, "BESU-04")
    besu.drain()
    evs = all_events()
    before = {e["id"]: (e["tx"]["hash"], e["tx"]["blockHash"]) for e in evs}
    code_hash = besu.manifest["runtimeCodeHash"]
    count = besu.ledger.event_count()
    out = besunet("stop")
    sup = [json.loads((NET / f"node{i}" / "supervisor.json").read_text()) for i in range(1, 5)]
    assert all(s["status"] == "stopped" and s.get("graceful") for s in sup), out.stdout
    besunet("start")
    assert besunet("wait-ready", "--min-nodes", "4", "--timeout", "180").returncode == 0
    led = BlockchainLedger(besu.settings)
    assert led.check_identity(force=True)["codeHash"] == code_hash
    assert led.event_count() == count
    for eid, (h, bh) in before.items():
        rc = w3().eth.get_transaction_receipt(h)
        assert "0x" + bytes(rc["blockHash"]).hex() == bh and rc["status"] == 1
        assert led.get_event(eid)["payloadHash"] == next(e for e in evs if e["id"] == eid)["payloadHash"]
    record("restart", {"gracefulStops": [s["status"] for s in sup], "eventsStillRetrievable": len(before),
                       "eventCount": count})


# ------------------------------------------------------------------ 7. backup failure + restore
def test_backup_failure_keeps_previous_copy_and_restore_works(besu):
    besunet("stop")
    try:
        assert besunet("backup").returncode == 0
        latest = REPO / "blockchain" / "test-backups" / "latest" / "checksums.json"
        good = latest.read_text()
        r = besunet("backup", "--fail-verify", check=False)
        assert r.returncode == 1 and "FAILED" in r.stdout
        assert latest.read_text() == good, "the previous verified copy is untouched"
        assert besunet("restore").returncode == 0
    finally:
        besunet("start")
    assert besunet("wait-ready", "--min-nodes", "4", "--timeout", "180").returncode == 0
    assert BlockchainLedger(besu.settings).check_identity(force=True)["ok"]
    record("backupRestore", {"failedVerificationKeptPrevious": True, "restoreVerified": True})


# ------------------------------------------------------------------ 8. resources
def test_measure_four_validator_resources():
    assert all_nodes_ready()
    r = besunet("measure")
    data = json.loads(r.stdout[r.stdout.index("{"):])
    assert len(data["nodes"]) == 4
    record("resources", data)
