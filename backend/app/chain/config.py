"""Blockchain ledger settings (Stage 8) – local-only, environment specific.

Environment variables (all optional; scripts\\start-all.ps1 sets them):

* ``PHARMA_LEDGER_MODE``      ``besu`` (application) | ``anvil`` (isolated tests) | ``disabled``
* ``PHARMA_LEDGER_NETWORK``   network name; selects ``blockchain/deployment/<network>.json``
* ``PHARMA_LEDGER_RPC_URLS``  comma-separated JSON-RPC URLs (failover order)
* ``PHARMA_LEDGER_MANIFEST``  explicit deployment-manifest path (overrides the network default)
* ``PHARMA_LEDGER_KEY_FILE``  file holding the backend writer key (never logged / returned)

Stage 8 safety rules (enforced here, tested):

* every RPC URL must be ``http://`` on a loopback host – no public RPC providers;
* the manifest's chain ID must match the configured network's expected chain ID and the
  node's reported chain ID (checked at runtime by the adapter);
* production / public networks are not configurable yet.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from ..config import LOOPBACK_HOSTS, REPO_ROOT

BLOCKCHAIN_DIR = REPO_ROOT / "blockchain"
DEPLOYMENT_DIR = BLOCKCHAIN_DIR / "deployment"
ABI_FILE = BLOCKCHAIN_DIR / "artifacts" / "PharmaSentinelLedger.json"

# Known local networks. Each has its OWN chain ID, keys, deployment and manifest.
NETWORKS = {
    "besu-local": {"chainId": 2026118, "consensus": "QBFT", "default_rpc": "http://127.0.0.1:8545",
                   "key_file": BLOCKCHAIN_DIR / "network-data" / "keys" / "writer.key"},
    # Disposable, isolated 4-validator network used only by the Besu fault-tolerance tests.
    "besu-test": {"chainId": 2026119, "consensus": "QBFT", "default_rpc": "http://127.0.0.1:18545",
                  "key_file": BLOCKCHAIN_DIR / "test-network-data" / "keys" / "writer.key"},
    "anvil-test": {"chainId": 31337, "consensus": "Anvil (single local dev node, instant mining)",
                   "default_rpc": "http://127.0.0.1:18545", "key_file": None},
}


class LedgerConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class LedgerSettings:
    mode: str
    network: str
    chain_id: int
    consensus: str
    rpc_urls: tuple[str, ...]
    manifest_path: Path
    key_file: Path | None
    batch_size: int = 20
    receipt_timeout_s: float = 30.0
    unavailable_alert_after_s: float = 600.0
    # Stage 11: manifest of the companion PharmaSentinelReconciliation contract (same chain). Default:
    # <manifest stem>-reconciliation.json next to the main manifest. Missing = reconciliation events stay pending.
    recon_manifest_path: Path | None = None

    @property
    def enabled(self) -> bool:
        return self.mode != "disabled"

    @property
    def recon_path(self) -> Path:
        return self.recon_manifest_path or self.manifest_path.with_name(
            f"{self.manifest_path.stem}-reconciliation.json")

    def recon_manifest(self) -> dict | None:
        """The companion contract's manifest (validated like the main one), or None if not deployed yet."""
        p = self.recon_path
        if not p.exists():
            return None
        m = json.loads(p.read_text(encoding="utf-8"))
        if int(m.get("chainId", -1)) != self.chain_id or m.get("network") != self.network:
            raise LedgerConfigError(f"Reconciliation manifest {p.name} is for chain {m.get('chainId')} / network "
                                    f"{m.get('network')!r}, not {self.chain_id} / {self.network!r}.")
        if m.get("contract") != "PharmaSentinelReconciliation":
            raise LedgerConfigError(f"{p.name} is not a PharmaSentinelReconciliation manifest.")
        return m

    def manifest(self) -> dict | None:
        if not self.manifest_path.exists():
            return None
        m = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        if int(m.get("chainId", -1)) != self.chain_id:
            raise LedgerConfigError(f"Deployment manifest {self.manifest_path.name} is for chain {m.get('chainId')}, "
                                    f"but network {self.network} uses chain {self.chain_id}.")
        if m.get("network") != self.network:
            raise LedgerConfigError(f"Deployment manifest {self.manifest_path.name} belongs to network "
                                    f"{m.get('network')!r}, not {self.network!r}.")
        return m


def check_local_url(url: str) -> str:
    u = urlparse(url.strip())
    if u.scheme != "http" or (u.hostname or "") not in LOOPBACK_HOSTS:
        raise LedgerConfigError(f"Blockchain RPC URL {url!r} is not a local http://127.0.0.1 address. Stage 8 only "
                                "talks to local nodes – no public networks or external RPC providers.")
    return url.strip()


def load_ledger_settings() -> LedgerSettings:
    mode = os.environ.get("PHARMA_LEDGER_MODE", "besu").strip().lower()
    if mode not in ("besu", "anvil", "disabled"):
        raise LedgerConfigError(f"PHARMA_LEDGER_MODE={mode!r} is not supported (besu | anvil | disabled).")
    network = os.environ.get("PHARMA_LEDGER_NETWORK", "anvil-test" if mode == "anvil" else "besu-local").strip()
    if network not in NETWORKS:
        raise LedgerConfigError(f"PHARMA_LEDGER_NETWORK={network!r} is unknown. Stage 8 supports only the local "
                                f"networks {sorted(NETWORKS)}; production networks are disabled until deployment.")
    if (mode == "anvil") != (network == "anvil-test") and mode != "disabled":
        raise LedgerConfigError(f"Mode {mode!r} cannot use network {network!r}.")
    net = NETWORKS[network]
    raw_urls = os.environ.get("PHARMA_LEDGER_RPC_URLS", net["default_rpc"])
    urls = tuple(check_local_url(u) for u in raw_urls.split(",") if u.strip())
    if not urls:
        raise LedgerConfigError("PHARMA_LEDGER_RPC_URLS is empty.")
    manifest = Path(os.environ.get("PHARMA_LEDGER_MANIFEST") or DEPLOYMENT_DIR / f"{network}.json")
    recon_env = os.environ.get("PHARMA_LEDGER_RECON_MANIFEST")
    key_env = os.environ.get("PHARMA_LEDGER_KEY_FILE")
    key_file = Path(key_env) if key_env else net["key_file"]
    return LedgerSettings(mode=mode, network=network, chain_id=int(net["chainId"]), consensus=net["consensus"],
                          rpc_urls=urls, manifest_path=manifest, key_file=key_file,
                          batch_size=int(os.environ.get("PHARMA_LEDGER_BATCH", "20")),
                          receipt_timeout_s=float(os.environ.get("PHARMA_LEDGER_RECEIPT_TIMEOUT", "30")),
                          unavailable_alert_after_s=float(os.environ.get("PHARMA_LEDGER_OUTAGE_ALERT_S", "600")),
                          recon_manifest_path=Path(recon_env) if recon_env else None)


def read_private_key(path: Path | None) -> str:
    """Reads a 0x-hex private key from a local file. The key is never logged or returned by the API."""
    if path is None or not Path(path).exists():
        raise LedgerConfigError("The blockchain writer key file is missing. Run scripts\\blockchain-setup.ps1 "
                                "once (it creates local development keys under blockchain\\network-data\\keys).")
    key = Path(path).read_text(encoding="utf-8").strip()
    if not key.startswith("0x"):
        key = "0x" + key
    if len(key) != 66:
        raise LedgerConfigError("The blockchain writer key file does not contain a 32-byte hex key.")
    return key
