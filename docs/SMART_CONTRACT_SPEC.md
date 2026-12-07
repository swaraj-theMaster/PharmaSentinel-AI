# Smart contract specification – `PharmaSentinelLedger` (Stage 8)

Source: `blockchain/contracts/PharmaSentinelLedger.sol` · Tests: `blockchain/test/PharmaSentinelLedger.t.sol`
Compiler: Solidity **0.8.30**, EVM **shanghai**, optimizer 200 runs (`blockchain/foundry.toml`).
ABI + bytecode used by the backend: `blockchain/artifacts/PharmaSentinelLedger.json`.

## 1. Purpose

An **append-only evidence register**. For each committed supply-chain event it stores a
Keccak-256 commitment to the event snapshot, a commitment to a public business reference and
ordering metadata. No tokens, NFTs, payments or value transfers: no function is `payable`, the
contract has no `receive`/`fallback`, and the network charges a gas price of 0.

## 2. Roles

| Role | Who | Can |
|---|---|---|
| `admin` | deployer key (kept in `blockchain/network-data/keys/admin.key`, not used by the backend) | `setWriter`, `transferAdmin` |
| writer | backend key (`writer.key`) | `anchorEvent`, `anchorEvents` |
| anyone | – | read functions |

There is **no** function to edit or delete an anchored event – not even for the admin.

## 3. Data

```solidity
struct EventInput  { bytes32 eventId; uint64 sequence; uint16 eventType; uint16 schemaVersion;
                     uint8 origin; bytes32 payloadHash; bytes32 entityRef; uint64 operationTime; }
struct EventRecord { bytes32 payloadHash; bytes32 entityRef; uint64 sequence; uint64 operationTime;
                     uint64 anchoredAt; uint64 blockNumber; uint16 eventType; uint16 schemaVersion;
                     uint8 origin; address writer; }
```

* `eventType`: 1 `BATCH_CREATED` … 12 `DISPENSING`, 13 `BASELINE_CHECKPOINT`
  (table in `BLOCKCHAIN_INTEGRITY_RULES.md` §3).
* `origin`: 1 native Stage 8 event, 2 retrospectively anchored history, 3 baseline checkpoint.
* `operationTime`: original business time (unix seconds, UTC); `anchoredAt`: block timestamp.

## 4. Functions

| Function | Rules / reverts |
|---|---|
| `anchorEvent(EventInput)` | writer only (`NotWriter`) |
| `anchorEvents(EventInput[])` | writer only; 1–40 items (`EmptyBatch`, `BatchTooLarge`); atomic – one bad item reverts all |
| validation per item | non-zero `eventId`, `payloadHash`, `entityRef`; `eventType` 1–13; `schemaVersion` ≥ 1; `origin` 1–3; `operationTime` > 0 and ≤ block time + 300 s (`InvalidInput(reason)`); new `eventId` (`DuplicateEvent`); `sequence == eventCount()+1` (`OutOfOrder(expected, provided)`) |
| `setWriter(address,bool)` / `transferAdmin(address)` | admin only (`NotAdmin`), non-zero address |
| `eventCount()`, `exists(id)`, `getEvent(id)`, `eventIdAt(sequence)`, `matches(id, hash)`, `isWriter(addr)`, `admin()` | views |

## 5. Event log

```solidity
event LifecycleEventAnchored(bytes32 indexed eventId, uint64 indexed sequence, uint16 indexed eventType,
                             bytes32 payloadHash, bytes32 entityRef, uint64 operationTime, uint8 origin,
                             uint16 schemaVersion, address writer);
```

The backend confirms an event only when this log (from the manifest's contract address) is in
the transaction receipt with the expected event ID, sequence and payload hash.
`WriterUpdated` and `AdminTransferred` record administration.

## 6. Tests (Foundry, `forge test`)

Authorised writer · unauthorised writer · admin-only writer management · duplicate event ·
append-only (no overwrite, no delete function) · lifecycle ordering · independent events ·
atomic batch anchoring · batch limits · ten invalid-input cases · zero writer · historical
origins (retrospective / baseline, original timestamp preserved) · real log topics and data ·
no value accepted. Results of the actual run are in `docs/STAGE_8_HANDOFF.md`.

## 7. Static analysis (`forge lint`)

Result after review: 0 warnings. Reviewed and kept on purpose (annotated in the source):
reverts inside the `anchorEvents` loop (a batch is all-or-nothing; `require-revert-in-loop`
excluded in `foundry.toml`); `block.timestamp` used only as an upper sanity bound for operation
times (our own validators); `uint64` casts of block number / timestamp / array length (cannot
truncate for billions of years); writer changes always emit `WriterUpdated`.

## 8. Deployment

Once per network (`scripts\blockchain-setup.ps1` / `blockchain-deploy.ps1`). The manifest
(`blockchain/deployment/besu-local.json`, not published) records chain ID, contract address,
deployment transaction, block, block hash, gas used, gas price, admin and writer addresses and
the **runtime-code hash**. On every start the backend checks the chain ID and the runtime-code
hash; on a mismatch nothing is submitted. A second deployment is refused while the manifest's
contract exists on the chain; a manifest whose contract is missing (reset chain) is not silently
replaced.

## Stage 11: companion contract `PharmaSentinelReconciliation`

`blockchain/contracts/PharmaSentinelReconciliation.sol` – the same append-only interface and trust model as
`PharmaSentinelLedger` (`EventInput`, `anchorEvent(s)`, `eventCount`, `getEvent`, `eventIdAt`, `matches`, writer list,
no value transfer), with **one** event type: `1 = CARTON_LOSS_DISPOSITION`. It exists because the deployed ledger
accepts types 1–13 only and has no type for an authorised loss disposition; reusing another type would misrepresent the
evidence, and redeploying the ledger was not allowed.

* Deployed once on chain 2026118 at `0x509c9ab5Bf0961802Aa22f58b3eB75e17fF72DcC` (tx `0x3767bb1c…a9fe`, block 17,925,
  gas price 0), same admin and writer accounts; manifest `blockchain/deployment/besu-local-reconciliation.json`.
* The original contract, its manifest and all historical transactions are unchanged (artifact SHA-256
  `b23f2bc4…a771`, checked by a unit test).
* Tests: `blockchain/test/PharmaSentinelReconciliation.t.sol` (5: only type 1, unauthorised writer, duplicate,
  sequence / append-only, no value) – `forge test`: 19 passed in total.
* Payload and outbox rules: `INVENTORY_RECONCILIATION_POLICY.md` §5.
