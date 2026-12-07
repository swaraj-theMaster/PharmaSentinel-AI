# Blockchain architecture (Stage 8)

PharmaSentinel AI anchors committed supply-chain events on a **private, permissioned
Hyperledger Besu network** using **QBFT** consensus. Everything runs locally in Stage 8:
no public network, no external RPC provider, no cryptocurrency, no paid service.

```
 Flutter app (6 roles)                     Regulator: Blockchain Explorer
        │ HTTPS-ready REST (local http in Stage 8)            ▲
        ▼                                                     │
 FastAPI backend ──────────────────────────────────────────────┤
   business operation  ─┐ ONE Firestore transaction            │ /ledger/* (role scoped)
   (receipt, dispense…)  ├─► business records                  │
                         └─► ledger_events (outbox, pending)   │
   LedgerWorker (thread, Firestore lease) ◄─ wake-up after commit
        │  sign (writer key) → store hash + raw tx → broadcast → receipt + log check → confirm
        ▼
 Web3.py ─ JSON-RPC 127.0.0.1:8545 (failover :8546)
        ▼
 Besu node1 ─ node2 ─ node3 ─ node4   (QBFT validators, P2P 127.0.0.1:30303-30306,
        └── PharmaSentinelLedger      permissioned nodes + accounts, zero gas price)
```

## 1. Components

| Component | Where | Role |
|---|---|---|
| `PharmaSentinelLedger` (Solidity 0.8.30) | `blockchain/contracts/` | append-only evidence register (`SMART_CONTRACT_SPEC.md`) |
| Foundry (forge / anvil) | `tools/foundry/` | compile, Solidity tests, isolated Anvil test chains |
| Hyperledger Besu | `tools/besu/` | the real network (4 QBFT validators) |
| `besunet.py` + node supervisor | `blockchain/scripts/` | setup, start, graceful stop, status, deploy, backup, restore, measure |
| `app/chain/canonical.py` | backend | canonical serialization + Keccak-256 |
| `app/chain/events.py` | backend | the 12 lifecycle events → outbox documents (inside business transactions) |
| `app/chain/ledger.py` (`BlockchainLedger`) | backend | the only Web3 adapter (Anvil and Besu) |
| `app/chain/worker.py` | backend | outbox worker: lease, identity check, submit, confirm, recover |
| `app/chain/verify.py` | backend | integrity verification + integrity alerts |
| `app/chain/migration.py` | backend | historical migration (retrospective + baseline) |
| `app/chain/api.py` | backend | status, events, evidence, explorer, verify |
| `features/ledger/` + `ledger_repository.dart` | Flutter | Blockchain Explorer, evidence panels |

## 2. Networks (environment-specific, never mixed)

| Network | Chain ID | RPC | Keys | Manifest | Purpose |
|---|---|---|---|---|---|
| `besu-local` | 2026118 | 127.0.0.1:8545-8548 | `blockchain/network-data/keys/` | `blockchain/deployment/besu-local.json` | the application |
| `besu-test` | 2026119 | 127.0.0.1:18545-18548 | `blockchain/test-network-data/keys/` | inside the test data | disposable fault-tolerance tests |
| `anvil-test` | 31337 | random free port | generated per test | per test (temporary) | fast isolated backend tests |

Selected with `PHARMA_LEDGER_MODE` / `PHARMA_LEDGER_NETWORK` / `PHARMA_LEDGER_RPC_URLS`
(`app/chain/config.py`). Every RPC URL must be `http://` on a loopback host – anything else is
refused at startup. Production networks are not configurable in Stage 8. Anvil keys are
generated per test run; no Anvil key is ever used for Besu.

## 3. QBFT configuration

`blockchain/config/qbft-config.json` (template) → Besu's own `operator generate-blockchain-config`
creates the four validator keys and the genesis `extraData`:

| Setting | Value | Why |
|---|---|---|
| consensus | QBFT, 4 validators | Byzantine fault tolerant: 4 = 3f+1 with f = 1 → tolerates 1 faulty validator; quorum 3 |
| block period | 2 s | quick confirmations, low CPU when idle |
| request timeout | 4 s | round change when a proposer is down |
| epoch | 30 000 | validator vote reset period |
| hard forks | berlin, london, shanghai at genesis | matches `evm_version = shanghai` |
| `zeroBaseFee` | true | free-gas network: base fee 0 |
| `--min-gas-price`, `--tx-pool-min-gas-price` | 0 | transactions with gas price 0 are accepted |
| gas limit | 0x1fffffffffffff | no practical block-size limit for the demo |
| `alloc` | empty | no pre-funded accounts – nobody owns any coins |

Node settings (`network-data/node*/config.toml`, generated): RPC and P2P bound to 127.0.0.1;
`host-allowlist` localhost; RPC APIs only `ETH, NET, WEB3, QBFT, TXPOOL` (no ADMIN, DEBUG,
MINER, PERM); WebSocket, GraphQL, metrics and Engine API off; discovery off with static peers;
**node permissioning** (allowlist of the four enodes) and **account permissioning** (only the
admin, writer and a test auditor account may send transactions).

## 4. Trust model and honesty notes

* The backend signs all events with one writer key; the six roles do not sign individually.
* Four validators on one laptop prove the **mechanics** of QBFT (proposer rotation, quorum,
  one-node failure, quorum loss + recovery). They are not four independent organisations.
* Firestore remains authoritative. The chain makes later changes to recorded events detectable;
  it does not prove physical authenticity of medicines.

## 5. Persistence and coordinated save

`scripts\stop-all.ps1`: (1) `/internal/quiesce` (token in `backend/.runtime/`, random per run):
writes refused, simulation stopped, ledger worker drains its transaction in flight; (2) backend
stopped; (3) Firebase export + verification (incl. `ledger_events` and every document checksum);
(4) Besu nodes stopped **gracefully** (CTRL+C to each JVM through the supervisor – RocksDB is
closed cleanly; a running database is never copied); (5) verified copy of the chain data and
manifest to `blockchain/backups/latest` (SHA-256 of every file; the previous good copy stays if
verification fails). `scripts\start-all.ps1` restarts the same chain from `network-data` – the
contract is never redeployed on startup.

## 6. Moving the chain to the future host

Copy the **stopped** `blockchain/network-data/` (all four node folders, genesis, keys) and the
manifest to the approved machine, start the same Besu version, and check that the block hash at
the latest height and the runtime-code hash are unchanged before the backend is pointed at it.
Changing an RPC URL does not move history; a new chain would require clearly labelled
re-anchoring (`BLOCKCHAIN_INTEGRITY_RULES.md` §7).
