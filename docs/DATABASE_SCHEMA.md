# Database schema (Stages 3–7 – Firestore, Realtime Database and Storage emulators)

Project ID: **`demo-pharmasentinel-ai`** (emulator-only; `demo-` projects cannot
exist in the cloud). All data is synthetic. Field names are the camelCase names
of `DATA_API_CONTRACTS.md`; enum values are their snake_case `wire` strings;
timestamps are Firestore Timestamps in UTC (the app shows IST).

Source of truth in code: `backend/app/store.py` (collection list),
`backend/app/records.py` (which fields each record exposes through the API),
`backend/seed/baseline.py` (baseline documents), `backend/seed/validate.py`
(integrity rules).

## 1. Principles

| Principle | How it is implemented |
|---|---|
| **Packages are the stock** | Inventory is *derived* from `packages` (custodian + state) on every read. There is no inventory collection. |
| **Ownership ≠ custody** | `packages.ownerOrgId` (legal owner) and `packages.custodianType` + `custodianId` (who physically holds it: `facility`, `shipment`, `driver`) are separate. Dispatch changes custody only; a confirmed warehouse receipt changes both. |
| **Units ≠ cartons** | `…Units` fields are medicine units, `…Cartons` fields are cartons. Cartons are never split in transport. |
| **Stable IDs** | Business records use readable sequential IDs (`BAT-05`, `PKG-028`, `SHP-07`, `ORD-06`, `RSV-04`, `TRQ-04`, `ALC-04`, `ALT-11`, `EVT-17`, `NTF-17`, `SCS-001`, `SCN-0001`) from `counters/{prefix}` read and written **inside the same transaction**, so two operations can never get the same ID. The document ID equals the record ID. |
| **Ledger never faked** | Every operational record has `ledgerStatus: "not_integrated"` and `ledgerTxRef: null` (validated). |
| **No passwords** | Passwords exist only inside the Auth emulator. `users` holds the profile. |
| **`seq`** | Seeded records carry `seq` (their Stage 2 list order) so lists keep the same order as the mock. New records have no `seq` and sort by ID/time. |

## 2. Collections

`(E)` = embedded in API responses (not a separate response object).

| Collection | Doc ID | Key fields | Written by |
|---|---|---|---|
| `users` | `uid` (= Auth uid, e.g. `USR-M01`) | `role`, `displayName`, `email`, `status` (`pending`/`active`/`suspended`), `organizationId`, `driverId`, `phone`, `isDemoAccount`, `demoGroup`, `registration{}` (self-registered only), `createdAt`, `createdBy` | seed, `POST /users/register`, `PATCH /me` |
| `organizations` | `ORG-…` | `name`, `type` (role), `registrationRef`, `stateCode`, `city`, `status` | seed |
| `facilities` | `FAC-…` | `organizationId`, `name`, `stateCode`, `city`, `capacityCartons` | seed |
| `drivers` | `DRV-…` | `userId`, `displayName`, `demoLicenseRef`, `verificationStatus` (never `verified`), `available`, `truckId` | seed, availability |
| `trucks` | `TRK-…` | `driverId`, `registrationNo`, `vehicleType`, `capacityCartons`, `available`, `activeShipmentId`, `refrigerated` | seed, allocation |
| `storage_profiles` | `SP-AMB`, `SP-COLD` | temperature / humidity limits (illustrative) | seed |
| `products` | `PRD-…` | `manufacturerId`, `name`, `shelfLifeDays`, `storageProfileId` (`SP-COLD` ⇒ cold chain) … | seed |
| `batches` | `BAT-nn` | `productId`, `manufacturerId`, `batchNumber` (upper-case), `manufacturedAt`, `expiresAt`, `totalUnits`, `cartonCount`, `status` (**derived** from cartons, §9 of the contracts), `qrPayload`, ledger fields, `createdAt`, `createdBy` | create batch; status refreshed by dispatch / receipt |
| `packages` | `PKG-nnn` | `batchId`, `qrId`, `initialUnits`, `remainingUnits`, `ownerOrgId`, `custodianType`, `custodianId`, `state` (`available`, `reserved`, `in_transit`, `held`, `expired`, `dispensed`), ledger fields | create batch, dispatch, receipt, review |
| `qr_registry` | `QR-PKG-nnn` | `packageId`, `batchId` – resolves a scanned QR value to its carton | create batch |
| `supply_links` | `{seller}__{buyer}` | `sellerOrgId`, `buyerOrgId`, `active` – authorises purchases and dispatch destinations | seed |
| `orders` | `ORD-nn` | `buyerOrgId`, `sellerOrgId`, `destinationFacilityId`, `status`, `requestedAt`, `acceptedAt`, `requestedBy`, `decidedBy`, `decisionNote`, `reservationId`, `itemCount`, ledger fields | purchase request, review, allocation |
| `order_items` | `{orderId}-{line}` | `orderId`, `lineNo`, `productId`, `requestedUnits`, `approvedUnits`, `receivedUnits` – **the item store**; the API embeds them as `order.items` (E) | purchase request, review |
| `reservations` | `RSV-nn` | `orderId`, `facilityId`, `packageIds`, `units`, `status` (`active`/`released`/`consumed`), `createdAt`, `createdBy` | review (accept) |
| `transport_requests` | `TRQ-nn` | `orderId`, `sourceFacilityId`, `destinationFacilityId`, `totalCartons`, `remainingCartons`, `status`, `packageIds` (reserved pool, FEFO order), `requiresColdChain`, `leg`, `reservationId` | review (accept), allocation |
| `allocations` | `ALC-nn` | `requestId`, `driverId`, `truckId`, `packageIds`, `acceptedAt`, `idempotencyKey` (= clientRequestId), `status` (`assigned`/`active`/`completed`/`cancelled`) | allocation |
| `shipments` | `SHP-nn` | `leg`, `sourceFacilityId`, `destinationFacilityId`, `status`, `packageIds`, `receivedPackageIds`, `orderId`, `allocationId`, `driverId`, `truckId`, `dispatchedAt`, `expectedAt`, `receivedAt`, `createdBy`, ledger fields | dispatch, allocation, receipt |
| `shipment_items` | `{shipmentId}_{packageId}` | `shipmentId`, `packageId`, `batchId`, `units`, `status` (`expected`/`received`), `addedAt`, `receivedAt`, `receivedBy` – per-carton receipt line (who/when). `shipments.packageIds` stays the list used by queries. | dispatch, allocation, receipt |
| `journeys` | `JRN-nn` | static snapshot (`progressPct`, `speedKph`, …). Mirrored to RTDB `/journeys/{id}/live`. Live simulation: Stage 6. | seed |
| `scan_sessions` | `{shipmentId}` | `sessionId` (`SCS-nnn`), `facilityId`, `scannedPackageIds`, `startedAt`, `startedBy`, `updatedAt` – one open session per shipment; deleted on confirm / clear | scan, clear, receipt |
| `scan_events` | `SCN-nnnn` | `sessionId`, `shipmentId`, `facilityId`, `code`, `outcome`, `message`, `at`, `packageId`, `scannedBy` – **every** attempt, accepted or rejected, kept for audit | scan |
| `documents` | `DOC-nn` | `ownerId` (org or driver), `ownerType`, `type`, `typeCode`, `number`, `issuingAuthority`, `issuedAt`, `expiresAt`, `status` (never `verified`), `submittedAt`; file: `storagePath` (server-made, never returned), `fileName`, `mimeType`, `sizeBytes`, `sha256`, `pages`, `uploadedAt`, `uploadedBy`(`Label`); review: `reviewDecision` (`accepted_for_demo` / `correction_requested` / `rejected`), `reviewRemarks`, `reviewedBy`(`Label`), `reviewedAt`, `reviewStartedAt`; versions: `version`, `replacesDocumentId`, `replacedByDocumentId`, `supersededAt`; `expiredAt`; `verificationPolicy: demo_policy_v1`, `verified: false` | seed, upload, replace, review, expiry check |
| `alerts` | `ALT-nn` | `title`, `description`, `category`, `severity`, `status`, `entityType`, `entityId`, `organizationIds`, `driverIds`, `stateCode`, `raisedAt`, `dedupeKey`, `statusChangedAt/By` | seed, partial receipt, regulator review |
| `notifications` | `NTF-nn` | `recipientUid`, `message`, `targetRoute`, `read`, `createdAt`, `alertId` | every operation |
| `audit_logs` | `EVT-nn` | `actorLabel`, `actorUid`, `action`, `entityType`, `entityId`, `occurredAt`, `organizationIds`, `driverIds` | every operation, registration |
| `dispensing` | `DSP-nn` | non-personal summaries (`units`, `prescriptionRef`, `identityMode: simulated`) | seed (Stage 7 adds writes) |
| `iot_devices` | `DEV-…` (`deviceId`) | static sensor snapshot (`temperatureC`, `humidityPct`, `heartbeatAt`, `storageProfileId`, `facilityId`/`shipmentId`, `simulated: true`). Mirrored to RTDB `/telemetry/{deviceId}/latest`. | seed |
| `idempotency_keys` | `sha256(operation:uid:clientRequestId)` | `operation`, `uid`, `clientRequestId`, `fingerprint` (canonical JSON of the payload without the key), `response`, `createdAt`, `expiresAt` (+24 h; TTL field in `firestore.indexes.json`) | every mutating operation, in the same transaction |
| `account_applications` *(Stage 4)* | `{uid}` | `id` (`APP-nn`), `role`, `status` (`draft` / `submitted` / `correction_requested` / `approved` / `rejected`), `applicantName`, `email`, `organizationId`, `facilityId`, `driverId`, `truckId`, `details` (saved form values), `createdAt`, `updatedAt`, `submittedAt`, `submissionCount`, `decidedAt`, `decidedBy`(`Label`), `decisionRemarks`, `history[] {at, action, by, byLabel, remarks}` | registration, onboarding, regulator decision |
| `reference_registry` *(Stage 4)* | `REG-{sampleKey}` | fictional authority registry + OCR ground truth for Stage 9 (`referenceNumber`, `holderName`, `typeCode`, `issuedAt`, `expiresAt`, `registryStatus`, `groundTruth`, `expectedOutcome`, `fictional: true`). **Never read by any user-facing endpoint**; not a review result. | seed |
| `counters` *(support)* | prefix (`BAT`, `PKG`, …; Stage 4 adds `ORG-M`/`W`/`D`/`P`, `FAC-…`, `DRV`, `TRK`, `APP`) | `last`, `width` – ID sequences (new IDs also skip any ID that already exists) | every create |
| `unique_keys` *(support)* | `batch_number__{org}__{NUMBER}`; Stage 4: `alert__{dedupeKey}` | `batchId` – batch-number uniqueness per manufacturer; `alertId` – one alert per dedupe key (no duplicates on refresh / retry) | create batch, Stage 4 alerts |
| `system` *(support)* | `seed` | `seedVersion`, `documentsVersion` (Stage 4: `stage4-documents-v1`), `seedFiles`, `mode`, `scale`, `anchor`, `loadedAt`, `counts`, `validation` | seed loader, Stage 4 upgrade |

Realtime Database (`demo-pharmasentinel-ai-default-rtdb`): `/telemetry/{deviceId}/latest`,
`/journeys/{journeyId}/live`, `/meta` – static Stage 3 snapshots written by the
seed loader for the connection test. Cloud Storage
(`demo-pharmasentinel-ai.appspot.com`): `system/connection-test.txt` and – Stage 4 –
the document files under `documents/{ownerId}/…` (seeded samples
`seed-DOC-nn.pdf|png`, uploads `{32 hex}.pdf|png|jpg`). Files are only reached
through the API; Storage rules deny all direct access.

Stage 4 also adds `stateCode` to driver records created by onboarding, and
`applicantUid` to organisations / facilities / drivers / trucks created by an
applicant (organisations start as `pending` and become `active` on approval,
`suspended` on rejection).

## 3. Relationships

```
organizations ─< facilities            organizations ─< users (organizationId)
drivers ─1:1─ trucks                   drivers ─1:1─ users (driverId)
products ─< batches ─< packages ─1:1─ qr_registry
supply_links: seller ─> buyer (authorises orders and dispatch destinations)
orders ─< order_items        orders ─1:1─ reservations ─ packageIds → packages
orders ─< transport_requests ─< allocations ─1:1─ shipments (W→D, assigned)
shipments ─< shipment_items ─ packageId → packages
shipments(M→W) ─1:1─ scan_sessions ─< scan_events
trucks.activeShipmentId → shipments
alerts / notifications / audit_logs reference everything (entityId, targetRoute)
```

## 4. Indexes (`firebase/firestore.indexes.json`)

Composite indexes for the queries the backend runs: notifications by recipient
+ time, packages by custodian + state, allocations by driver + status and by
request + time, reservations by facility + status, transport requests by status
+ time, orders by seller + status + time, scan events by session + time, audit
logs and alerts by organisation + time. Single-field equality queries use
Firestore's automatic indexes. A TTL policy is declared on
`idempotency_keys.expiresAt` (applies in production; the emulator keeps keys,
and the backend treats expired keys as absent).

## 5. Security rules

`firebase/firestore.rules`, `database.rules.json` and `storage.rules` **deny
every direct client read and write**. The Flutter app only talks to FastAPI;
the backend uses the Admin SDK (which bypasses rules) and enforces
authorisation in every endpoint. `backend/tests/test_security_rules.py` proves a
signed-in user cannot read or write any of the three databases directly.

## 6. Integrity rules (validated by `python -m seed validate`)

Unique IDs and QR identifiers; batch-number uniqueness; every reference
resolves; cartons per batch = `cartonCount` and Σ carton units = `totalUnits`;
units taken out of cartons = dispensed units; exactly one valid custodian per
carton (a shipment custodian must list the carton as outstanding, a driver
custodian must hold an open allocation); allocations ≤ truck capacity, inside
their request pool, no carton in two open allocations, one open allocation
per driver; `allocated + remaining = total` per request and a matching status;
active reservations hold reserved or allocated cartons and every reserved
carton is in an active reservation; busy trucks are unavailable and point at
their shipment; manufacturer → warehouse shipments have no driver; ledger
fields never fabricated; documents never `verified`; counters ahead of every
ID; every demo profile has a login with the same email (and logins without a
profile are reported).

## 7. Stage 5 additions (driver pickup)

| Collection | Change |
|---|---|
| `scan_sessions` | pickup sessions `pickup__{shipmentId}` with `purpose: "pickup"`, `scannedPackageIds`, `discrepancies[] {number, kind, label, note, packageIds, at, by, alertId}`, `restartedAt`. Receipt sessions (`{shipmentId}`) unchanged. |
| `scan_events` | pickup attempts with `purpose: "pickup"`, `driverId`; new outcomes `batch_code`, `wrong_shipment`, `carton_unavailable` |
| `shipments` | `pickupStartedAt`, `pickedUpAt`, `journeyId`; status `assigned → pickup_pending → in_transit` |
| `allocations` | `pickedUpAt`; status `assigned → active` |
| `packages` | at pickup: `state: in_transit`, `custodianType: driver`, `custodianId: DRV-…`, `custodyChangedAt`; `ownerOrgId` unchanged |
| `shipment_items` | `status: picked_up`, `pickedUpAt` |
| `journeys` | created at pickup: `allocationId`, `sourceFacilityId`, `destinationFacilityId`, `leg`, `pickedUpAt`, `simulated: true`, `simulationNote`, `routeId: null`, `status: ready`, progress/speed 0 |
| `unique_keys` | `journey__{shipmentId}` – at most one journey per shipment |
| `alerts` | pickup discrepancies: category `scan_mismatch`, `dedupeKey pickup_discrepancy:{shipmentId}:{n}` |
| `counters` | `JRN` continues the journey sequence |

Realtime Database: `/journeys/{journeyId}/live` snapshot written after a pickup
(idempotent; repair with `python -m seed sync-journeys`).

New validator rules (`python -m seed validate`): at most one journey per
shipment; journey driver/truck = shipment; a `ready` journey has an `in_transit`
shipment and no movement; cartons of an `in_transit` driver shipment are with
that driver in state `in_transit`; cartons of a not-yet-picked-up driver
shipment are still at its source facility.

## 8. Stage 6 additions (live simulation and virtual sensors)

Details: `SIMULATION_ARCHITECTURE.md`, `DATA_API_CONTRACTS.md` §13. All additive;
legacy Stage 1 journeys (no `simulated` flag) are not changed.

| Collection / path | Change |
|---|---|
| `journeys` | when first loaded by the engine: `route` (`version`, `nodes[]`, `cumulativeKm[]`, `totalKm`, `startNode`, `destinationNode`), `routeId` `RTE-{journeyId}`, `simulatorVersion` `sim-v1`; checkpoint map `sim` (position, heading, distance, target speed, multiplier, simulated time, off-route flag, pending turn, travelled nodes, deviation episode); `sequence` (only grows); status `ready → moving ⇄ paused → arrived`; `arrivedAt`; `delayAlerted` |
| `shipments` | on arrival `in_transit → awaiting_receipt`, `arrivedAt` |
| `journey_events` (new, `JEV-nnnn`) | milestones: `route_assigned`, `command_*`, `deviation_started`/`_ended`, `delayed`, `issue_reported`, `controller_timeout`, `recovered_after_restart`, `arrived` – never one record per tick |
| `sensor_events` (new, `SEV-nnnn`) | `scenario_set` (synthetic), `excursion_started`/`_ended` (temperature/humidity), `device_offline`/`device_online` |
| `iot_devices` | truck devices `DEV-{journeyId}` (`journeyId`, `shipmentId`, strictest product limits); every device: latest reading, `health`, `scenario`, `lastSampleAt` |
| `alerts` | `category`, `journeyId`, `ruleBased`, `conditionEndedAt`; de-duplication keys `route_deviation:{journey}:{episode}`, `delay:{journey}`, `sensor:{device}:{kind}:{episode}`, `device:{device}:offline:{episode}` |
| `unique_keys` | `arrival__{journeyId}` – one arrival audit/notification set |
| `system/sim_engine` | engine lease (`ownerId`, `expiresAt`) – one engine drives the journeys |
| RTDB `/journeys/{id}/live` | full live state every tick (about 1 s) with `sequence` |
| RTDB `/telemetry/{deviceId}` | `latest` + `history` (bounded: 120 samples ≈ 10 min) |

Arrival never changes `packages`, `allocations`, `trucks`, `drivers`,
`reservations` or inventory – that is Stage 7 receipt.

## 9. Stage 7 additions (receipt, holds, patients, dispensing)

All additive; upgrade of an existing database: `python -m seed ensure` → `loader.upgrade_to_stage7`
(adds only the fictional patients, referrals, prescriptions and their counters; repeat-safe;
marker `system/seed.stage7Version = stage7-dispensing-v1`).

| Collection | Change |
|---|---|
| `packages` | `dispensedUnits`, `openedAt`, `exhaustedAt`, `custodyChangedAt`, `lastReceivedShipmentId`; quality hold: `holdKind` (`storage_excursion` / `reported_damage`), `holdReason`, `heldAt`, `holdShipmentId`, `holdJourneyId`, `holdAlertIds`, `holdDecision`, `holdHistory`, `holdReleasedAt` |
| `shipments` | `receivedBy`; statuses `partially_received` / `received` for driver legs |
| `reservations` | `consumedPackageIds`, `consumedAt` |
| `allocations` | `completedAt` |
| `journeys` | `completedAt`; status `completed`, `trackingActive: false` |
| `orders` | `completedAt`; order items `receivedUnits` updated per delivery |
| `iot_devices` | `archived`, `archivedAt` (truck sensor of a completed journey) |
| `alerts` | categories `quality_hold`, `prescription` (blocked dispensing), `scan_mismatch` (delivery discrepancies / partial receipt); fields `shipmentId`, `packageIds` |
| `scan_sessions` | `delivery__{shipmentId}` (`purpose: delivery`, `scannedPackageIds`, `discrepancies[]`) |
| `scan_events` | `purpose: delivery` |
| `patients` (new, `PAT-nnnn`) | `displayName` (fictional, "(demo)"), `pharmacyOrgId`, `referralIds`, `status`, `patientRef` (pseudonym), `synthetic`, timestamps |
| `referrals` (new, `REF-nnnn`) | `patientId`, `issuerRef` (fictional), `issuedAt`, `status`, `pharmacyOrgId` |
| `prescriptions` (new, `RX-nn`) | `patientId`, `referralId`, `prescriberRef`, `productId`, `authorizedUnits`, `dispensedUnits`, `issuedAt`, `validUntil`, `status`, `dosageText` (copied text only), `pharmacyOrgId`, `caseLabel` |
| `identity_confirmations` (new, `IDC-nnnn`) | `patientId`, `referralId`, `prescriptionId`, `pharmacyOrgId`, `mode: simulated`, `confirmedBy`, `confirmedAt`, `expiresAt`, `usedByDispensingId`, `usedAt` – no biometric data |
| `dispensing` | `packageId`, `patientId`, `patientRef`, `referralId`, `prescriptionId`, `identityConfirmationId`, `dispensingRef` (`DREF-…`), `dispensedBy`, `remainingCartonUnits`, `remainingPrescriptionUnits`, `dosageText`, `ledgerStatus: not_integrated`, `ledgerTxRef: null` |

New validator rules: received driver shipments contain all their cartons; cartons not yet received
are still with the driver; completed journeys have a received shipment and no tracking; completed
allocations only for received shipments; `0 ≤ remainingUnits ≤ initialUnits`; `state dispensed ⇔
0 units`; `initialUnits = remainingUnits + dispensedUnits`; opened cartons are never reserved or
in an open allocation; prescription `dispensedUnits` = sum of its dispensing records and ≤
authorised; patients only in a pharmacy scope; active reservations may contain already received
(`consumedPackageIds`) cartons.


## 10. Stage 8 additions (blockchain outbox)

### `ledger_events/{eventId}` (document ID = keccak256 of `psl-event-id/1|` + eventKey)

| Field | Type | Notes |
|---|---|---|
| `id`, `eventKey` | string | deterministic; e.g. `DISPENSING|DSP-05`, `RETRO|BATCH_CREATED|BAT-11`, `BASELINE|v1|PKG-066` |
| `eventType`, `eventTypeCode` | string, int | 1–12 lifecycle, 13 baseline |
| `origin`, `originCode` | string, int | native 1, retrospective 2, baseline 3 |
| `schemaVersion`, `scheme` | int, string | 1, `psl-c14n/1` |
| `entityType`, `entityId`, `entityRef` | string | public business reference + its commitment |
| `refs`, `cartonIds`, `organizationIds`, `driverIds` | string[] | search + role scope (no personal data) |
| `operationTime`, `createdAt` | timestamp | original operation time; outbox commit time |
| `snapshot`, `canonical`, `payloadHash` | map, string, string | immutable snapshot, exact hashed text, Keccak-256 |
| `status` | string | pending / submitted / confirmed / retry_required / failed / integrity_mismatch |
| `sequence`, `attempts`, `lastError`, `nextAttemptAt`, `recovered`, `auditEventId` | mixed | worker bookkeeping |
| `tx` | map or null | submitted: `hash, nonce, sender, submittedAt`; confirmed: `+ blockNumber, blockHash, logIndex, contractAddress, chainId, network, sequence, gasUsed, effectiveGasPrice, feeWei, confirmedAt, writer` |

Written inside the business transaction (status `pending`). Composite indexes for real
Firestore: `ZERO_COST_DEPLOYMENT_PLAN.md` §2.

### `system` documents

| Document | Content |
|---|---|
| `system/ledger_worker` | lease `{owner, acquiredAt, renewedAt, expiresAt}` (45 s) |
| `system/ledger_inflight` | the one signed transaction in flight `{txHash, rawTx, nonce, sender, items[], submittedAt, workerId, network}` – stored before broadcasting |
| `system/ledger_status` | `{state: ok / unavailable / identity_mismatch, detail, since, network, workerId}` (written only on change) |
| `system/ledger_migration` | migration report `{version, ranAt, created, alreadyPresent, conflicts, retrospective, baselineCheckpoints, insufficientEvidence[], insufficientCount}` |

`seed/validate.py` checks: known status, ID derived from the key, snapshot = canonical text = hash,
no personal keys, confirmed means real 32-byte transaction / block hashes and integer block, log
and chain values, pending means no block metadata, no sequence confirmed twice on one contract.

## 11. Stage 9 additions (intelligent surveillance)

All Stage 9 records are **derived** results. They are written after the business transaction has
committed and never inside it, and no Stage 1–8 record is changed by them. The only exception is
`iot_devices/{id}.sensorSummary`, which the simulator updates in the write it already makes for each
reading. Research datasets are files (`backend/exports/research_datasets/`), never Firestore documents.

### `ml_assessments/{kind__entityId__modelVersion__explanationVersion__featureHash}`

| Field | Type | Notes |
|---|---|---|
| `kind`, `entityType`, `entityId` | string | `shipment` (SHP-…), `order` (ORD-…), `pharmacy_week` (`ORG-P01@2026-12-01`) |
| `status`, `message` | string | `assessed` / `insufficient_data` / `no_active_model` |
| `modelVersion`, `featureVersion`, `explanationVersion` | string | e.g. `shipment-if-20261201-052506-c951`, `features-1.0`, `explain-1.1` |
| `features` | map | feature → number or null (missing). **No identifiers, no personal data** |
| `evidenceCoverage`, `score`, `threshold`, `decision` | number, string | score = Isolation Forest anomaly score (not a probability) |
| `explanation`, `explanationMethod`, `reasons`, `ruleFlags` | list, string | local sensitivity; existing rules shown separately |
| `organizationIds`, `driverIds`, `refs`, `notes` | string[] | role scope and references |
| `assessedAt`, `trigger`, `evidenceCategory` | timestamp, string | `statistical_anomaly` |

### `surveillance_findings/{FND-<16 hex of sha256(dedupeKey)>}`

`kind` (`ml_anomaly` / `graph_flow` / `ocr_registry` / `compliance_warning`), `dedupeKey`, `title`,
`explanation`, `organizationIds`, `entityType`, `entityId`, `refs`, `version`, `severity`,
`severityRationale`, `reviewStatus`, `reviewHistory[]`, `assessedAt`, `evidence{…}`, optional
`latestEvidence` / `latestExplanation` / `updatedAt`, `alertId`, `automaticAction = "none (human review only)"`.
Created with `create()`, so a finding is never duplicated.

### `ocr_assessments/{documentId__v<version>__<sha256[:12]>__<configVersion>}`

One job per **file version and OCR configuration**: `documentId, documentVersion, fileSha256, ownerId,
typeCode, configVersion, state, attempts, createdAt, startedAt, completedAt, engine,
preprocessingProfile, pages, steps, quality, meanConfidence, seconds, textExcerpt (≤ 3,000 characters), fields,
assessment{…, officialVerification: false}, error, message`.

### `compliance_assessments/{auto ID}`

`organizationId, role, policyVersion, assessedAt, periodDays, components[], overallScore, band,
reliability, evidenceCoverage, priorityFlags[], priorityReview, weightsNote, disclaimer`. History is kept
(one document per assessment).

### `analytics_snapshots/graph` and `analytics_snapshots/integrity`

`graph`: the latest operational NetworkX result (§16 of `DATA_API_CONTRACTS.md`). Edges are stored as
`{from, to}` maps and components as `{members: […]}`, because Firestore does not allow nested arrays.
`integrity`: the latest Stage 8 "verify everything" result `{status, checkedAt, cartonCount, counts}`, which
the compliance score reuses so that verification does not run again.

### `iot_devices/{id}.sensorSummary`

`{version, sampleEverySec, limits, readings, tempMin, tempMax, tempSum, humMin, humMax, humSum, tempOut,
humOut, tempRun, humRun, tempMaxRun, humMaxRun, tempEpisodes, humEpisodes, offlineEpisodes, offlineSec,
firstAt, lastAt}`: the compact summary from `FEATURE_ENGINEERING.md`, updated by the simulator per reading.
The peak excess and the out-of-range fractions are derived from it (`sensor_summary.derived`).

New alert categories: `ml_anomaly`, `graph_flow`, `ocr_registry`, `compliance_warning`.

## 12. Stage 10 additions (surveillance centre, investigations, durable jobs)

Seven new collections (`backend/app/store.py`). Every write is made by a regulator action or a business
transaction through the backend; Firestore rules give clients no direct access. IDs use the existing `counters`
sequences, so they are stable and readable.

### `assessment_jobs/{kind__entityId}`

`id, kind (order / shipment / pharmacy_week / graph / compliance), entityId, ref, trigger, state (pending /
processing / retry / failed / completed), attempts, createdAt, requestedAt, nextAttemptAt, leaseUntil, startedAt,
completedAt, lastError, result{…}, rearmed, recoveredFromAbandoned, manualRetryBy, coalescedInto`. Written
**inside** the business transaction that makes the work necessary (`ASSESSMENT_JOB_ARCHITECTURE.md`).

### `investigation_cases/{CASE-0001}`

`id, title, summary, priority, status, origin, createdBy, createdByLabel, createdAt, latestActivityAt, deadlineAt, assignee{uid,
label}, linkedAlertIds, linkedFindingIds, evidenceCategories, organizationIds, driverIds, shipmentIds, packageIds,
batchIds, stateCodes, disclosedToOrganizationIds, resolution{outcome, remarks, at, by, official: false}, policy,
official: false`.

### `investigation_events/{IEV-…}` (append-only timeline)

`id, caseId, kind (case_opened / evidence_linked / note / assigned / status / clarification_requested /
clarification_response / clarification_reviewed / decision / reconciliation), text, refs, visibility (regulator /
shared), by, byLabel, at`.

### `investigation_evidence/{CASE-0001__type__refId}` (snapshots)

`id, caseId, type, refId, reason, capturedAt, capturedBy, version, snapshot (scrubbed copy), sourceFingerprint`.
The current / superseded / unavailable status is computed on read, not stored.

### `clarification_requests/{CLR-0001}`

`id, caseId, recipientType (organization / driver), recipientId, question, refs, requestedAt, requestedBy, dueAt,
status (requested / responded / further_information_requested / accepted / withdrawn), respondedAt,
responses[{n, text, documentIds, documentChecksums{docId: sha256}, by, byLabel, at}], reviews[{outcome, remarks,
shared, by, at}]`. Regulator-only remarks (`shared: false`) are removed before the recipient sees the request.

### `regulatory_decisions/{RDC-0001}`

`id, caseId, type, label, reason, message, packageIds, shipmentId, targetOrgId, by, at, official: false, policy
(demo-intervention-1.0), ledgerEventIds, communicatedTo, effects[]`.

### `review_events/{REV-0001}` (triage history)

`id, source (alert / finding), sourceId, action, fromStatus, toStatus, reason, by, byLabel, at, visibility:
regulator`, plus `assignee` for assignments.

### Fields added to existing collections

* `alerts/*` and `surveillance_findings/*`: `triage{assignee, assignedAt, deadlineAt, caseIds, resolution,
  reopenedAt, lastActionAt}`. The Stage 6/9 `status` / `reviewStatus` fields keep their meaning; triage moves
  them and appends to the history.
* `packages/*`: `holdCaseId`, `qualityReviewFlag{caseId, decisionId, at, note}`, `holdKind = regulatory_review` for
  regulator holds; `holdHistory[]` entries made from a case add `caseId`.
* `orders/*` and `shipments/*`: `supplyAuthorization{linkId, sellerOrgId, buyerOrgId, basis, checkedAt, version}`
  or `null` (Module U).
* `unique_keys/case_link__{alert|finding}__{id}`: `{kind: case_link, caseId}`. Prevents a second active case
  for the same record. A key that points to a resolved or closed case is ignored and overwritten, so a later case
  can link the record again.
* `ml_assessments/*` (order): `shortWindowContext`, `shortWindowNote`.

Files (not Firestore): `backend/exports/research_geo/` (cached research-map aggregates) and
`frontend/assets/maps/` (the offline India boundary asset, `MAP_DATA_PROVENANCE.md`).

## 13. Stage 11 additions

* `product_specs/{PRD}__v{n}` (immutable): `productId, version, name, strength, form, category, unitsPerCarton,
  storageProfileId, shelfLifeDays, prescriptionRequired, createdAt, createdBy, reason, immutable: true`.
* `products/*` adds `productCode, unitsPerCarton, status (draft / active / retired; missing = active for seeded
  products), specVersion, history[], createdAt, updatedAt, activatedAt, retiredAt, fictional`;
  `unique_keys/product_code__{CODE}`.
* `batches/*.productSpec`: the specification snapshot used for the batch (version, packaging, shelf life, storage
  profile and range, cold chain).
* `supply_link_requests/SLR-0001`: `linkId, sellerOrgId, buyerOrgId, requestedByOrgId, requestedBy,
  counterpartyOrgId, status, note, agreedAt, agreedBy, decidedAt, decidedBy, decisionReason, history[]`.
* `supply_links/*` adds `version, requestId, requestedByOrgId, agreedAt, authorizedAt, authorizedBy,
  authorizedByLabel, effectiveAt, deactivatedAt, deactivatedBy, deactivationReason, openOrdersAtDeactivation,
  origin, policy, history[]` (seeded links keep their original fields until changed).
* `reference_registry/REG-ADM-0001` (regulator-created) adds `holderReference, revision, history[], origin,
  createdBy`; `registryStatus` may be `withdrawn`.
* `facilities/*` adds `status, coldStorage, history[]`; `trucks/*` adds `history[]`.
* `packages/*` adds `writtenOffUnits, writtenOffAt, lossDisposition{caseId, decisionId, shipmentId, at, by, units,
  reason, policy, official: false, lastKnownCustody, lastKnownOwnerOrgId, clarification}, stateBeforeDisposition`;
  state `written_off`.
* `shipments/*` adds `writtenOffPackageIds, lossRecordedAt, lossCaseId, resolvedAt`; status `received_with_loss`.
  `allocations/*` adds `lossRecorded, writtenOffPackageIds`; `reservations/*` adds `writtenOffPackageIds`;
  `orders/*` adds `lossUnits` and status `completed_with_loss`; `order_items/*` adds `writtenOffUnits`;
  `shipment_items/*` status `written_off`.
* `alerts/*` / `surveillance_findings/*`: `triage.classification{value, label, reason, duplicateOf, by, at,
  previous}`.
* `compliance_assessments/*` adds `policyVersion = demo-compliance-1.1` documents (`…__p11`, `-2` suffix on
  collisions), `reviewAdjustments, previousAssessmentId, differencesFromPrevious, trigger`.
* `ledger_events/*` adds `contract` (`ledger` / `reconciliation`); the in-flight document stores the contract.
