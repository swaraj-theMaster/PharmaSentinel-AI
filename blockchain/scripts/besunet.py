"""PharmaSentinel AI – local Hyperledger Besu QBFT network manager (Stage 8).

Run with the backend's Python (the PowerShell scripts do this for you):

    python blockchain/scripts/besunet.py setup            # once: keys, genesis, node configs
    python blockchain/scripts/besunet.py start [--nodes 1,2,3,4]
    python blockchain/scripts/besunet.py status [--json]
    python blockchain/scripts/besunet.py wait-ready
    python blockchain/scripts/besunet.py deploy           # once: contract + manifest
    python blockchain/scripts/besunet.py stop [--nodes ...]   # graceful (CTRL+C to each JVM)
    python blockchain/scripts/besunet.py backup           # nodes must be stopped; verified copy
    python blockchain/scripts/besunet.py restore          # nodes must be stopped
    python blockchain/scripts/besunet.py measure          # CPU / memory / disk of the nodes

Safety: every port binds to 127.0.0.1 only; RPC exposes only ETH, NET, WEB3, QBFT, TXPOOL;
node permissioning (allowlist of the four enodes) and account permissioning (only the
admin, writer and a test auditor account may send transactions); zero gas price.
Private keys stay in blockchain/network-data/ (excluded from publication) and are never printed.
Nothing here deletes chain data. ``setup`` refuses to run when a network already exists.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BC = ROOT / "blockchain"
CONFIG = BC / "config"
TOOLS = ROOT / "tools"
BESU_VERSION = "26.11.3"
BESU_HOME = TOOLS / "besu" / f"besu-{BESU_VERSION}"
NODES = [1, 2, 3, 4]
RPC_APIS = ["ETH", "NET", "WEB3", "QBFT", "TXPOOL"]
HEAP = os.environ.get("PHARMA_BESU_HEAP", "384m")  # per node; measured in STAGE_8_HANDOFF.md
# Two profiles: "dev" = the application's network; "test" = a disposable, ISOLATED network for the
# fault-tolerance tests (own chain ID, ports, keys, data and manifest – never mixed with "dev").
PROFILE = os.environ.get("PHARMA_BESU_PROFILE", "dev")
if PROFILE == "test":
    NET = BC / "test-network-data"
    BACKUPS = BC / "test-backups"
    CHAIN_ID, NETWORK_NAME = 2026119, "besu-test"
    RPC_BASE, P2P_BASE = 18545, 31303
    MANIFEST = NET / "besu-test.json"
    RECON_MANIFEST = NET / "besu-test-reconciliation.json"
elif PROFILE == "dev":
    NET = BC / "network-data"
    BACKUPS = BC / "backups"
    CHAIN_ID, NETWORK_NAME = 2026118, "besu-local"
    RPC_BASE, P2P_BASE = 8545, 30303
    MANIFEST = BC / "deployment" / "besu-local.json"
    # Stage 11: companion PharmaSentinelReconciliation contract on the SAME chain (own manifest)
    RECON_MANIFEST = BC / "deployment" / "besu-local-reconciliation.json"
else:
    raise SystemExit(f"Unknown PHARMA_BESU_PROFILE {PROFILE!r} (dev | test)")
KEYS = NET / "keys"

sys.path.insert(0, str(ROOT / "backend"))


def say(msg: str) -> None:
    print(msg, flush=True)


def node_dir(n: int) -> Path:
    return NET / f"node{n}"


def rpc_url(n: int) -> str:
    return f"http://127.0.0.1:{RPC_BASE + n - 1}"


def rpc(n: int, method: str, params=None, timeout=3.0):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(rpc_url(n), body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    if "error" in out:
        raise RuntimeError(out["error"])
    return out["result"]


# ----------------------------------------------------------------------------- java / besu
def java_major(java: str) -> int:
    out = subprocess.run([java, "-version"], capture_output=True, text=True).stderr
    m = re.search(r'version "(\d+)', out)
    return int(m.group(1)) if m else 0


_JAVA: str | None = None


def find_java() -> str:
    """Besu 26.11 needs Java 25. Preferred: the portable Eclipse Temurin 25 runtime in tools/jre
    (unpacked by blockchain-setup). The Firebase emulators keep their own Java 21. Nothing is
    installed system-wide."""
    global _JAVA
    if _JAVA:
        return _JAVA
    cands = []
    if os.environ.get("PHARMA_BESU_JAVA"):
        cands.append(Path(os.environ["PHARMA_BESU_JAVA"]))
    cands += sorted((TOOLS / "jre").glob("*/bin/java.exe"), reverse=True)
    if os.environ.get("JAVA_HOME"):
        cands.append(Path(os.environ["JAVA_HOME"]) / "bin" / "java.exe")
    j = shutil.which("java")
    if j:
        cands.append(Path(j))
    for c in cands:
        if c.exists() and java_major(str(c)) >= 25:
            _JAVA = str(c)
            return _JAVA
    raise SystemExit(r"Java 25 not found (Besu 26.11 needs it). Run scripts\blockchain-setup.ps1 - it unpacks the "
                     r"free Eclipse Temurin 25 runtime into tools\jre.")


def jvm_opts() -> list[str]:
    """DEFAULT_JVM_OPTS from the official besu.bat (keeps the distribution's own settings)."""
    bat = (BESU_HOME / "bin" / "besu.bat").read_text(encoding="utf-8", errors="replace")
    m = re.search(r'set DEFAULT_JVM_OPTS=(.*)', bat)
    opts = re.findall(r'"([^"]*)"', m.group(1)) if m else []
    return [o.replace("%APP_HOME%", str(BESU_HOME)).replace("%~dp0..", str(BESU_HOME)) for o in opts]


def besu_cmd(args: list[str]) -> list[str]:
    return [find_java(), *jvm_opts(), "-cp", str(BESU_HOME / "lib" / "*"), "org.hyperledger.besu.Besu", *args]


def write_argfile(path: Path, args: list[str]) -> None:
    def q(a: str) -> str:
        a = a.replace("\\", "\\\\")
        return f'"{a}"'
    path.write_text("\n".join(q(a) for a in args) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- setup
def setup(force_check: bool = False) -> None:
    if (NET / "genesis.json").exists():
        raise SystemExit("A Besu network already exists in blockchain/network-data – setup never overwrites it.")
    if not BESU_HOME.exists():
        raise SystemExit(f"Besu {BESU_VERSION} not found at {BESU_HOME}. Run scripts\\blockchain-setup.ps1.")
    from eth_account import Account

    NET.mkdir(parents=True, exist_ok=True)
    KEYS.mkdir(parents=True, exist_ok=True)
    tmp = NET / "_generated"
    if tmp.exists():
        shutil.rmtree(tmp)
    say("Generating 4 QBFT validator keys and the genesis file with Besu's own generator …")
    cfg = json.loads((CONFIG / "qbft-config.json").read_text(encoding="utf-8"))
    cfg["genesis"]["config"]["chainId"] = CHAIN_ID
    cfg_file = NET / "qbft-config.json"
    cfg_file.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    subprocess.run(besu_cmd(["operator", "generate-blockchain-config", f"--config-file={cfg_file}",
                             f"--to={tmp}", "--private-key-file-name=key"]), check=True, cwd=str(NET),
                   stdout=subprocess.DEVNULL)
    genesis = json.loads((tmp / "genesis.json").read_text(encoding="utf-8"))
    validators = sorted(p for p in (tmp / "keys").iterdir() if p.is_dir())
    if len(validators) != 4:
        raise SystemExit("Expected 4 generated validator keys.")
    # Application accounts: admin (deploys / manages writers), writer (backend), auditor (test: allowed on the
    # network but NOT a contract writer – proves the contract refuses unauthorized writers).
    accounts = {}
    for name in ("admin", "writer", "auditor"):
        acct = Account.create()
        (KEYS / f"{name}.key").write_text(acct.key.hex() if acct.key.hex().startswith("0x") else "0x" + acct.key.hex(),
                                          encoding="utf-8")
        (KEYS / f"{name}.address").write_text(acct.address, encoding="utf-8")
        accounts[name] = acct.address
    enodes, info = [], {"chainId": CHAIN_ID, "validators": [], "accounts": accounts}
    for i, vdir in enumerate(validators, 1):
        d = node_dir(i)
        (d / "data").mkdir(parents=True, exist_ok=True)
        shutil.copy2(vdir / "key", d / "key")
        pub = (vdir / "key.pub").read_text(encoding="utf-8").strip().removeprefix("0x")
        enodes.append(f"enode://{pub}@127.0.0.1:{P2P_BASE + i - 1}")
        info["validators"].append({"node": f"node{i}", "address": "0x" + vdir.name.removeprefix("0x"),
                                   "rpc": rpc_url(i), "p2pPort": P2P_BASE + i - 1})
    (NET / "genesis.json").write_text(json.dumps(genesis, indent=2), encoding="utf-8")
    perm = ("nodes-allowlist=[" + ",".join(f'"{e}"' for e in enodes) + "]\n" +
            "accounts-allowlist=[" + ",".join(f'"{a.lower()}"' for a in accounts.values()) + "]\n")
    for i in NODES:
        d = node_dir(i)
        (d / "permissions_config.toml").write_text(perm, encoding="utf-8")
        (d / "static-nodes.json").write_text(json.dumps([e for j, e in enumerate(enodes, 1) if j != i], indent=1),
                                             encoding="utf-8")
        write_node_config(i)
    (NET / "network.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    shutil.rmtree(tmp)
    say(f"Network created: chain ID {CHAIN_ID}, 4 validators, accounts admin/writer/auditor (keys in "
        "blockchain\\network-data\\keys – never share them).")


def write_node_config(i: int) -> None:
    d = node_dir(i)
    toml = f"""# Besu node{i} – generated by besunet.py (Stage 8). Local only.
data-path="{(d / 'data').as_posix()}"
genesis-file="{(NET / 'genesis.json').as_posix()}"
node-private-key-file="{(d / 'key').as_posix()}"
static-nodes-file="{(d / 'static-nodes.json').as_posix()}"
p2p-host="127.0.0.1"
p2p-interface="127.0.0.1"
p2p-port={P2P_BASE + i - 1}
discovery-enabled=false
nat-method="NONE"
max-peers=8
rpc-http-enabled=true
rpc-http-host="127.0.0.1"
rpc-http-port={RPC_BASE + i - 1}
rpc-http-api={json.dumps(RPC_APIS)}
# CORS stays OFF (Besu default: no browser origin may call the RPC).
host-allowlist=["localhost","127.0.0.1"]
rpc-ws-enabled=false
graphql-http-enabled=false
metrics-enabled=false
engine-rpc-enabled=false
min-gas-price=0
tx-pool-min-gas-price=0
revert-reason-enabled=true
sync-mode="FULL"
permissions-nodes-config-file-enabled=true
permissions-nodes-config-file="{(d / 'permissions_config.toml').as_posix()}"
permissions-accounts-config-file-enabled=true
permissions-accounts-config-file="{(d / 'permissions_config.toml').as_posix()}"
logging="INFO"
"""
    (d / "config.toml").write_text(toml, encoding="utf-8")


# ----------------------------------------------------------------------------- start / stop
def port_open(port: int) -> bool:
    import socket

    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def state(n: int) -> dict:
    f = node_dir(n) / "supervisor.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    import ctypes

    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def running(n: int) -> bool:
    st = state(n)
    return st.get("status") in ("running", "stopping") and pid_alive(st.get("javaPid"))


CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def start(nodes: list[int]) -> bool:
    if not (NET / "genesis.json").exists():
        raise SystemExit("No network yet – run setup first (scripts\\blockchain-setup.ps1).")
    launched: dict[int, float] = {}
    for n in nodes:
        if running(n):
            say(f"node{n}: already running")
            continue
        for port in (RPC_BASE + n - 1, P2P_BASE + n - 1):
            if port_open(port):
                raise SystemExit(f"Port {port} is already used by another program – node{n} not started.")
        d = node_dir(n)
        write_node_config(n)
        argfile = d / "java.args"
        write_argfile(argfile, [f"-Xmx{HEAP}", "-Xms128m", "-XX:+UseG1GC", *jvm_opts(), "-cp",
                                str(BESU_HOME / "lib" / "*"), "org.hyperledger.besu.Besu",
                                f"--config-file={d / 'config.toml'}"])
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # hidden console window
        cmd = [sys.executable, str(BC / "scripts" / "node_supervisor.py"), str(d), find_java(), str(argfile)]
        kw = dict(startupinfo=si, cwd=str(d), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL)
        (d / "supervisor.json").unlink(missing_ok=True)
        launched[n] = time.time()
        try:
            # Break away from the caller's job object (e.g. a test runner's), so the node is not tied to it.
            subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE | CREATE_BREAKAWAY_FROM_JOB, **kw)
        except OSError:
            subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE, **kw)
        say(f"node{n}: starting (RPC {rpc_url(n)}, P2P 127.0.0.1:{P2P_BASE + n - 1})")
    ok = True
    for n in launched:   # every supervisor must report its running JVM – never assume
        deadline = time.time() + 30
        while time.time() < deadline and not running(n):
            time.sleep(0.3)
        if not running(n):
            say(f"node{n}: did NOT start (see {node_dir(n) / 'besu.log'})")
            ok = False
    return ok


def stop(nodes: list[int], timeout: float = 100) -> bool:
    ok = True
    for n in nodes:
        if running(n):
            (node_dir(n) / "stop.request").write_text("stop", encoding="utf-8")
    deadline = time.time() + timeout
    for n in nodes:
        while running(n) and time.time() < deadline:
            time.sleep(0.5)
        # The JVM has exited; give its supervisor a moment to write the final record (no race).
        settle = time.time() + 10
        while state(n).get("status") == "stopping" and pid_alive(state(n).get("supervisorPid")) \
                and time.time() < settle:
            time.sleep(0.2)
        st = state(n)
        if running(n):
            say(f"node{n}: did NOT stop in time")
            ok = False
        elif st:
            say(f"node{n}: {st.get('status')} (graceful={st.get('graceful', 'n/a')}, exit {st.get('exitCode')})")
            ok = ok and st.get("status") in ("stopped", "exited") and st.get("graceful", True)
    return ok


def status(as_json: bool = False) -> dict:
    out = {"chainId": CHAIN_ID, "nodes": []}
    for n in NODES:
        row = {"node": f"node{n}", "rpc": rpc_url(n), "running": running(n), "block": None, "peers": None,
               "validators": None}
        if row["running"] or port_open(RPC_BASE + n - 1):
            try:
                row["block"] = int(rpc(n, "eth_blockNumber"), 16)
                row["peers"] = int(rpc(n, "net_peerCount"), 16)
                row["validators"] = len(rpc(n, "qbft_getValidatorsByBlockNumber", ["latest"]))
                row["chainId"] = int(rpc(n, "eth_chainId"), 16)
            except Exception as exc:  # noqa: BLE001
                row["error"] = type(exc).__name__
        out["nodes"].append(row)
    if as_json:
        print(json.dumps(out, indent=2))
    else:
        for r in out["nodes"]:
            say(f"{r['node']}: running={r['running']} block={r['block']} peers={r['peers']} "
                f"validators={r['validators']} {r.get('error', '')}")
    return out


def wait_ready(timeout: float = 150, min_nodes: int = 1) -> bool:
    deadline = time.time() + timeout
    first = None
    while time.time() < deadline:
        ready = []
        for n in NODES:
            try:
                ready.append((n, int(rpc(n, "eth_blockNumber", timeout=1.5), 16)))
            except Exception:  # noqa: BLE001
                pass
        if len(ready) >= min_nodes:
            blocks = max(b for _, b in ready)
            if first is None:
                first = blocks
            elif blocks > first:
                say(f"Besu ready: {len(ready)} node(s) answering, blocks are being produced (block {blocks}).")
                return True
        time.sleep(1.0)
    say("Besu did not become ready in time (or no new blocks: is the validator quorum running?).")
    return False


# ----------------------------------------------------------------------------- deploy
def deploy() -> None:
    from app.chain.deploy import deploy as do_deploy

    admin_key = (KEYS / "admin.key").read_text(encoding="utf-8").strip()
    writer = (KEYS / "writer.address").read_text(encoding="utf-8").strip()
    m = do_deploy(rpc_url(1), admin_key, writer, network=NETWORK_NAME, expected_chain_id=CHAIN_ID,
                  manifest_path=MANIFEST, extra={"consensus": "QBFT", "validators": 4, "besuVersion": BESU_VERSION})
    say(f"Deployed PharmaSentinelLedger at {m['contractAddress']} (tx {m['deployTxHash']}, block {m['deployBlock']}, "
        f"gas used {m['deployGasUsed']}, gas price {m['deployEffectiveGasPrice']} wei).")


def deploy_reconciliation() -> None:
    """Stage 11: deploys the companion PharmaSentinelReconciliation contract ONCE on the existing chain. The original
    PharmaSentinelLedger, its manifest and every historical transaction stay untouched."""
    from app.chain.deploy import deploy as do_deploy

    admin_key = (KEYS / "admin.key").read_text(encoding="utf-8").strip()
    writer = (KEYS / "writer.address").read_text(encoding="utf-8").strip()
    m = do_deploy(rpc_url(1), admin_key, writer, network=NETWORK_NAME, expected_chain_id=CHAIN_ID,
                  manifest_path=RECON_MANIFEST, contract_name="PharmaSentinelReconciliation",
                  extra={"consensus": "QBFT", "validators": 4, "besuVersion": BESU_VERSION,
                         "companionOf": "PharmaSentinelLedger", "purpose": "inventory reconciliation dispositions"})
    say(f"Deployed PharmaSentinelReconciliation at {m['contractAddress']} (tx {m['deployTxHash']}, block "
        f"{m['deployBlock']}, gas used {m['deployGasUsed']}, gas price {m['deployEffectiveGasPrice']} wei).")


# ----------------------------------------------------------------------------- backup / restore
def _tree_hashes(base: Path) -> dict[str, str]:
    out = {}
    for p in sorted(base.rglob("*")):
        if p.is_file() and p.name not in ("supervisor.json", "stop.request", "besu.log") and "_generated" not in p.parts:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            out[p.relative_to(base).as_posix()] = h.hexdigest()
    return out


def backup(dest_root: Path = BACKUPS, fail_verify: bool = False) -> bool:
    """Verified copy of the STOPPED network + manifest. The previous good backup is kept until the new
    one verifies; a failed verification leaves the previous backup untouched."""
    if any(running(n) for n in NODES):
        say("Refusing to back up while nodes run (no live copy of active database files). Stop them first.")
        return False
    if not NET.exists():
        say("No blockchain data to back up.")
        return True
    saving, latest, previous = dest_root / ".saving", dest_root / "latest", dest_root / "previous"
    if saving.exists():
        shutil.rmtree(saving)
    (saving / "network-data").mkdir(parents=True)
    for item in NET.iterdir():
        if item.name in ("_generated",):
            continue
        if item.is_dir():
            shutil.copytree(item, saving / "network-data" / item.name,
                            ignore=shutil.ignore_patterns("besu.log", "stop.request"))
        else:
            shutil.copy2(item, saving / "network-data" / item.name)
    if MANIFEST.exists() and MANIFEST.parent != NET:
        shutil.copy2(MANIFEST, saving / "besu-local.json")
    if RECON_MANIFEST.exists() and RECON_MANIFEST.parent != NET:
        shutil.copy2(RECON_MANIFEST, saving / RECON_MANIFEST.name)
    src = _tree_hashes(NET)
    dst = _tree_hashes(saving / "network-data")
    if fail_verify:
        dst = {**dst, "__forced_failure__": "x"}
    ok = src == dst and (not MANIFEST.exists() or MANIFEST.parent == NET
                         or (saving / "besu-local.json").read_bytes() == MANIFEST.read_bytes())
    ok = ok and (not RECON_MANIFEST.exists() or RECON_MANIFEST.parent == NET
                 or (saving / RECON_MANIFEST.name).read_bytes() == RECON_MANIFEST.read_bytes())
    if not ok:
        shutil.rmtree(saving)
        say("Blockchain backup verification FAILED – the previous backup was kept unchanged.")
        return False
    (saving / "checksums.json").write_text(json.dumps({"createdAt": datetime.now(timezone.utc).isoformat(),
                                                       "files": dst}, indent=1), encoding="utf-8")
    if previous.exists():
        shutil.rmtree(previous)
    if latest.exists():
        latest.rename(previous)
    saving.rename(latest)
    say(f"Blockchain data saved and verified ({len(dst)} files, SHA-256) -> blockchain\\backups\\latest")
    return True


def restore(src_root: Path = BACKUPS) -> bool:
    if any(running(n) for n in NODES):
        say("Stop the nodes before restoring.")
        return False
    latest = src_root / "latest"
    sums = json.loads((latest / "checksums.json").read_text(encoding="utf-8"))["files"]
    if _tree_hashes(latest / "network-data") != sums:
        say("The backup does not match its checksums – not restored.")
        return False
    if NET.exists():
        aside = BC / f"{NET.name}.before-restore-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        NET.rename(aside)
        say(f"Current data kept aside in {aside.name} (nothing deleted).")
    shutil.copytree(latest / "network-data", NET)
    if (latest / "besu-local.json").exists() and MANIFEST.parent != NET:
        shutil.copy2(latest / "besu-local.json", MANIFEST)
    if (latest / RECON_MANIFEST.name).exists() and RECON_MANIFEST.parent != NET:
        shutil.copy2(latest / RECON_MANIFEST.name, RECON_MANIFEST)
    ok = _tree_hashes(NET) == sums
    say("Restored and verified." if ok else "Restore copy differs from the backup!")
    return ok


# ----------------------------------------------------------------------------- measurements
def measure() -> dict:
    import ctypes
    import ctypes.wintypes as wt

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t), ("PrivateUsage", ctypes.c_size_t)]

    def times(pid):
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        c, e, k, u = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        ctypes.windll.kernel32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
        ctypes.windll.kernel32.CloseHandle(h)
        cpu = ((k.dwHighDateTime << 32 | k.dwLowDateTime) + (u.dwHighDateTime << 32 | u.dwLowDateTime)) / 1e7
        return cpu, pmc.WorkingSetSize, pmc.PrivateUsage

    pids = {n: state(n).get("javaPid") for n in NODES if running(n)}
    a = {n: times(p) for n, p in pids.items()}
    t0 = time.time()
    time.sleep(10)
    b = {n: times(p) for n, p in pids.items()}
    dt = time.time() - t0
    rows = []
    for n in pids:
        rows.append({"node": f"node{n}", "cpuPercentOfOneCore": round(100 * (b[n][0] - a[n][0]) / dt, 1),
                     "workingSetMB": round(b[n][1] / 2**20, 1), "privateMB": round(b[n][2] / 2**20, 1),
                     "diskMB": round(sum(p.stat().st_size for p in (node_dir(n) / "data").rglob("*") if p.is_file())
                                     / 2**20, 2)})
    out = {"sampleSeconds": round(dt, 1), "logicalCpus": os.cpu_count(), "nodes": rows,
           "totalWorkingSetMB": round(sum(r["workingSetMB"] for r in rows), 1),
           "totalCpuPercentOfOneCore": round(sum(r["cpuPercentOfOneCore"] for r in rows), 1),
           "totalDiskMB": round(sum(r["diskMB"] for r in rows), 2)}
    print(json.dumps(out, indent=2))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["setup", "start", "stop", "status", "wait-ready", "deploy", "deploy-reconciliation", "backup", "restore",
                                    "measure"])
    ap.add_argument("--nodes", default="1,2,3,4")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=float, default=150)
    ap.add_argument("--min-nodes", type=int, default=1)
    ap.add_argument("--fail-verify", action="store_true", help="test only: simulate a failed backup verification")
    a = ap.parse_args()
    nodes = [int(x) for x in a.nodes.split(",") if x.strip()]
    if a.cmd == "setup":
        setup()
    elif a.cmd == "start":
        return 0 if start(nodes) else 1
    elif a.cmd == "stop":
        return 0 if stop(nodes) else 1
    elif a.cmd == "status":
        status(a.json)
    elif a.cmd == "wait-ready":
        return 0 if wait_ready(a.timeout, a.min_nodes) else 1
    elif a.cmd == "deploy":
        deploy()
    elif a.cmd == "deploy-reconciliation":
        deploy_reconciliation()
    elif a.cmd == "backup":
        return 0 if backup(fail_verify=a.fail_verify) else 1
    elif a.cmd == "restore":
        return 0 if restore() else 1
    elif a.cmd == "measure":
        measure()
    return 0


if __name__ == "__main__":
    sys.exit(main())
