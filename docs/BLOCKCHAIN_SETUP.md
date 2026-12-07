# Blockchain setup (Stage 8) – step by step

Everything is free and local. Nothing is installed system-wide; no account, wallet,
cryptocurrency or cloud service is needed.

## 1. What you need

| Item | Version used | Where it comes from |
|---|---|---|
| Java for the Firebase emulators | 21 (unchanged; the Android Studio JDK) | existing |
| Java for Besu | **25** – Besu 26.11.3 refuses Java 21 ("Java version must be at least 25", checked on this laptop). Portable Eclipse Temurin **25.0.5.1+2 JRE** (free, GPLv2 + Classpath Exception) in `tools\jre`, used only by Besu | official Adoptium release asset `OpenJDK25U-jre_x64_windows_hotspot_25.0.5.1_2.zip`, SHA-256 `3260a1b9899f30ac80d737daafc053042c525249f52d066101fbf81d78d73f25` |
| Hyperledger Besu | **26.11.3** (published 27 Nov 2026) | official GitHub release asset `besu-26.11.3.zip`, SHA-256 `54edb2bb3bd99bab12e25bf2233b4769d3062c3c04e4d4b7c6670d90a7de09f3` |
| Foundry (forge, anvil, cast) | **v1.10.1** (published 26 Nov 2026) | official GitHub release asset `foundry_v1.10.1_win32_amd64.zip`, SHA-256 `997c006ff3ba51f685886c1cb4d4a81eae3643b531ede0a1b84b312507f46d8e` |
| Solidity compiler | 0.8.30 | downloaded once by forge |
| Web3.py | 7.16.0 (+ eth-account 0.14, eth-hash 0.8) | `pip` into `backend\.venv` (`backend/requirements.txt`) |

Downloads use HTTPS release assets only – no `git clone`, no `foundryup`, no `forge install`.
Docker is **not** used (it was not running on this laptop, and running Besu directly on Java
uses less memory). Besu runs on the portable Java 25 runtime; the emulators keep Java 21.

## 2. One-time setup

```powershell
scripts\setup.ps1              # if not done before (Python packages incl. web3)
scripts\blockchain-setup.ps1   # downloads + checks + unpacks Besu and Foundry, compiles and
                               # tests the contract, creates the 4-validator network,
                               # deploys the contract ONCE, stops gracefully, saves a copy
```

The setup refuses to overwrite an existing network and never deploys twice.

## 3. Daily use

```powershell
scripts\start-all.ps1     # emulators → demo data → Besu (4 validators) → migration check → backend → app
scripts\stop-all.ps1      # quiesce backend → save Firebase (verified) → stop Besu gracefully → save chain (verified)
scripts\run-tests.ps1     # contract tests + backend tests (incl. Anvil ledger tests) + Flutter checks
scripts\blockchain-test-besu.ps1   # the mandatory tests on an ISOLATED 4-validator Besu test network
```

Helpers: `blockchain-status.ps1`, `blockchain-start.ps1`, `blockchain-stop.ps1`,
`blockchain-backup.ps1`, `blockchain-restore.ps1`, `blockchain-deploy.ps1`.

## 4. Files

| Path | Content | Published later? |
|---|---|---|
| `blockchain/contracts/`, `test/`, `foundry.toml`, `config/qbft-config.json`, `scripts/` | source | yes |
| `blockchain/artifacts/PharmaSentinelLedger.json` | ABI + bytecode used by the backend | yes |
| `blockchain/network-data/` | genesis, node databases, **private keys** | **never** |
| `blockchain/deployment/besu-local.json` | contract address, deploy tx, code hash | no (machine specific) |
| `blockchain/backups/` | verified copies of stopped chain data | never |
| `tools/besu/`, `tools/foundry/`, `tools/downloads/` | unpacked tools | no (re-downloaded by setup) |

## 5. Ports (all 127.0.0.1 only)

| Port | Use |
|---|---|
| 8545–8548 | JSON-RPC of node1–node4 (backend uses 8545, failover 8546) |
| 30303–30306 | Besu peer-to-peer between the four local validators |
| 18545–18548, 31303–31306 | isolated Besu **test** network (only while its tests run) |

## 6. Troubleshooting

| Symptom | Meaning / fix |
|---|---|
| App works, evidence says "pending" | the chain is stopped or still starting – it is anchored automatically when Besu is back |
| `wait-ready` says no new blocks | fewer than 3 validators run (QBFT quorum). `blockchain-status.ps1`; look at `blockchain\network-data\node*\besu.log` |
| "Wrong chain or contract" in the explorer | the manifest does not match the running chain – nothing is submitted; do not redeploy blindly |
| a node did not stop cleanly | `stop-all` keeps the previous backup and copies nothing; run `blockchain-stop.ps1` again |
| restoring | stop everything, `blockchain-restore.ps1` **and** restore the matching Firebase save – chain and database belong together |
