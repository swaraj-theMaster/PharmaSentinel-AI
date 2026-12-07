# Blockchain integrity rules (Stage 8)

How PharmaSentinel AI turns a committed business operation into tamper-evident blockchain
evidence, and how that evidence is checked. Code: `backend/app/chain/` (canonical.py,
events.py, worker.py, verify.py, migration.py). Contract: `docs/SMART_CONTRACT_SPEC.md`.

> **What the blockchain proves – and what it does not.** A confirmed event proves that this
> exact event snapshot was recorded at that time and has not been changed since. It does **not**
> prove that a medicine is physically genuine, that a scan was honest, or that a person did
> what the record says. The backend is the only writer (see the trust model).

## 1. Trust model

* Firestore stays the **authoritative operational database**. The blockchain stores only
  commitments (Keccak-256 hashes) plus ordering metadata.
* The FastAPI backend holds the **only writer key** and anchors events on behalf of all six
  roles. The events are therefore *not* independently signed by each organisation. Ordinary
  users need no wallet, no MetaMask, no cryptocurrency.
* A separate **admin key** deployed the contract and manages writer addresses. It is not used
  by the running backend.
* All four QBFT validators run on one computer in Stage 8: this demonstrates consensus
  mechanics (rotation, quorum, fault tolerance), **not** independently controlled organisations.

## 2. Canonical payload hashing (`psl-c14n/1`)

### 2.1 Envelope

```json
{"eventKey":"…","eventType":"…","operationTime":"…","origin":"native|retrospective|baseline",
 "payload":{…},"schema":"pharmasentinel.ledger/1","schemaVersion":1}
```

### 2.2 Serialization rules

| Rule | Value |
|---|---|
| Encoding | UTF-8, no BOM; strings Unicode-NFC normalised |
| Field order | object keys sorted by Unicode code point, at every level |
| Whitespace | none (`,` and `:` separators only) |
| Arrays | order is significant; set-like arrays (carton IDs …) are sorted ascending by the builder |
| Numbers | integers only (whole units); **floats are refused** |
| Timestamps | UTC string `YYYY-MM-DDTHH:MM:SS.mmmZ` (milliseconds, always 3 digits); naive times refused |
| Null | explicit `null` for "not applicable"; optional fields are always present |
| Booleans | `true` / `false` |
| Version | `schema` + `schemaVersion` inside the hashed envelope |
| Hash | **Keccak-256** (Ethereum), `0x` + 64 lowercase hex – not SHA3-256 |
| Event ID | `keccak256("psl-event-id/1\|" + eventKey)` – deterministic, so a retry can never create a second ID |
| Entity reference | `keccak256("psl-entity/1\|" + TYPE + ":" + publicId)` – only PUBLIC business IDs (batch, carton, shipment) |

### 2.3 Deterministic test vectors (checked by `backend/tests/test_stage8_unit.py`)

Canonical bytes of the vector envelope (operation time 2026-11-30 12:00:00.123456 UTC):

```
{"eventKey":"DISPENSING|DSP-90","eventType":"DISPENSING","operationTime":"2026-11-30T12:00:00.123Z","origin":"native","payload":{"cartons":["PKG-2","PKG-1"],"note":null,"ok":true,"packageId":"PKG-900","qrId":"QR-PKG-900","units":10},"schema":"pharmasentinel.ledger/1","schemaVersion":1}
```

| Value | Result |
|---|---|
| payload hash | `0x853a9065d8b9648bbd89b942f6e9e8bdd56005c9c480950398c422ae12b21af6` |
| `event_id("DISPENSING\|DSP-90")` | `0xf9c1bc61788cc30efea6cfbaf7872fa2ce186a3e3276a104dba1f49d17c1b4aa` |
| `entity_ref("CARTON","PKG-900")` | `0x257997167eae9b74c044b1693e9b2c8a204476f32688bab377b3dec73fbb02fe` |
| Keccak-256 of empty input | `0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470` |

### 2.4 Immutable snapshots

Each `ledger_events` document stores the normalised envelope (`snapshot`), the exact hashed
text (`canonical`) and the hash (`payloadHash`), written in the **same Firestore transaction**
as the business change. Snapshots are never rewritten; the migration refuses to overwrite an
existing event whose hash differs.

## 3. The twelve lifecycle events (+ baseline)

| Code | Event | Written by | Key payload facts |
|---|---|---|---|
| 1 | `BATCH_CREATED` | create batch | batch, product, manufacturer, plant, dates, units |
| 2 | `CARTONS_REGISTERED` | create batch | every carton: package ID, **existing QR ID**, initial units, owner, custody |
| 3 | `DISPATCH_TO_WAREHOUSE` | dispatch | shipment, cartons + units, custody → shipment |
| 4 | `WAREHOUSE_RECEIPT` | warehouse receipt (full or partial) | only the cartons received **in this operation**, owner/custody after |
| 5 | `DRIVER_PICKUP` | pickup, warehouse → distributor | journey, driver, truck, cartons, custody → driver |
| 6 | `ARRIVAL` | simulation arrival milestone | journey, shipment, carton IDs (no custody change) |
| 7 | `DISTRIBUTOR_RECEIPT` | delivery receipt | received cartons only, outstanding cartons, held cartons |
| 8 | `SECOND_LEG_PICKUP` | pickup, distributor → pharmacy | as 5 |
| 9 | `PHARMACY_RECEIPT` | delivery receipt | as 7 |
| 10 | `QUALITY_HOLD_CREATED` | receipt with a hold | held cartons, hold kinds, alert IDs |
| 11 | `QUALITY_HOLD_DECISION` | regulator decision | decision, state after (remarks are not included) |
| 12 | `DISPENSING` | dispensing | dispensing record ID, carton, batch, product, units, carton units before / after, dispensed before / after |
| 13 | `BASELINE_CHECKPOINT` | migration | current carton state at the Stage 8 upgrade |

Not anchored: GPS ticks, sensor readings, scan attempts, notifications, documents.

### 3.1 Never in a payload (enforced by `events.FORBIDDEN_KEYS`, tested)

Patient name / ID / pseudonym, prescription ID, referral ID, identity-confirmation ID,
fingerprint or biometric data, dosage text, medical records, contact data, user IDs, e-mail,
authentication data, uploaded documents, private keys, the free-text regulator remarks and the
Stage 7 `dispensingRef`. They are **excluded – not hashed** (hashing personal data is not a
substitute for leaving it out). The dispensing event uses the non-personal record ID (`DSP-…`).
Since Stage 8 new `dispensingRef` values are random and no longer derived from any record.

### 3.2 Stage 10: regulator holds in investigation cases (no contract change)

The deployed contract (chain 2026118) accepts event types 1–13 only and was **not** redeployed:

* An authorised demo hold recorded in a case reuses **type 10 `QUALITY_HOLD_CREATED`**, with entity type `CASE`,
  entity ID = case ID and event key `QUALITY_HOLD_CREATED|<case>|<decision>`. Payload: `caseId, decisionId,
  holdKinds ["regulatory_review"], cartons[{packageId, qrId, batchId, holdKind, facilityId, ownerOrgId}],
  policy "demo-intervention-1.0", official false`. It contains no reasons, notes or clarification text.
* Retaining or releasing a hold from a case uses the existing Stage 7 operation, and therefore **type 11
  `QUALITY_HOLD_DECISION`**, exactly like the Stage 7 hold-decision page.
* Case decisions without a carton effect and case resolutions are not anchored (documented limitation).
* Checked on the development chain (2026-12-02): after hold RDC-0002 and release RDC-0003 of PKG-030 in
  CASE-0002, both events were confirmed on Besu, and `POST /ledger/verify` answered `confirmed_matching` for
  carton PKG-030 and for shipment SHP-14 (2 cartons).

## 4. Transactional outbox and states

| Status | Meaning (shown to users) |
|---|---|
| `pending` | Waiting to be written to the blockchain |
| `submitted` | Sent – transaction signed, stored and broadcast; waiting for its block |
| `confirmed` | Protected on the blockchain (receipt status 1 + matching contract log) |
| `retry_required` | Will be retried automatically (node down, race, lost receipt) |
| `failed` | The contract refused it permanently – technical review; dependent events wait |
| `integrity_mismatch` | The chain holds a different hash for this event ID |

Rules:

1. A failed business operation commits nothing → no ledger event.
2. A committed operation always has its ledger event (same transaction) → it cannot be lost.
3. No blockchain call inside a Firestore transaction.
4. One worker at a time (Firestore lease, 45 s); even without the lease the contract refuses
   duplicates (`DuplicateEvent`) and out-of-order sequences (`OutOfOrder`).
5. Before submitting, the worker asks the contract whether the event already exists; if it
   does with the same hash, the original transaction is recovered from the contract log.
6. The signed raw transaction and its hash are stored **before** broadcasting. After a crash the
   same transaction is looked up or re-broadcast – never a second copy of the evidence.
7. Confirmation = receipt status 1 **and** a `LifecycleEventAnchored` log from the manifest's
   contract with the same event ID, sequence and payload hash. Only then are the real
   transaction hash, block number / hash, log index, gas used and fee stored.
8. Ordering: the contract accepts only `sequence = eventCount + 1`. In the queue, events that
   share a carton or entity with an earlier unconfirmed / failed event wait; unrelated events
   continue.
9. Wake-ups come from committed transactions; otherwise the worker idles 5 s → 60 s
   (bounded queries of ≤ 60 documents), suitable for Firestore Spark quotas later.
10. Blockchain outage: business operations continue, evidence stays pending; after 10 minutes a
    deduplicated **infrastructure** alert (category `blockchain_infrastructure`) – never a fraud alert.

QBFT gives immediate finality: a transaction in a block is final, so one block = confirmed.
On Anvil every transaction is mined instantly.

## 5. Historical migration (Stage 1–7 records)

Additive, repeat-safe (deterministic IDs + marker `system/ledger_migration`), business records
are only read.

| Category | Origin | Used for |
|---|---|---|
| Native Stage 8 events | `native` | state reconstruction + timeline |
| Retrospectively anchored history | `retrospective` (original operation time preserved; anchoring time = block time) | timeline only, labelled everywhere |
| Current-state baseline checkpoint (one per carton) | `baseline` | starting point of verification for historical cartons |
| Insufficient evidence (e.g. Stage 1 seed rows without an operation time) | – | listed in the migration report, **no invented event** |

## 6. Integrity verification

For each carton in scope (carton, batch, shipment or everything):

1. recompute every event hash from its stored snapshot (and from the stored canonical text);
2. for every *confirmed* event, read the contract record: it must exist with the same hash and block;
3. rebuild the expected carton state: latest baseline (if any), else native registration, then
   transfers, receipts, holds, decisions and dispensing (retrospective events are not used);
4. compare with the database: original units, remaining units, dispensed units, owner, custody
   type, custodian, quality-hold flag; check conservation `original = remaining + dispensed`;
5. per shipment with native receipt evidence, compare the received carton set.

Example: evidence says 100 original − 10 dispensed = **90**; the database says **95** without
any lifecycle event → `state_mismatch` with *expected 90, recorded 95*.

| Result | Meaning | Alert? |
|---|---|---|
| `confirmed_matching` | evidence on chain and the database agrees | no |
| `pending` | some evidence not confirmed yet (never called tampering) | no |
| `blockchain_unavailable` | node unreachable – could not check | no (infrastructure) |
| `historical_incomplete` | carton without registration or baseline evidence | no |
| `anchor_failed` | contract refused the evidence | (alert raised by the worker) |
| `missing_confirmed_event` | Firestore says confirmed, contract has no record | **yes** |
| `payload_mismatch` | snapshot or on-chain hash differs | **yes** |
| `state_mismatch` | database differs from the evidence / conservation fails / receipt set differs | **yes** |

Alerts: category `blockchain_integrity`, one per carton/shipment and kind (deduplicated by a
signature of the differing values). Nothing is modified or re-anchored automatically; full
regulatory investigations follow in Stage 10.

## 7. Re-anchoring

If a new chain is ever necessary, the old chain data and manifests are kept, and every event
anchored again on the new chain must be labelled as *re-anchored* with the old transaction
reference – transaction hashes never "stay the same" when the RPC endpoint changes.

## 8. Stage 11: two contracts and written-off units

* Every outbox event records its `contract`. The worker sends one transaction at a time to either contract (same
  writer key, own sequence per contract, no nonce race); a missing companion manifest leaves its events pending with a
  visible reason.
* Verification checks each event against the contract it belongs to (`Verifier(client, ledger, recon)`), and the
  explorer's event detail does the same.
* Expected state: a `CARTON_LOSS_DISPOSITION` sets remaining units to 0 and adds the written-off units (the units
  before must equal the earlier evidence). Recorded state: `writtenOffUnits` (missing = 0 for older records; a
  never-opened carton is not counted as dispensed). Conservation: `initial = remaining + dispensed + writtenOff`.
* Measured: carton PKG-086 and shipment SHP-30 verify `confirmed_matching` after the disposition
  (`docs/research/stage11/LOSS_RECONCILIATION_DEMONSTRATION.md`); isolated Anvil test in `test_stage11_ledger.py`.
