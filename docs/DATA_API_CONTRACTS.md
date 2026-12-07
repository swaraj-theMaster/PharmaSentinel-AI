# Data and API contracts (Stages 1–5)

This document describes the **typed models, field naming, repository
interfaces and mock data** that exist in the Flutter app today, and how they
map to the future Firebase schema (blueprint §15–18) and FastAPI endpoints
(§19–20). **Stage 3 implements every endpoint below in FastAPI (`backend/`) on the Firebase emulators**; §10 lists the (additive) Stage 3 contract changes and **§11 the Stage 4 additions** (documents, onboarding, account review, QR labels) and **§12 the Stage 5 additions** (driver pickup, custody transfer, journey initialisation).

**Stage 2 added exact request/response DTOs for every operational workflow
(§7–§9 below).** They live in `frontend/lib/models/operations.dart` and are
the contract the Stage 3 FastAPI + Firebase implementation must honour.

## 1. Conventions

* Dart fields use **camelCase**, matching the blueprint's Firestore/JSON field names (e.g. `organizationId`, `expiresAt`, `capacityCartons`).
* Enum values carry a `wire` string in **snake_case** — the canonical value for JSON/Firestore (e.g. `OrderStatus.partiallyAllocated.wire == 'partially_allocated'`).
* All timestamps are **UTC** `DateTime`s; the UI displays them in IST.
* Quantities are integers in explicitly named units: `…Units` = medicine units, `…Cartons` = standardized cartons. A batch contains several cartons (`Package`), each with a unique `qrId`.
* Stable fixture IDs: `ORG-M01`, `ORG-W01`, `ORG-D01`, `ORG-P01`, `DRV-01`, `TRK-01`, `PRD-01`, `BAT-01`, `PKG-001…`, `ORD-01`, `SHP-01`, `JRN-01`, `ALT-01` (+ more, see §5).
* Ledger: every record has `ledgerStatus = not_integrated` and `ledgerTxRef = null`. Never invent hashes.

## 2. Models (`frontend/lib/models/`)

| Dart class | File | Blueprint collection | Notes |
|---|---|---|---|
| `AppUser` | identity.dart | `users` | No password field. `isDemoAccount` flags the six seeded identities. |
| `Viewer` | identity.dart | — | Derived from `AppUser`; scopes every repository query (`uid`, `role`, `organizationId`, `driverId`). The backend will derive this from the Firebase ID token. |
| `Organization` | identity.dart | `organizations` | `type` is a `UserRole` (manufacturer / warehouse / distributor / pharmacy). Uses `city` in place of `address`. |
| `Facility` | identity.dart | `facilities` | lat/lng omitted in Stage 1. |
| `Driver`, `Truck` | identity.dart | `drivers`, `trucks` | Capacity in cartons; `activeShipmentId`; Stage 2: `Truck.refrigerated` (cold-chain compatible), `copyWith`. |
| `StorageProfile`, `Product` | stock.dart | `storage_profiles`, `products` | Illustrative limits. |
| `Batch` | stock.dart | `batches` | `status: BatchStatus` (proposed: created, dispatched, at_warehouse, in_distribution — **derived** from carton custody, see §9), `ledgerStatus`, `ledgerTxRef` (always null). Stage 2: `createdAt`, `createdBy`, `qrPayload` (= batch ID). |
| `Package` | stock.dart | `packages` (+ `qr_registry` via `qrId`) | `ownerOrgId` vs `custodianType`/`custodianId` (facility, driver, shipment). `state: PackageState`. `qrId` = `QR-<packageId>` (opaque). `isFull` = never opened. |
| `InventoryLine` | stock.dart | `inventory` | **Derived** from packages per facility+batch; never stored separately → no double counting. |
| `Order`, `OrderItem` | logistics.dart | `orders`, `order_items` | Items embedded in the DTO. Stage 2: `decidedBy`, `decisionNote`, `reservationId`. |
| `TransportRequest` | logistics.dart | `transport_requests` | `totalCartons`, `remainingCartons`; Stage 2: `packageIds` (reserved pool, FEFO order), `requiresColdChain`, `leg`. |
| `Allocation` | logistics.dart | `allocations` | `packageIds`, `idempotencyKey`, `status` ∈ `assigned`, `active`, `completed`, `cancelled` (`AllocationStatus`). |
| `Shipment` | logistics.dart | `shipments` (+ `shipment_items` as `packageIds`) | `leg: ShipmentLeg`; Stage 2: `receivedPackageIds` (partial receipts), `createdBy`. |
| `Reservation` *(Stage 2)* | logistics.dart | `reservations` | `orderId`, `facilityId`, `packageIds`, `units`, `status` ∈ `active`, `released`, `consumed`. |
| `SupplyLink` *(Stage 2)* | logistics.dart | `supply_links` (proposed) | `sellerOrgId` → `buyerOrgId`, `active`. Authorises purchases and dispatch destinations. |
| Request / response DTOs *(Stage 2)* | operations.dart | — (API bodies) | See §7. `ScanSession` maps to `scan_sessions`; `ScanAttempt` to `scan_events`. |
| `Journey` | logistics.dart | `journeys` + RTDB `/journeys/{id}/live` | Static snapshot: `progressPct`, `speedKph`, `clockMultiplier`, `trackingActive`, `offRoute`, `sequence`, `updatedAt`. |
| `Alert` | oversight.dart | `alerts` | `organizationIds`, extra `driverIds` (drivers have no org), `dedupeKey`, `stateCode`. Validated transitions via `AlertStatus.allowedNext`. |
| `AppNotification` | oversight.dart | `notifications` | `targetRoute` always inside the recipient's own portal. |
| `ActivityEvent` | oversight.dart | `audit_logs` | Used for "Recent activity" and History. |
| `DocumentRecord` | oversight.dart | `documents` | None is `verified` in Stage 1. |
| `SensorReading` | oversight.dart | RTDB `/telemetry/{deviceId}/latest` + `iot_devices` | Static simulated values. |
| `DispensingRecord` | oversight.dart | `dispensing` | Non-personal summary; patient identifiers are not exposed. |
| `StateActivity` | oversight.dart | heatmap aggregate | Count + normalised rate (alerts per organisation). |
| `Kpi`, `ChartPoint`, `DashboardSummary` | oversight.dart | `GET /dashboard` response | Computed by the repository, not by widgets. |

Not modelled yet (later stages): `planned_routes`, `transfers`, `patients`, `referrals`, `prescriptions`, `ledger_events`, `anomaly_predictions`, `compliance_rules`, `compliance_scores`, `investigations`, `regulatory_holds`, `verification_results`, registries.

Canonical enums live in `models/enums.dart` and follow blueprint §14 exactly (`AccountStatus`, `DocumentStatus`, `OrderStatus`, `TransportRequestStatus`, `ShipmentStatus`, `JourneyStatus`, `PackageState`, `AlertStatus`, `LedgerStatus`) plus `UserRole`, `ShipmentLeg`, `BatchStatus`, `AlertSeverity`, `AlertCategory`.

## 3. Repository interfaces (`frontend/lib/repositories/`)

The UI only talks to two interfaces, exposed through Riverpod providers in
`providers.dart`. To integrate the backend, implement these interfaces and
change **only** `authRepositoryProvider` and `supplyRepositoryProvider`.

### `AuthRepository` (`auth_repository.dart`) — mock: `MockAuthRepository`

| Method | Future endpoint / service |
|---|---|
| `signIn(email, password)` | Firebase Auth sign-in, then `GET /me` |
| `register(RegistrationRequest)` | Firebase Auth create + `POST /users/register` (server rejects `regulator`) |
| `requestPasswordReset(email)` | Firebase Auth reset email (mock sends nothing) |
| `updateProfile(uid, displayName, phone)` | `PATCH /me` (proposed) |
| `signOut()` | Firebase Auth sign-out |
| `refreshUser(uid)` | `GET /me` |
| `demoAccounts` | Demo-only list; remove or hide in production |
| `resetDemo()` | Demo-only |

Errors are thrown as `AppFailure(code, message, fieldErrors)` (mirrors the API error shape `{code, message, fieldErrors?, correlationId}`). Codes used: `invalid_credentials`, `suspended`, `forbidden`, `conflict`, `not_found`.

### `SupplyRepository` (`supply_repository.dart`) — mock: `MockSupplyRepository`

Every query takes a `Viewer` and must be scoped exactly as the backend will scope it.

| Method | Future endpoint (base `/api/v1`) | Scope |
|---|---|---|
| `referenceData()` | `GET /organizations`, `/products`, … (lookup tables) | name lookups |
| `dashboard(viewer)` | `GET /dashboard` | role-specific KPIs + one chart |
| `alerts(viewer)` | `GET /alerts` | regulator: all; driver: `driverIds`; others: `organizationIds` |
| `updateAlertStatus(viewer, id, next)` | `PATCH /alerts/{id}` | regulator only; validated transition |
| `activity(viewer)` | `GET /audit` | same scoping as alerts |
| `notifications(viewer)` / `markNotificationRead` / `markAllNotificationsRead` | `GET /notifications`, `PATCH /notifications/{id}` | recipient only |
| `batches(viewer)` | `GET /batches` | manufacturer own; regulator all; others none |
| `batchTrace(viewer, batchId)` | `GET /batches/{id}` + `/history` | owner manufacturer or regulator; else `null` |
| `inventory(viewer)` | `GET /inventory` | own facilities (regulator all); FEFO-sorted |
| `orders(viewer, purchases\|sales)` | `GET /orders` | buyer or seller org |
| `shipments(viewer, scope)` | `GET /shipments` | `incoming`, `outgoing`, `ownProducts`, `ownJourneys`, `all` (regulator) |
| `transportRequests(viewer)` | `GET /transport-requests` | supplier: own source facility; driver: open, compatible ones **only while eligible** (Stage 2) |
| `driverWork(viewer)` | `GET /drivers/me/work` | own driver: truck, active job + manifest, visible requests, eligibility |
| `documents(viewer)` | `GET /documents` | own org / own driver; regulator all |
| `sensors(viewer)` | `GET /telemetry` | own facilities / linked shipments |
| `dispensing(viewer)` | `GET /dispensing` | pharmacy own; regulator; others empty |
| `stateActivity(viewer)` | `GET /heatmap` | regulator only (`forbidden` otherwise) |
| `organizations(viewer)` | `GET /organizations` | regulator all; others own |
| `resetDemo()` | — | demo only |
| *Stage 2 operations* | see §7 | |

### Riverpod providers (`providers.dart`)

* `sessionProvider` (`SessionController`) — current `AppUser?`; `signIn`, `register`, `updateProfile`, `signOut`, `resetDemo`.
* `viewerProvider` — `Viewer?` derived from the session.
* `dataRevisionProvider` — bumped after every mock mutation so query providers refetch (replace with Firestore/RTDB streams later).
* Query providers: `dashboardProvider`, `alertsProvider`, `activityProvider`, `notificationsProvider`, `batchesProvider`, `inventoryProvider`, `transportRequestsProvider`, `documentsProvider`, `sensorsProvider`, `dispensingProvider`, `stateActivityProvider`, `organizationsProvider`, `driverWorkProvider`, `referenceDataProvider`, and families `ordersProvider(direction)`, `shipmentsProvider(scope)`, `batchTraceProvider(id)`.
* `unreadCountProvider` — notification badge.
* Stage 2: `batchEligibilityProvider`, `dispatchOptionsProvider`, `supplierOptionsProvider`, `transportBoardProvider`, and families `receiptViewProvider(shipmentId)`, `orderProvider(orderId)`, `reservationPlanProvider(orderId)`, `transportRequestDetailProvider(requestId)`, `orderQuoteProvider((sellerOrgId, productId, units))`.
* `runOperation(ref, (repo, viewer) => …)` — runs a mutation as the signed-in user and bumps `dataRevisionProvider` so every portal refreshes. `newClientRequestId(prefix)` creates the idempotency key for one form submission.
* `routerProvider` (in `app/router.dart`) — GoRouter; redirect uses the pure function `resolveRedirect` in `app/route_guard.dart`.

## 4. Route guard contract (`app/route_guard.dart`)

`resolveRedirect({AppUser? user, Uri location}) → String?`

1. `/` and `/not-found` are always open.
2. Signed out: `/welcome`, `/login`, `/register`, `/forgot-password` allowed; everything else → `/login?from=<path>`.
3. Signed in on a public-only page → the `from` target if this user may open it, else the role home.
4. Non-active accounts (pending/suspended) → only `/account-status`.
5. A path whose first segment is another role's prefix → `/forbidden?from=<path>`.

This is UX only; the backend must enforce the same rules (Firebase rules + FastAPI checks — the Admin SDK bypasses rules).

## 5. Mock data (`frontend/lib/mock_data/seed.dart`)

Deterministic; the demo "now" is fixed at **28 Nov 2026 10:00 IST** (`core/demo_clock.dart`). Rebuilt on *Reset demo*.

| Records | IDs |
|---|---|
| Organisations | ORG-M01 Sentinel Demo Pharmaceuticals (Pune, MH), ORG-W01 Western Demo Storage Hub (Bhiwandi, MH), ORG-D01 Deccan Demo Distributors (Bengaluru, KA), ORG-P01 Demo Community Pharmacy (Mysuru, KA), ORG-M02 (GJ), ORG-D02 (TN), ORG-P02 (DL, pending) |
| Facilities | FAC-M01, FAC-W01, FAC-D01, FAC-P01, FAC-M02, FAC-D02, FAC-P02 |
| Drivers / trucks | DRV-01 + TRK-01 (4 cartons, refrigerated, busy on SHP-01). **Stage 2:** DRV-02 + TRK-02 (6, ambient), DRV-03 + TRK-03 (4, refrigerated), DRV-04 + TRK-04 (2, ambient), DRV-05 + TRK-05 (20, refrigerated), DRV-06 + TRK-06 (10, ambient, driver **off duty**) — logins `driver2…driver6@demo.example` |
| Supply links *(Stage 2)* | M01→W01, M02→W01 (dispatch); W01→D01, W01→D02 (purchases); D01→P01, D02→P02 (Stage 7) |
| Reservations *(Stage 2)* | RSV-01 (ORD-01, PKG-001…006, active), RSV-02/03 consumed |
| Products | PRD-01 Tramadol 50 mg (ambient), PRD-02 Insulin glargine (cold chain), PRD-03 Alprazolam 0.5 mg |
| Batches / cartons (100 units each) | BAT-01: 12 cartons PKG-001…012 (001–004 on truck, 005–006 reserved, 007–012 available at W01). BAT-02: PKG-013…018 dispatched to W01 (SHP-02). BAT-03: PKG-019…023 at plant, not dispatched. BAT-04: PKG-024 at pharmacy (70 units left), PKG-025…027 at distributor. **Total 27 cartons, each with exactly one custodian.** |
| Orders | ORD-01 D01←W01 600 u (partially allocated), ORD-02 P01←D01 completed, ORD-03 P01←D01 pending, ORD-04 D01←W01 completed, ORD-05 D02←W01 pending |
| Transport | TRQ-01 (6 cartons, 2 remaining — PKG-005/006 still open for a driver), TRQ-02/03 filled; ALC-01…03; SHP-01…06; JRN-01 (moving, 42 %), JRN-02/03 completed |
| Oversight | ALT-01…10, DOC-01…07 (none verified), 4 simulated sensors, DSP-01…04 (30 units), EVT-01…16, NTF-01…16 |

Consistency is enforced by `test/mock_repository_test.dart` (unique IDs, carton totals per batch, dispensing reconciles with PKG-024, allocation ≤ truck capacity, null ledger refs, scoping) and `test/stage2_operations_test.dart`.

**New IDs** created at run time continue each sequence (`BAT-05`, `PKG-028`, `SHP-07`, `ORD-06`, `RSV-04`, `TRQ-04`, `ALC-04`, `ALT-11`, `EVT-17`, `NTF-17` …). New timestamps are `DemoClock.now + n seconds` (n increases with every change) so ordering is deterministic. The stock in the Stage 1 seed is unchanged, so Stage 1 totals (27 cartons, 600 available units at W01, …) still hold.

## 6. Integration checklist for Stage 3+

1. Create `ApiSupplyRepository implements SupplyRepository` (Dio, `/api/v1`, Bearer Firebase ID token) and `FirebaseAuthRepository implements AuthRepository`.
2. Override the two providers in `main.dart` (keep mocks for tests/demo mode).
3. Replace `dataRevisionProvider` refreshes with streams for live data (journeys, telemetry, alerts, notifications).
4. Server derives the actor from the token — never trust `Viewer` from the client.
5. Use idempotency keys for reservation, allocation, pickup and receipt; server timestamps; transactions.
6. Keep enum `wire` values as the JSON contract.
7. Implement every §7 operation exactly, including error codes, so the Stage 2 screens keep working unchanged.

---

## 7. Stage 2 operation contracts (exact, for Stage 3)

Base path `/api/v1`. All bodies are JSON with **camelCase** keys; enums use
their snake_case `wire` value; dates are `YYYY-MM-DD`; timestamps are
ISO-8601 UTC. The actor (`uid`, role, organisation or driver) **always comes
from the Firebase ID token**, never from the body. Dart sources:
`models/operations.dart` (DTOs), `repositories/supply_repository.dart`
(interface), `repositories/mock_operations.dart` (reference implementation),
`domain/` (pure FEFO / FIFO / batch rules).

### 7.0 Shared rules

* **Errors:** `{code, message, fieldErrors?, correlationId}`. HTTP: `400` validation (`validation_failed`, `quantity_mismatch`, `quantity_not_whole_cartons`, `nothing_scanned`, `duplicate_carton`, `unexpected_carton`), `403` (`forbidden`, `unauthorized_supplier`, `unauthorized_destination`), `404` (`not_found`, `product_not_found`), `422` eligibility (`not_eligible`, `driver_not_eligible`, `driver_unavailable`, `incompatible_truck`), `409` every other state conflict (see §7.8).
* **Idempotency:** every mutating body has `clientRequestId` (string, 1–100 chars, unique per user per submission). Key = `operation:uid:clientRequestId`. Same key + same payload → the **original response** (no new writes). Same key + different payload → `409 idempotency_conflict`. Failed requests are not stored, so a retry may reuse the key. Store keys in `idempotency_keys/{hash}` with a TTL (≥ 24 h).
* **Atomicity:** each operation validates everything first, then writes all records in **one Firestore transaction** (the mock does this in one synchronous step). A failed operation changes nothing.
* **Demo eligibility policy `demo_policy_v1`:** a document counts when it is *on file and not rejected or expired*. It is **never** reported as verified. Stage 9 replaces it with OCR + registry verification. Shape: `EligibilityReport {policyId, eligible, checks:[{id, label, passed, detail}]}`.
* **Ledger:** every new record has `ledgerStatus: "not_integrated"` and `ledgerTxRef: null` until Stage 8.

### 7.1 Batch creation — `POST /batches` *(Module A)*

| | |
|---|---|
| Permission | role `manufacturer`, organisation `active`, `demo_policy_v1` eligible (`GET /batches/eligibility`) |
| Request `CreateBatchRequest` | `clientRequestId: string`, `productId: string`, `batchNumber: string`, `manufacturedOn: date`, `expiresOn: date`, `totalUnits: int`, `cartonUnits: int[]` |
| Response `CreateBatchResponse` (201) | `batch` (`id`, `productId`, `manufacturerId`, `batchNumber`, `manufacturedAt`, `expiresAt`, `totalUnits`, `cartonCount`, `status: "created"`, `qrPayload`, `ledgerStatus: "not_integrated"`, `ledgerTxRef: null`, `createdAt`, `createdBy`), `packages[]` (`id`, `batchId`, `qrId`, `initialUnits`, `remainingUnits`, `ownerOrgId`, `custodianType: "facility"`, `custodianId`, `state: "available"`), `productionFacilityId`, `auditEventId` |
| Validation | product exists (`product_not_found`) and belongs to the caller (`forbidden`); batch number 3–30 characters `[A-Z0-9-/]`, stored upper-case, **unique per manufacturer, case-insensitive** (`duplicate_batch_number`); `manufacturedOn ≤ today`; `expiresOn > manufacturedOn`, `expiresOn > today`, `expiresOn − manufacturedOn ≤ product.shelfLifeDays`; `1 ≤ totalUnits ≤ 100 000`; `1 ≤ cartons ≤ 60`; every carton ≥ 1 unit; `Σ cartonUnits = totalUnits` (`quantity_mismatch`) |
| Generated by server | `batch.id` (`BAT-nn`), one `PKG-nnn` + `qrId` (`QR-PKG-nnn`) per carton, `createdAt`, audit event, notification to the creator |
| Status | batch → `created`; cartons → `available` at the manufacturer's plant, owner = manufacturer |
| Collections | `batches`, `packages`, `qr_registry`, `audit_logs`, `notifications` |

### 7.2 Dispatch to warehouse — `POST /shipments/dispatch` *(Module B)*

Helper: `GET /shipments/dispatch-options` → `DispatchOptions {batches: [{batch, product, cartonsAtPlant: Package[]}], destinations: Facility[]}` (own, unexpired batches with full, available cartons at the plant; warehouse facilities linked through `supply_links`).

| | |
|---|---|
| Permission | role `manufacturer`; batch owned by the caller |
| Request `DispatchRequest` | `clientRequestId`, `batchId`, `destinationFacilityId`, `packageIds: string[]` |
| Response `DispatchResponse` (201) | `shipment` (`leg: "manufacturer_to_warehouse"`, `status: "in_transit"`, sorted `packageIds`, `dispatchedAt`, `expectedAt` = +1 day, `driverId: null`), `batchStatus` |
| Validation | batch exists and is own (`not_found` / `forbidden`); batch not expired (`batch_expired`); destination is a linked warehouse facility (`unauthorized_destination`); at least one carton (`validation_failed`); no duplicates in the list (`duplicate_carton`); every carton belongs to the batch (`unexpected_carton`) and is full and `available` at the plant (`already_dispatched`) |
| Effects | cartons: `custodianType: "shipment"`, `custodianId: <shipmentId>`, `state: "in_transit"`; **owner unchanged**; batch status re-derived (§9); notification to every user of the destination organisation → `/warehouse/incoming/{id}/receive`; audit event |
| No driver | this leg never creates allocations, trucks or journeys |
| Collections | `shipments`, `shipment_items`, `packages`, `batches`, `audit_logs`, `notifications` |

### 7.3 Carton scanning — `POST /shipments/{id}/scans` *(Module C)*

Helpers: `GET /shipments/{id}/receipt` → `ReceiptView {shipment, source, destination, expected: [{package, batch, scanned}], alreadyReceived: string[], session: ScanSession, receivable: bool, notReceivableReason?}`; `DELETE /shipments/{id}/scans` clears the session (nothing is received).

| | |
|---|---|
| Permission | role `warehouse` owning the destination facility (`forbidden`); leg `manufacturer_to_warehouse` (`not_receivable`); shipment status `in_transit`, `awaiting_receipt` or `partially_received` (`already_received` / `not_receivable`) |
| Request `RecordScanRequest` | `shipmentId`, `code` (QR value `QR-PKG-013` or carton ID `PKG-013`, any case) |
| Response `ScanResult` (200) | `attempt: ScanAttempt {code, outcome, message, at, packageId?}`, `session: ScanSession {shipmentId, facilityId, scannedPackageIds, attempts}` |
| Outcomes (`ScanOutcome.wire`) | `accepted`; `duplicate_scan` (already scanned in this session); `already_received` (confirmed in an earlier partial receipt); `unexpected_carton` (known carton, not in this shipment – the message never reveals the other shipment); `unknown_code` |
| Notes | A rejected scan is **recorded** for audit but never added to `scannedPackageIds`. An empty code → `400 validation_failed`. Scanning needs no idempotency key: it is naturally de-duplicated. |
| Collections | `scan_sessions` (one per shipment and facility), `scan_events` |

### 7.4 Warehouse receipt — `POST /shipments/{id}/receipt` *(Module C)*

| | |
|---|---|
| Permission | as §7.3 |
| Request `ConfirmReceiptRequest` | `clientRequestId`, `shipmentId`, `acceptPartial: bool` (default false), `note?: string` |
| Response `ConfirmReceiptResponse` (200) | `shipment`, `receivedPackageIds` (credited now), `missingPackageIds`, `creditedUnits`, `alertId?` |
| Validation | at least one scanned outstanding carton (`nothing_scanned`); if any outstanding carton is unscanned, `acceptPartial` must be true (`partial_not_confirmed`); shipment not already fully received (`already_received`) |
| Effects | scanned cartons: `ownerOrgId` **and** custody → the warehouse organisation / facility, `state: "available"` (`expired` if the batch has expired); shipment `receivedPackageIds += scanned`, `receivedAt`, status `received` (nothing missing) or `partially_received`; scan session deleted; batch status re-derived |
| Partial receipt | Missing cartons stay `in_transit` with the shipment. An alert (`category: "scan_mismatch"`, `severity: "medium"`, `dedupeKey: scan_mismatch:<shipment>:<receivedCount>`) is raised for the manufacturer and the warehouse; regulator users are notified. The rest can be scanned and confirmed later (status → `received`). |
| Double credit | Impossible: only cartons still outstanding can be scanned and confirmed, and inventory is derived from carton custody. |
| Notifications | source organisation users → `/manufacturer/transport`; regulators on a partial receipt |
| Collections | `shipments`, `packages`, `scan_sessions`, `alerts`, `audit_logs`, `notifications`, `batches` |

### 7.5 Purchase request — `POST /orders` *(Module D)*

Helpers: `GET /suppliers` → `SupplierOption[] {organization, facility, products: [{product, availableUnits, availableCartons, cartonSizes}]}`; `GET /suppliers/{orgId}/quote?productId=&units=` → `OrderQuote {productId, requestedUnits, availableUnits, lowerUnits, lowerCartons, higherUnits?, higherCartons?}` (+ derived `exact`, `exceedsStock`).

| | |
|---|---|
| Permission | role `distributor` (Stage 2); an active `supply_link` seller → caller with seller type `warehouse` (`unauthorized_supplier`) |
| Request `CreatePurchaseRequest` | `clientRequestId`, `sellerOrgId`, `items: [{productId, requestedUnits}]` (**exactly one item in Stage 2**) |
| Response `CreatePurchaseResponse` (201) | `order` (`id`, `buyerOrgId` = caller's organisation, `sellerOrgId`, `destinationFacilityId` = caller's facility, `status: "pending"`, `requestedAt`, `requestedBy` = uid, `items: [{productId, requestedUnits, approvedUnits: 0, receivedUnits: 0}]`) |
| Validation | product exists (`product_not_found`); `1 ≤ requestedUnits ≤ 100 000` (`validation_failed`); the seller has eligible stock (`insufficient_stock`); `requestedUnits ≤ availableUnits` (`insufficient_stock`); **requested units must equal a whole-carton FEFO total** (`quantity_not_whole_cartons`; the message names the nearest lower and higher amounts). The system never rounds. |
| Units vs cartons | `requestedUnits` are medicine units; cartons are never split in transport. |
| Effects | order created; notification to seller users → `/warehouse/orders/{id}`; audit event |
| Collections | `orders`, `order_items`, `audit_logs`, `notifications` |

### 7.6 Review and FEFO reservation — `POST /orders/{id}/review` *(Module E)*

Helper: `GET /orders/{id}/reservation-plan` → `ReservationPlan {orderId, productId, facilityId, requestedUnits, plannedUnits, outcome: "full" | "partial" | "none", cartons: [{packageId, batchId, batchNumber, expiresAt, units}], eligibleUnits, excluded: [{packageId, batchId, reason}]}` with `reason` ∈ `expired`, `held`, `reserved`, `allocated`, `opened`, `not_available`. For an order that was already decided, the plan lists the reserved cartons.

| | |
|---|---|
| Permission | role `warehouse`; caller organisation = `order.sellerOrgId` (`forbidden`) |
| Request `ReviewOrderRequest` | `clientRequestId`, `orderId`, `decision: "accept" | "reject"`, `plannedPackageIds: string[]` (the plan the reviewer saw), `acceptPartial: bool`, `reason?: string` |
| Response `ReviewOrderResponse` (200) | `order`, `reservationId?`, `transportRequestId?` |
| Validation | order is `pending` (`already_reviewed`); reject needs a `reason` of ≥ 5 characters; accept: outcome is not `none` (`insufficient_stock`); the server re-computes the plan and it must equal `plannedPackageIds` in order (`plan_changed`); `partial` needs `acceptPartial: true` (`partial_not_confirmed`); no planned carton may already be committed (`already_reserved`) |
| Accept effects | cartons → `state: "reserved"`; a `reservations` record (`active`); order → `accepted` with `acceptedAt`, `approvedUnits` = planned units, `decidedBy`, `reservationId`, `decisionNote` when partial; a **transport request** with `status: "open"`, `totalCartons = remainingCartons = n`, `packageIds` = planned cartons (FEFO order), `requiresColdChain` (any product with storage `SP-COLD`), `leg: "warehouse_to_distributor"`; buyer users and every **eligible** driver notified (→ `/driver/requests/{id}`); two audit events |
| Reject effects | order → `rejected`, `decisionNote` = reason; buyer notified; nothing reserved |
| Status transitions | order `pending → accepted` or `pending → rejected` |
| Collections | `orders`, `packages`, `reservations`, `transport_requests`, `audit_logs`, `notifications` |

### 7.7 Driver acceptance and FIFO allocation — `POST /transport-requests/{id}/accept` *(Module F)*

Helpers: `GET /transport-requests` (driver: open, compatible requests, **only while the driver is eligible**); `GET /transport-requests/{id}` → `TransportRequestView {request, source, destination, allocations: [{allocation, driverName, truck}], eligibility?, offerCartons?}`; `GET /drivers/me/work`; `PATCH /drivers/me/availability` (`SetAvailabilityRequest {available}`; refused with `active_allocation_exists` while the driver has a job).

| | |
|---|---|
| Permission | role `driver` with a driver record (`forbidden`); driver and truck come from the token, never from the body |
| Driver eligibility (`demo_policy_v1`) | `account_active`; `licence_on_file` (not rejected or expired; never "verified"); `truck_free` (truck available, no open allocation, no active shipment); `on_duty` (driver available); `truck_compatible` (a cold-chain load needs a refrigerated truck) |
| Request `AcceptTransportRequest` | `clientRequestId`, `requestId` |
| Response `AcceptTransportResponse` (201) | `allocation {id, requestId, driverId, truckId, packageIds, acceptedAt, idempotencyKey, status: "assigned"}`, `shipmentId`, `allocatedCartons`, `remainingCartons`, `requestStatus` |
| Rule | `allocatedCartons = min(truck.capacityCartons, request.remainingCartons)`; the cartons are the next `n` cartons of `request.packageIds` that are not in any open allocation (FEFO order is kept) |
| Error order | `not_found` → `already_accepted` (this driver already holds an open allocation on this request) → `request_closed` (status not open / partially allocated, or 0 remaining) → eligibility codes (`forbidden`, `driver_not_eligible`, `active_allocation_exists`, `driver_unavailable`, `incompatible_truck`) → `allocation_inconsistent` (reserved cartons do not match the records) |
| Effects (one transaction) | `allocations` + `shipments` (`status: "assigned"`, leg from the request, driver, truck, `allocationId`, `orderId`); request `remainingCartons −= n`, status `partially_allocated` or `filled`; truck `available: false` with `activeShipmentId`; order `partially_allocated` or `allocated`; cartons stay `reserved` at the warehouse until pickup (Stage 5); notifications to the warehouse, the buyer and the driver; audit event |
| Idempotency | The same `clientRequestId` returns the same allocation (no second allocation). A new key for a request the driver already holds → `already_accepted`. |
| Concurrency (Stage 3) | One Firestore transaction that reads the request, the open allocations of its pool, the truck and the driver, then writes everything or nothing. The mock demonstrates the rule; it is not proof of distributed concurrency safety. |
| Worked examples | 100 cartons and six 20-carton trucks → 20, 20, 20, 20, 20, then `request_closed`. Capacities 6, 4, 2, 20 on 30 cartons → 6, 4, 2, 18. Capacities 4 and 2 on 30 cartons → 24 remain, `partially_allocated`. |
| Collections | `transport_requests`, `allocations`, `shipments`, `trucks`, `orders`, `audit_logs`, `notifications` |

### 7.8 Error code reference

| Code | HTTP | Raised by |
|---|---|---|
| `validation_failed` | 400 | any (details in `fieldErrors`) |
| `quantity_mismatch` | 400 | 7.1 |
| `duplicate_batch_number` | 409 | 7.1 |
| `product_not_found` | 404 | 7.1, 7.5 |
| `not_eligible` | 422 | 7.1 |
| `batch_expired`, `already_dispatched` | 409 | 7.2 |
| `unexpected_carton`, `duplicate_carton` | 400 | 7.2 |
| `unauthorized_destination` | 403 | 7.2 |
| `not_receivable`, `already_received` | 409 | 7.3, 7.4 |
| `partial_not_confirmed` | 409 | 7.4, 7.6 |
| `nothing_scanned` | 400 | 7.4 |
| `unauthorized_supplier` | 403 | 7.5 |
| `insufficient_stock` | 409 | 7.5, 7.6 |
| `quantity_not_whole_cartons` | 400 | 7.5 |
| `already_reviewed`, `plan_changed`, `already_reserved` | 409 | 7.6 |
| `request_closed`, `already_accepted`, `active_allocation_exists`, `allocation_inconsistent` | 409 | 7.7 |
| `driver_not_eligible`, `driver_unavailable`, `incompatible_truck` | 422 | 7.7 |
| `idempotency_conflict` | 409 | every mutating operation |
| `forbidden` / `not_found` | 403 / 404 | every operation |

## 8. Record relationships after the Stage 2 flow

```
products ──< batches (BAT) ──< packages (PKG, qrId)      ownerOrgId + custodian
                                   │
dispatch ──> shipments (M→W, no driver) — receivedPackageIds
                                   │
orders (ORD) ──1:1── reservations (RSV, packageIds)
   │
   └──< transport_requests (TRQ, packageIds pool, remainingCartons)
              └──< allocations (ALC, FIFO) ──1:1── shipments (W→D, assigned) ── trucks.activeShipmentId

audit_logs and notifications reference all of the above (entityId / targetRoute).
```

Ownership vs custody: dispatch moves **custody** only; a confirmed warehouse
receipt moves **custody and ownership** to the warehouse; driver acceptance
changes neither (pickup in Stage 5 moves custody to the driver).

## 9. Derived values (never stored independently)

* **Inventory** per facility and batch = the cartons whose custodian is that facility, bucketed by carton state.
* **Batch status**: `created` (all cartons at the plant) → `dispatched` (some on a manufacturer → warehouse shipment, none received) → `at_warehouse` (some at a warehouse, none further) → `in_distribution` (some beyond a warehouse). Recomputed after every dispatch and receipt.
* **Manufacturer "Pending dispatch" KPI** = own batches with at least one carton still at the plant.

Stage 3: the batch `status` field is stored for convenience but always
re-derived inside the dispatch / receipt transaction (`operations.refresh_batch`);
inventory is still never stored.

## 10. Stage 3 implementation and contract changes

Everything in §1–§9 is implemented unchanged by FastAPI
(`backend/app/`) on the Firestore + Auth emulators. Field names, enum wire
values, HTTP methods, paths, validation rules, error codes and status
transitions are the Stage 2 ones. **All changes are additive** – the Dart
models ignore unknown fields, so nothing that existed was renamed or removed.

### 10.1 Additive response fields (so the existing screens work unchanged)

| Response | Added | Why |
|---|---|---|
| `DispatchResponse` | `batch` (the batch after re-deriving its status) next to `batchStatus` | the success screen shows the batch |
| `ReviewOrderResponse` | `reservation`, `transportRequest` (full records) next to `reservationId`, `transportRequestId` | the success screen lists the reserved cartons and the request |
| `AcceptTransportResponse` | `shipment`, `request` (full records) next to `shipmentId`, `remainingCartons`, `requestStatus` | the success screen shows the assigned shipment and what is left |
| `OrderQuote` | `exact`, `exceedsStock` (they were derived getters in Dart) | the client does not have to recompute them |
| operational records | `ledgerStatus: "not_integrated"`, `ledgerTxRef: null` on packages, shipments, orders, reservations, transport requests and allocations (not only batches) | "every new record" rule of §7.0 |

### 10.2 Endpoints added in Stage 3

| Endpoint | Purpose |
|---|---|
| `GET /system/status` (public) | project ID, server time, clock mode, seed version, emulator hosts, refresh model |
| `GET /auth/demo-accounts` (public) | demo identities for the sign-in picker (no passwords) |
| `GET /me`, `PATCH /me` | current profile (also for pending/suspended), profile update |
| `POST /users/register` | create the pending profile for a new Auth login (never regulator) |
| `GET /reference-data` | one call for the `ReferenceData` lookup tables |
| `POST /notifications/read-all` | "mark all as read" |
| `GET /transport-requests?shape=records` | the plain `TransportRequest[]` behind `SupplyRepository.transportRequests` (default `shape=board` returns the §7.7 views) |
| `GET /healthz` | liveness |

`GET /dashboard`, `/alerts`, `/audit`, `/notifications`, `/batches`,
`/batches/{id}`, `/inventory`, `/orders?direction=`, `/shipments?scope=`,
`/drivers/me/work`, `/documents`, `/telemetry`, `/dispensing`, `/heatmap`,
`/organizations` implement the §3 table (query values are the Dart enum names:
`purchases`/`sales`, `incoming`/`outgoing`/`ownProducts`/`ownJourneys`/`all`).
A record that is absent **or not visible to the caller** answers
`404 not_found` (the Dart repository turns that into `null`, as in the mock).

### 10.3 Error codes added in Stage 3

| Code | HTTP | Meaning |
|---|---|---|
| `unauthenticated` | 401 | no / malformed `Authorization` header |
| `invalid_token` | 401 | the ID token cannot be verified |
| `token_expired` | 401 | expired or revoked token (the app refreshes once, then asks to sign in) |
| `profile_missing` | 403 | an Auth login without a `users` profile (interrupted registration) – no privileges |
| `account_pending` / `account_suspended` | 403 | status gate on every data and operation endpoint |
| `conflict` | 409 | registration for a login that already has a profile; invalid alert transition (as in the mock) |
| `service_unavailable` | 503 | the emulator is not reachable |
| `contention` | 503 | the transaction was aborted by competing requests too many times; nothing was written; retry with the same `clientRequestId` |
| `internal_error` | 500 | unexpected server error (details only in the server log, by correlation ID) |
| `network_error`, `timeout` | — | client-side only (Flutter): the request may not have reached the server; the app keeps the same `clientRequestId` for the retry |

### 10.4 Behaviour notes

* **Actor from the token** – the request body never carries role,
  organisation, driver or truck; unknown body fields are rejected
  (`400 validation_failed`).
* **Idempotency** – persistent in `idempotency_keys` (24 h `expiresAt`),
  written in the same transaction as the effects. Scanning still needs no key.
* **IDs** continue each sequence through transactional counters (`BAT-05`,
  `PKG-028`, `SHP-07`, `ORD-06`, `RSV-04`, `TRQ-04`, `ALC-04`, `ALT-11`,
  `EVT-17`, `NTF-17`), exactly as the mock. Scan sessions get `SCS-nnn` and
  every scan attempt is kept as a `scan_events/SCN-nnnn` record (the mock
  dropped rejected attempts when a session was cleared).
* **Timestamps** – server clock (`PHARMA_CLOCK=system`); one timestamp per
  operation. In API mode the app's `DemoClock` follows the server clock.
* **Order items** are stored in `order_items` and embedded as `order.items`.
* **Shared data refresh** – periodic re-fetch (10 s) + after actions + manual;
  no push streams yet.

## 11. Stage 4 contracts – documents, onboarding, account review, QR labels

All Stage 2/3 contracts above are unchanged. Stage 4 only **adds** fields,
collections, endpoints and error codes. Every endpoint is under `/api/v1`,
needs `Authorization: Bearer <Firebase ID token>` and returns errors as
`{code, message, fieldErrors?, correlationId}`. Mutations that create
something carry a `clientRequestId` (persistent idempotency, §7.0).

### 11.1 Status model (no new account or document status values)

* **Account** `users.status` stays `pending | active | suspended`. The review
  workflow lives in the new record `account_applications/{uid}` whose `status`
  is `draft → submitted → approved` (account becomes `active`),
  `submitted → correction_requested → submitted …`, or `→ rejected`
  (account becomes `suspended`; the user can still sign in to read the reason).
  Decision: no new `AccountStatus` value was needed.
* **Document** `status` keeps the blueprint verification lifecycle
  (`submitted`, `processing`, `under_review`, `verified`, `rejected`,
  `expired`). Stage 4 **never writes `verified`** (and `processing` stays
  reserved for Stage 9 OCR). The human demo review is stored separately in
  `reviewDecision`:

| Regulator decision | `status` written | `reviewDecision` | `displayStatus` (computed) |
|---|---|---|---|
| (uploaded) | `submitted` | `null` | `submitted` |
| Mark as under review | `under_review` | `null` | `under_review` |
| Accept for demo | `under_review` (real verification still outstanding) | `accepted_for_demo` | `accepted_for_demo` |
| Request correction | `rejected` | `correction_requested` | `correction_requested` |
| Reject | `rejected` | `rejected` | `rejected` |
| Expiry check, date passed | `expired` | unchanged | `expired` |
| A newer version uploaded | unchanged | unchanged | `replaced` |

* **demo_policy_v1 is kept**: a document counts when it is on file, not
  `rejected` (which includes *correction requested*), not `expired` / past its
  expiry date, and – Stage 4 note – not replaced by a newer version. Batch
  creation (manufacturer: GMP certificate + manufacturing licence) and driver
  eligibility (`drivers.verificationStatus` mirrors the current driving-licence
  document) use this rule. Nothing is ever reported as verified.

### 11.2 Document types (academic prototype policy, not legal requirements)

| `typeCode` | Label | Who uploads | Required for approval |
|---|---|---|---|
| `gmp_certificate` | GMP certificate | manufacturer | manufacturer |
| `manufacturing_licence` | Manufacturing licence | manufacturer | manufacturer |
| `warehouse_licence` | Storage / wholesale licence | warehouse | warehouse |
| `wholesale_licence` | Wholesale drug licence | distributor | distributor |
| `retail_licence` | Retail drug licence | pharmacy | pharmacy |
| `driving_licence` | Driving licence (demo reference) | driver | driver |
| `facility_document` | Facility / organisation document | manufacturer, warehouse, distributor, pharmacy | – (optional) |
| `vehicle_document` | Vehicle registration (demo reference) | driver | – (optional) |

### 11.3 `documents` record (additive fields)

Existing: `id` (`DOC-nn`), `ownerId` (organisation or driver ID), `type`
(label), `number`, `status`, `submittedAt`, `expiresAt`, `verificationPolicy`,
`verified` (always `false`). New: `ownerType` (`organization|driver`),
`typeCode`, `issuingAuthority`, `issuedAt`, `storagePath` (server-generated
object name – **never returned by the API**), `fileName` (sanitised display
name), `mimeType` (validated from content), `sizeBytes`, `sha256`, `pages`,
`uploadedAt`, `uploadedBy`, `uploadedByLabel`, `reviewDecision`,
`reviewRemarks`, `reviewedBy`, `reviewedByLabel`, `reviewedAt`,
`reviewStartedAt`, `version` (1, 2, …), `replacesDocumentId`,
`replacedByDocumentId`, `supersededAt`, `expiredAt`. API responses add the
computed `displayStatus`, `displayLabel`, `hasFile` and (regulator lists)
`owner {id, type, name, role, status, stateCode}`.

### 11.4 Endpoints

| Method + path | Who | Request | Response | Main errors |
|---|---|---|---|---|
| `GET /onboarding` | own profile, any status (not regulator) | – | `OnboardingOut` (user, application, organisation/facility or driver/truck, `registrationDetails`, `documentTypes`, `checklist[]`, `documents[]`, `canEdit`, `canSubmit`, `missing[]`, `states[]`) | 403 |
| `PUT /onboarding/profile` | **pending** only | org roles: `organizationName, registrationRef, stateCode, city, facilityName, capacityCartons`; driver: `licenceRef, stateCode, truckRegistrationNo, vehicleType, capacityCartons (1–60), refrigerated`. **No IDs accepted** (unknown fields → 400) | `OnboardingOut` | 400 `validation_failed` (incl. registration ref / truck number already used), 409 `application_locked` |
| `POST /onboarding/submit` | pending | `{clientRequestId}` | `{application, auditEventId}` | 409 `application_incomplete`, `application_locked` |
| `GET /documents/types` | active or pending | – | `[{code, label, required}]` | – |
| `GET /documents` | active | query `status` (display status), `typeCode`, `ownerId`, `q`, `includeReplaced` | `DocumentOut[]` (own org/driver; regulator: all + `owner`) | – |
| `POST /documents` | active or pending owner (not regulator) | `multipart/form-data`: `file`, `typeCode`, `number`, `issuingAuthority`, `issuedOn`, `expiresOn` (YYYY-MM-DD), `clientRequestId` | 201 `{document, auditEventId, replacedDocumentId}` | 400 `validation_failed`, `document_expired`, `empty_file`, `malformed_file`; 413 `file_too_large`; 415 `unsupported_file`; 409 `application_incomplete`, `application_locked`, `idempotency_conflict`; 503 `storage_unavailable` |
| `POST /documents/{id}/replace` | owner | same multipart form (same `typeCode`) | 201, new version | + 409 `document_replaced`, 404 |
| `GET /documents/{id}` | owner or regulator | – | `{document, owner, versions[], history[], verification{policyId, ocr: not_implemented, registry: not_implemented, verified: false, note}, canReview, canReplace}` | 404 (also for other organisations' documents) |
| `GET /documents/{id}/file[?download=true]` | owner or regulator | – | the file bytes (`Content-Type` = validated type, `Content-Disposition` inline/attachment, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; sandbox`) | 404 `not_found` / `file_missing`, 500 `file_integrity_error` (checksum mismatch), 503 `storage_unavailable` |
| `POST /documents/{id}/start-review` | regulator | – | `DocumentOut` (submitted → under_review; no-op otherwise) | 403, 404 |
| `POST /documents/{id}/review` | regulator | `{decision: accept_for_demo / request_correction / reject, remarks (required, ≥ 5 characters, except for accept; ≤ 500), clientRequestId}` | `{document, auditEventId, alertId}` | 409 `already_reviewed`, `document_replaced`, `cannot_accept_expired`; 400 |
| `POST /documents/expiry-check` | regulator | – | `{checkedAt, expired[], expiringSoon[], alertsCreated[], rule}` | 403 |
| `GET /account-applications` | regulator | query `status`, `role`, `q` | `ApplicationOut[]` with summary (`ownerName`, `requiredDocuments`, `acceptedDocuments`, `documentsToReview`, `accountStatus`) | 403 |
| `GET /account-applications/{uid}` | regulator | – | `OnboardingOut` + `approvalBlockers[]`, `canDecide`, `canApprove` | 404 |
| `POST /account-applications/{uid}/decision` | regulator | `{decision: approve / request_correction / reject, remarks (required except approve), clientRequestId}` | `{application, user, auditEventId}` | 409 `application_incomplete` (blockers listed), `application_already_decided`, `application_not_submitted` |
| `GET /batches/{id}/labels` | batch manufacturer, regulator | – | `{batch, product, manufacturer, batchQrPayload, labels[{packageId, qrId, qrPayload, sequence, cartonCount, units, state}], watermark, note}` | 404 |
| `GET /batches/{id}/qr.png` | same | – | PNG of the batch QR (`qrPayload` = batch ID) | 404 |
| `GET /batches/{id}/labels.pdf` | same | – | A4 PDF, 8 labels per page | 404 |
| `GET /packages/{id}/qr.png`, `GET /packages/{id}/label.pdf` | same | – | carton QR PNG / single label PDF | 404 |

### 11.5 Uploads and Storage

* Limit: `MAX_UPLOAD_BYTES` (default **10 MiB**, allowed 1 KiB–50 MiB, in `backend/.env`).
* Accepted types are decided from the **file content**: PDF (`%PDF-`, opens with
  pypdf, 1–50 pages, not encrypted, no JavaScript / launch / embedded files /
  XFA / automatic actions), PNG and JPEG (fully decoded by Pillow, ≤ 40
  megapixels). Everything else (HTML, SVG, executables, ZIP/Office, empty,
  damaged) is refused. The browser's file name is only kept as a sanitised
  display name.
* Object name: `documents/{ownerId}/{sha256(uid:clientRequestId)[:32]}.{pdf|png|jpg}`
  – server generated, deterministic per request (a retry overwrites, never
  duplicates).
* Workflow: validate → idempotency look-up (a repeat returns the stored answer
  without uploading) → upload the object → **one Firestore transaction** creates
  the record, audit event, notifications and idempotency record → only then
  201. If the transaction fails the object is deleted unless a document already
  references it. Interrupted uploads leave at most an unreferenced object:
  `python -m seed storage-check [--fix]` lists orphans, missing files and size
  mismatches (and `start-all.ps1` runs the check on every start).
* Downloads are checked against the stored SHA-256; a changed file is refused
  (`file_integrity_error`). There are no public URLs: Storage security rules
  still deny every direct client request.

### 11.6 QR payload format (unchanged identifiers)

| Code | Encoded text (exactly) | Example | Accepted by |
|---|---|---|---|
| Carton label | the package's existing `qrId` = `QR-` + package ID | `QR-PKG-013` | `POST /shipments/{id}/scans` (`code`), also `PKG-013` |
| Batch label | the batch's existing `qrPayload` = batch ID | `BAT-05` | batch trace search |

QR images use error correction level M; label PDFs are generated
deterministically (ReportLab invariant mode). No new QR identity is created
when labels are opened again. QR codes are traceability references only – they
do not prove that a physical product is genuine.

### 11.7 Alerts and notifications (category `certificate`)

| Event | Notification to | Alert (deduplicated by `dedupeKey`) |
|---|---|---|
| Application submitted / resubmitted | every regulator | `application:{uid}:{n}` "New account application" (resolved on approval / rejection) |
| Application approved / correction requested / rejected | applicant | – |
| Document uploaded (active owner) | uploader + regulators | – |
| Document uploaded (pending applicant) | uploader (regulators are told on submission) | – |
| Document correction requested / rejected | owner users | `document_review:{docId}` (active owners) |
| Document accepted for demo | owner users | – |
| Expiry check: expired | owner users | `document_expired:{docId}` |
| Expiry check: expires within 30 days | owner users | `document_expiring:{docId}` (skipped if an open alert about the document exists, e.g. the seeded ALT-06) |

Every alert creation writes `unique_keys/alert__{dedupeKey}` in the same
transaction, so periodic refreshes and transaction retries never create
duplicates. The expiry check runs **only** when the regulator presses "Run
expiry check" or a developer runs `python -m seed expiry-check` – there is no
background scheduler.

### 11.8 New error codes

| Code | HTTP | Meaning |
|---|---|---|
| `empty_file` | 400 | The file has no content |
| `malformed_file` | 400 | Damaged PDF / image |
| `document_expired` | 400 | Expiry date already passed at upload |
| `file_too_large` | 413 | Larger than `MAX_UPLOAD_BYTES` |
| `unsupported_file` | 415 | Not PDF/PNG/JPEG by content, or active/encrypted PDF |
| `file_missing` | 404 | Record exists but its file is not in Storage |
| `file_integrity_error` | 500 | Stored file does not match its SHA-256 |
| `storage_unavailable` | 503 | Storage emulator unreachable (nothing saved) |
| `already_reviewed`, `document_replaced`, `cannot_accept_expired` | 409 | Review state conflicts |
| `application_incomplete`, `application_locked`, `application_not_submitted`, `application_already_decided` | 409 | Application state conflicts |

### 11.9 Flutter side

* New models: `models/compliance.dart` (`DocumentDisplayStatus`,
  `DocumentTypeOption`, `DocumentDetail`, `UploadDocumentRequest`,
  `PickedFile`, `FileDownload`, `OnboardingState`, `AccountApplication`,
  `ChecklistItem`, `CartonLabel` …); `DocumentRecord` gained optional Stage 4
  fields (the Stage 1–3 mock seed stays valid).
* New repository: `ComplianceRepository` (`repositories/compliance_repository.dart`)
  – `ApiComplianceRepository` (API mode) and `MockComplianceRepository`, which
  answers every file / review / onboarding action with the explicit failure
  `requires_api_mode` (never a fake success). QR **previews** work in both
  modes (drawn by `qr_flutter` from the same `qrId`).
* `ApiClient` gained `put`, multipart `upload` (with progress) and `getBytes`.

## 12. Stage 5 contracts – driver pickup, pickup scans, custody transfer, journey initialisation

Additive only: the Stage 2–4 contracts are unchanged. All routes are under
`/api/v1`, need an **active** account and return the standard error shape.

### 12.1 State transitions

| Record | Before pickup | Event | After |
|---|---|---|---|
| shipment (`driverId` set) | `assigned` (created by driver acceptance) | first **accepted** pickup scan | `pickup_pending` (+ `pickupStartedAt`, one "Pickup started" audit event) |
| shipment | `assigned` / `pickup_pending` | **confirm pickup** | `in_transit` (+ `dispatchedAt` = `pickedUpAt`, `journeyId`) |
| allocation | `assigned` | confirm pickup | `active` (+ `pickedUpAt`) |
| packages of the shipment | `state: reserved`, custodian `facility` = source | confirm pickup | `state: in_transit`, custodian `driver` = the driver ID (existing convention, as seed SHP-01); **`ownerOrgId` unchanged** |
| shipment_items | `expected` | confirm pickup | `picked_up` (+ `pickedUpAt`) |
| journey | – | confirm pickup | **created once**: `status: ready`, `progressPct 0`, `speedKph 0`, `clockMultiplier 1`, `trackingActive true`, `offRoute false`, `sequence 0`, `routeId null`, `startedAt null`, `simulated: true` |
| order | `allocated` / `partially_allocated` | confirm pickup of the **last** truck of the order | `in_transit` (unchanged while other trucks have not picked up) |
| reservation | `active` | – | stays `active` (its cartons are now in open allocations; consumed at delivery, Stage 7) |
| truck | busy (`activeShipmentId`) | – | stays busy |

Scanning **never** changes custody, inventory or reservations. Inventory stays
derived from carton custody, so the warehouse's reserved units drop exactly by
the units of the cartons that left; cartons of other trucks of the same order
stay `reserved` at the source facility.

### 12.2 Pickup scan sessions (separate from receipt sessions)

* `scan_sessions/pickup__{shipmentId}`: `purpose: "pickup"`, `shipmentId`,
  `facilityId` (source), `sessionId` (`SCS-nnn`), `scannedPackageIds[]`,
  `startedAt`, `startedBy`, `updatedAt`, `restartedAt?`, `discrepancies[]`.
  Receipt sessions keep `scan_sessions/{shipmentId}` without `purpose`.
* `scan_events/SCN-nnnn`: every attempt (accepted or rejected) with
  `purpose: "pickup"`, `sessionId`, `shipmentId`, `facilityId`, `code`,
  `outcome`, `message`, `at`, `packageId`, `scannedBy`, `driverId`. Rejected
  attempts are kept for audit; *Start again* clears only `scannedPackageIds`.

### 12.3 Scan outcomes (HTTP 200, field `attempt.outcome`)

| Outcome | When |
|---|---|
| `accepted` | carton of this shipment, at the source facility, `reserved`, batch not expired, in no other open allocation |
| `duplicate_scan` | already scanned in this session |
| `unknown_code` | no carton (by `qrId` or carton ID, any case) |
| `batch_code` | the code is a batch ID / batch `qrPayload` – a batch label is not proof of a carton |
| `wrong_shipment` | the carton belongs to another active shipment (e.g. another truck of the same order) |
| `unexpected_carton` | a real carton that is in no active job of yours |
| `carton_unavailable` | on the manifest but not collectable (moved, held, expired, assigned elsewhere) |

Whole-request errors: `404 not_found` (not your job – other drivers, other
roles), `403 forbidden` (not a driver), `409 already_picked_up`,
`409 not_pickupable` (shipment state), `409 truck_mismatch`,
`422 driver_not_eligible` (account not active or licence rejected/expired),
`400 validation_failed` (empty code).

### 12.4 Endpoints

| Method + path | Who | Request | Response |
|---|---|---|---|
| `GET /pickups/{shipmentId}` | assigned driver; read-only: source/destination organisation, the batches' manufacturer, regulator | – | `PickupViewOut`: shipment, allocation, request, driver, truck, source, destination, products (cartons/units), storage requirements, `requiresColdChain`, `manifest[{package, batch, productName, scanned, issue}]`, totals, `scannedCount`, `remainingCount`, `rejectedCount`, `attempts[]`, `discrepancies[]`, `pickupStatus` (`not_started` / `in_progress` / `picked_up`), `canScan`, `canConfirm`, `confirmBlockers[]`, `journey` |
| `POST /pickups/{shipmentId}/scans` | assigned driver | `{code}` (camera, image or typed – the same validation) | `{attempt, pickup}` |
| `DELETE /pickups/{shipmentId}/scans` | assigned driver | – | `PickupViewOut` (session restarted, history kept) |
| `POST /pickups/{shipmentId}/discrepancies` | assigned driver | `{kind: missing / damaged / mismatched / unavailable / other, note (5–500), packageIds[] (on the manifest), clientRequestId}` | 201 `{discrepancy, alertId, auditEventId}` – alert category `scan_mismatch`, notifications to source + destination organisations and the regulator; **releases, reassigns and completes nothing** |
| `POST /pickups/{shipmentId}/confirm` | assigned driver | `{clientRequestId}` | `{shipment, allocation, journey, orderStatus, transferredPackageIds, transferredUnits, auditEventId, realtimeSnapshot: written / pending}`; `409 pickup_incomplete` (lists missing cartons), `409 carton_unavailable`, `409 already_picked_up`, `409 allocation_inconsistent` |
| `GET /journeys/{journeyId}` | the driver, source/destination organisations, the batches' manufacturer, regulator | – | `{journey, shipment, source, destination, driver, truck, note}` |

Existing reads gained additive fields: shipments `pickupStartedAt`,
`pickedUpAt`, `journeyId`; allocations `pickedUpAt`; journeys `allocationId`,
`sourceFacilityId`, `destinationFacilityId`, `leg`, `pickedUpAt`, `simulated`;
`routeId` may now be `null`. `GET /drivers/me/work` and `GET /shipments`
already include the journey.

### 12.5 Confirmation transaction (full pickup only)

One Firestore transaction re-validates: idempotency record → actor is the
active driver of the allocation → account and licence → truck matches →
shipment `assigned`/`pickup_pending`, allocation `assigned` → **every** manifest
carton scanned in the pickup session → allocation and shipment list the same
cartons → each carton still at the source, `reserved`, unexpired and in no
other open allocation → no journey yet (`unique_keys/journey__{shipmentId}`).
Then, in the same commit, it writes the custody transfer, allocation, shipment,
truck, journey + uniqueness key, order status, audit events (pickup confirmed,
journey initialised), notifications (driver, source warehouse, destination,
manufacturers) and the idempotency record. Same `clientRequestId` → the stored
answer; another ID after success → `409 already_picked_up`. A fast read before
the transaction answers repeats immediately; the transaction remains the
authority.

**Realtime Database:** after the commit, the backend writes the initial snapshot
`/journeys/{journeyId}/live` (idempotent – same values each time). RTDB cannot
join a Firestore transaction; if this write fails the response says
`realtimeSnapshot: "pending"` and `python -m seed sync-journeys` rewrites every
snapshot from Firestore (the authority).

### 12.6 Flutter side

* `repositories/pickup_repository.dart`: `PickupRepository` (API +
  `MockPickupRepository`, which answers `requires_api_mode`), `PickupView`,
  `PickupLine`, `ConfirmPickupResult`, `DiscrepancyKind`, `pickupViewFromJson`.
* `ScanOutcome` gained `batchCode`, `wrongShipment`, `unavailable`;
  `Journey.routeId` is nullable.
* `core/qr_decoder.dart`: local QR decoding (pure Dart `zxing2` + `image`) for
  image files and camera frames; `features/pickup/` (pickup screen, camera
  session for Chrome, stub for other platforms).

## 13. Stage 6 contracts – live truck simulation, virtual sensors, surveillance alerts

Additive only: Stage 2–5 contracts are unchanged. Design: `docs/SIMULATION_ARCHITECTURE.md`.
All routes are under `/api/v1` (tag "M. simulation"), need an active account and
return the standard error shape.

### 13.1 Endpoints

| Method + path | Who | Request | Response |
|---|---|---|---|
| `GET /simulation/network` | any signed-in user | – | fictional road network: `version` (`fictional-net-v1`), `name`, `nodes[{id, x, y, kind: junction/facility, label, facilityId}]`, `segments[{from, to, lengthKm}]` |
| `GET /simulation/journeys` | scoped (see 13.4) | `includeFinished` (bool, default false) | list of summaries `{journey, shipment, source, destination, driver, truck, cartonCount, legacy, live}` |
| `GET /simulation/journeys/{id}` | scoped | – | summary + `route` (`{version, nodes[], cumulativeKm[], totalKm, startNode, destinationNode}`), `canControl`, `events[]` (last 25: `id, kind, message, at, simElapsedSec`), `note`, `limits` (`speedMinKph 10`, `speedMaxKph 80`, `speedStepKph 10`, `timeMultipliers [1,2,5,10,20]`), `devices[]` (sensor JSON + `canSetScenario`) |
| `GET /simulation/journeys/{id}/live` | scoped | – | `LiveOut` (13.2). **Poll about once per second.** A request from the assigned driver counts as the controller heartbeat. Legacy journeys: `409 not_simulated` |
| `POST /simulation/journeys/{id}/commands` | assigned driver only | `{command, value?, clientRequestId}` – `play`, `pause`, `resume`, `turn_left`, `turn_right`, `go_straight`, `speed_up`, `slow_down`, `set_speed` (value 10–80), `set_time_multiplier` (value 1/2/5/10/20) | `{description, eventId, sequence, live, replayed}` |
| `POST /simulation/journeys/{id}/issues` | assigned driver only | `{kind: breakdown/traffic/weather/cargo/other, note (≤500), clientRequestId}` | `201 {alertId, eventId}` |
| `GET /simulation/sensors` | facility devices: that organisation + regulator; truck devices: whoever may watch the journey | `history` (bool) | `[{deviceId, label, facilityId, shipmentId, journeyId, storageProfileId, limits{minTempC,maxTempC,minHumidityPct,maxHumidityPct}, scenario, temperatureC, humidityPct, readingAt, sequence, ageSeconds, health: normal/excursion/stale, simulated: true, history?[{seq, at, temperatureC, humidityPct}] (≤120), canSetScenario}]` |
| `POST /simulation/sensors/{deviceId}/scenario` | regulator (any device), organisation (own facility devices), driver (own truck device) | `{scenario: normal/temperature_excursion/humidity_excursion/disconnect, clientRequestId}` | `{deviceId, scenario, eventId, note}` – SYNTHETIC test control |

Errors: `403 forbidden` (may watch but not control / not allowed to set a
scenario), `404 not_found` (cannot see the journey at all – other drivers,
unrelated pharmacy), `409 invalid_transition`, `409 journey_arrived`,
`409 speed_out_of_range`, `409 turn_unavailable`, `409 no_junction`,
`409 not_simulated`, `409 idempotency_conflict`, `400 validation_failed`.

### 13.2 `LiveOut`

`journeyId, shipmentId, driverId, truckId, routeId, status (ready/moving/paused/arrived),
sequence (only grows – ignore lower values), x, y (fictional km), headingDeg,
segmentFrom, segmentTo, segmentPosKm, distanceKm, plannedDistanceKm, progressPct,
speedKph, targetSpeedKph, clockMultiplier, simElapsedSec, offRoute, routeIndex,
pendingTurn ({direction, at, to} or null), junctionOptions ({left/straight/right: nodeId}),
travelledNodes[], deviationEpisode, trackingActive, controllerConnected, updatedAt,
simulated, fault (null or a message when persistence failed)`.

### 13.3 Record changes (all additive)

| Record | New fields |
|---|---|
| `journeys` | `route`, `routeId` (`RTE-{journeyId}`), `simulatorVersion` (`sim-v1`), `sim` (map: `segmentFrom/To`, `segmentPosKm`, `x`, `y`, `headingDeg`, `distanceKm`, `plannedDistanceKm`, `targetSpeedKph`, `clockMultiplier`, `simElapsedSec`, `offRoute`, `routeIndex`, `pendingTurn`, `travelledNodes`, `deviationEpisode`), `arrivedAt`, `delayAlerted`; `status` may now be `moving` / `paused` / `arrived` |
| `shipments` | `status` `awaiting_receipt` on arrival (+ `arrivedAt`) |
| `alerts` | `category` (`route_deviation`, `delay`, `storage`, `device`, existing `certificate`; a driver-reported issue uses `delay`, or `storage` for a cargo problem), `journeyId`, `ruleBased`, `conditionEndedAt` |
| new `journey_events` (`JEV-nnnn`) | `journeyId, shipmentId, kind, message, at, simElapsedSec, by?` – milestones only |
| new `sensor_events` (`SEV-nnnn`) | `deviceId, kind, at, scenario?, synthetic, simulated, facilityId, shipmentId, journeyId` |
| `iot_devices` | truck devices `DEV-{journeyId}` (strictest limits of the products on board) + latest reading, health, scenario |
| RTDB | `/journeys/{id}/live` (LiveOut), `/telemetry/{deviceId}` (`latest`, `history`) |

Arrival changes **only** the journey (`arrived`, progress 100, speed 0) and the
shipment (`in_transit → awaiting_receipt`). Custody, ownership, inventory,
allocation and truck are unchanged until Stage 7 receipt.

### 13.4 Who sees which journey

Assigned driver (own); manufacturer (journeys carrying its products); warehouse
(outgoing); distributor (incoming); regulator (all, read-only); everyone else
`404`. Same rule as `GET /pickups/{id}` (`pickup.can_view`).

## 14. Stage 7 contracts – delivery receipt, quality hold, second leg, patients, dispensing

Additive only. Rules: `DISTRIBUTION_AND_DISPENSING_RULES.md`. All routes under `/api/v1`, active
account, standard error shape (`{code, message, fieldErrors?, correlationId}`), camelCase fields,
snake_case wire values, UTC ISO timestamps. Every mutating route takes `clientRequestId` (same ID →
stored answer with `replayed: true`; same ID with other content → `409 idempotency_conflict`).
OpenAPI tags "N. delivery receipt", "O. patients & dispensing", "P. traceability" (84 paths).

### 14.1 Status vocabulary (existing wire values – no synonyms added)

| Record | Stage 7 transitions |
|---|---|
| shipment (driver legs) | `awaiting_receipt` → `partially_received` → `received` |
| journey | `arrived` → `completed` (only by a full delivery confirmation) |
| allocation | `active` → `completed` (full receipt) |
| reservation | `active` → `consumed` when **all** its cartons are in `consumedPackageIds` |
| order | `in_transit` / `allocated` / `partially_allocated` → `partially_received` → `completed` |
| package (`state`) | `in_transit` → `available` / `held` / `expired` (receipt); `held` → `available` (demo release); `available` → `dispensed` at 0 units ("opened" = `remainingUnits < initialUnits`, derived) |
| truck | `available: false, activeShipmentId: SHP` → `available: true, activeShipmentId: null` (full receipt only) |

### 14.2 Endpoints

| Method + path | Who | Request | Response / effect |
|---|---|---|---|
| `GET /deliveries/{shipmentId}` | receiver; read-only: sender, manufacturer of the goods, driver, regulator | – | `shipment, orderId, allocation, journey, driver, truck, source, destination, arrivedAt, manifest[{package, batch, productName, status: expected/scanned/received, issue}], expectedCartons, expectedUnits, receivedCount, scannedCount, remainingCount, rejectedCount, attempts[], discrepancies[], journeyEvents[], alerts[], qualityHoldExpected, qualityNote, receiptStatus, canReceive, notReceivableReason` |
| `POST /deliveries/{id}/scans` | receiver | `{code}` | `{attempt{code, outcome, message, at, packageId}, delivery}` – outcomes in rules §3 |
| `DELETE /deliveries/{id}/scans` | receiver | – | delivery view (matched list cleared, history kept) |
| `POST /deliveries/{id}/discrepancies` | receiver | `{kind: missing/damaged/incorrect/quantity/tampering, note (5–500), packageIds[], clientRequestId}` | `201 {discrepancy, alertId}` |
| `POST /deliveries/{id}/confirm` | receiver | `{acceptPartial, note?, clientRequestId}` | `{shipment, journey, receivedPackageIds, missingPackageIds, heldPackageIds, creditedUnits, availableUnits, alertId, journeyCompleted, truckReleased, orderStatus, realtimeSync: written/pending, replayed}` |
| `POST /journeys/{id}/sync-final` | receiver, regulator | – | re-projects a completed journey to RTDB (repair) |
| `GET /quality-holds` | regulator (all), organisations (own cartons) | – | `[{package (hold fields), batch, productName, facility, alerts[]}]` |
| `POST /quality-holds/{packageId}/decision` | regulator | `{decision: release/keep_hold, remarks (≥10), confirm: true, clientRequestId}` | `{package, decision{decision, remarks, by, at, policy, official: false}}` |
| `GET /suppliers`, `GET /suppliers/{org}/quote`, `POST /orders` | distributor (→ warehouses) **and pharmacy (→ distributors)** | unchanged | unchanged; pharmacy ↔ warehouse = `403 unauthorized_supplier`; other roles `403 forbidden` |
| `GET /orders/{id}/reservation-plan`, `POST /orders/{id}/review` | the seller: warehouse **or distributor** | unchanged | the transport request gets `leg` from the seller type (`distributor_to_pharmacy`) |
| `GET /patients?q=` | pharmacy (own scope) | – | `[{id, displayName, pharmacyOrgId, referralIds, status, createdAt, createdBy, updatedAt, patientRef, synthetic}]` |
| `POST /patients` | pharmacy | `{displayName (3–60), referralIssuer?, clientRequestId}` | `201 {patient, referralId}` |
| `GET /patients/{id}` | pharmacy (own scope) | – | `{patient, referrals[], prescriptions[+remainingUnits, productName, eligibility], dispensing[], note}` |
| `PATCH /patients/{id}` | pharmacy | `{displayName?, status?: active/inactive, clientRequestId}` | `{patient}` |
| `POST /prescriptions/check` | pharmacy | `{prescriptionId, patientId, referralId?, productId?, units?}` | eligibility report `{eligible, checks[{id, label, passed, detail}], prescription, note}` – ids `rx_exists, pharmacy_scope, patient_match, referral_match, product_match, status_ok, not_expired, quantity_left` |
| `POST /identity-confirmations` | pharmacy | `{patientId, referralId, prescriptionId, clientRequestId}` | `201 {confirmation{id, …, mode: simulated, expiresAt, usedByDispensingId}, note}` |
| `GET /dispensing/stock?productId=` | pharmacy | – | `{cartons[{package, batch, opened, recommended}], excluded[{…, code, reason}], availableUnits, policy}` |
| `POST /dispensing/preview` | pharmacy | dispense request | all checks without change: `{eligibility, patient, prescription, package, batch, product, units, cartonUnitsAfter, prescriptionUnitsAfter, identityConfirmed, dosageText, canConfirm}` |
| `POST /dispensing` | pharmacy | `{patientId, referralId, prescriptionId, identityConfirmationId, packageId, units, clientRequestId}` | `201 {dispensing, package, prescription, replayed}` |
| `GET /dispensing` | pharmacy (own, with patientId), regulator (all, `patientId`/`referralId` null) | – | `DispensingOut[]` (+ `packageId, patientRef, prescriptionId, identityConfirmationId, dispensingRef, dispensedBy, remainingCartonUnits, remainingPrescriptionUnits, dosageText, ledgerStatus, ledgerTxRef`) |
| `GET /inventory/cartons` | organisations, regulator | – | `{cartons[{package, batch, product, facility, opened, expired, allocated}], incoming[…+shipmentId, shipmentStatus]}` |
| `GET /packages/{id}/trace` | regulator; organisations that handled the carton; the batch manufacturer | – | `{package, batch, product, steps[manufactured / shipment{leg, from, to, journeyId, journeyStatus, receivedAt} / dispensed{units, dispensingRef, prescriptionId, patientRef, patientId (owning pharmacy only)}], conservation{initialUnits, remainingUnits, dispensedUnits, recordedDispensingUnits}, ledgerStatus, ledgerTxRef: null}` |

`GET /inventory` lines gain `openedCartons, heldCartons, dispensedUnits, originalUnits` (all derived from the cartons).

### 14.3 Errors

`not_arrived` (409), `not_receivable` (409), `already_received` (409), `allocation_inconsistent` (409),
`custody_mismatch` (409), `partial_not_confirmed` (409), `nothing_scanned` (400), `not_held` (409),
`confirmation_required` (400), `prescription_not_found` (404), `wrong_patient`, `referral_mismatch`,
`prescription_ineligible`, `prescription_expired`, `prescription_exhausted`, `exceeds_prescription`,
`patient_inactive`, `identity_required`, `identity_mismatch`, `identity_already_used`, `identity_expired`,
`foreign_stock` (403), `wrong_product`, `stock_held`, `stock_expired`, `stock_unavailable`,
`carton_exhausted`, `insufficient_stock`, `pharmacy_not_eligible` (all 409 unless noted),
`validation_failed` (400), `forbidden` (403), `not_found` (404).

### 14.4 Affected collections and RTDB

Delivery: `packages, shipments, shipment_items, reservations, allocations, journeys, journey_events,
trucks, orders, order_items, iot_devices (archived), scan_sessions (delivery__…), scan_events,
alerts, unique_keys, audit_logs, notifications, idempotency_keys`; RTDB `/journeys/{id}/live`
(final state written after the commit, sequence-aware). Dispensing: `dispensing, packages,
prescriptions, identity_confirmations, audit_logs, notifications, idempotency_keys`.


## 15. Stage 8 contracts – blockchain evidence, explorer, integrity verification

All under `/api/v1`, signed-in active users. Rules: `BLOCKCHAIN_INTEGRITY_RULES.md`.
Hashes are `0x` + 64 lowercase hex; times are ISO-8601 UTC. Every transaction / block value is
read from the node – never invented. Mock mode in Flutter never shows any of it.

| Method + path | Who | Returns |
|---|---|---|
| `GET /ledger/status` | every role (counts, worker and migration: regulator only) | `enabled, mode, network, consensus, expectedChainId, contractAddress, deployBlock, deployTxHash, available, identityOk, problem, node{chainId, latestBlock, latestBlockHash, latestBlockTime, gasPrice, peerCount, validators[], eventCount}, gasPriceWei, configuredValidators, counts{pending, submitted, confirmed, retry_required, failed, integrity_mismatch, integrityDiscrepancies}, worker{running, lastError, cycles, state}, migration` |
| `GET /ledger/events?q&type&status&origin&limit&after` | regulator: all; others: own organisation (`organizationIds`) / own journeys (drivers) | `{items: LedgerEventOut[], next}`; `q` = transaction hash, event ID or a reference (`BAT-…`, `PKG-…`, `QR-PKG-…`, `SHP-…`, `JRN-…`, `DSP-…`); `limit` 1–100 (25) |
| `GET /ledger/events/{eventId}` | as above (403 for other organisations) | `{event: LedgerEventOut + snapshot, canonical, entityRef, schemaVersion, scheme, check: {status, recomputedHash, onChain, problems[]}}` |
| `GET /ledger/evidence?ref=` | role scoped | `{ref, overall: none / confirmed / pending / problem, counts, items[]}` (evidence panels) |
| `GET /ledger/timeline/{ref}` | role scoped | `{ref, items[]}` ordered by operation time (QR IDs accepted) |
| `GET /ledger/tx/{hash}` | regulator | `{receipt{txHash, status, blockNumber, blockHash, gasUsed, effectiveGasPrice, feeWei, from, to, logs[]}, transaction{…}, events[]}` |
| `GET /ledger/blocks/{number or latest}` | regulator | `{number, hash, parentHash, timestamp, transactionCount, transactions[], gasUsed, gasLimit, miner, baseFeePerGas, extraDataBytes}` |
| `POST /ledger/verify {scope, id, raiseAlerts}` | regulator | `VerifyReport` (below); `scope` = carton / batch / shipment / all |
| `GET /ledger/metrics` | regulator | worker transaction timings (submit / confirm seconds, gas, fee) |
| `POST /internal/quiesce` (header `X-Quiesce-Token`) | `stop-all.ps1` only (random per-run token file) | refuses new writes, stops the simulation, drains the ledger worker |

`LedgerEventOut`: `id, eventKey, eventType, label, origin (native / retrospective / baseline),
entityType, entityId, refs[], cartonIds[], operationTime, createdAt, status, statusText,
payloadHash, sequence, attempts, lastError, recovered, tx{hash, blockNumber, blockHash, logIndex,
contractAddress, chainId, network, gasUsed, effectiveGasPrice, feeWei, confirmedAt, submittedAt, sequence}`.

`VerifyReport`: `status, label, cartonCount, eventCount, counts, cartons[{packageId, status, basis,
comparison[{field, label, expected, recorded, matches}], conservation{original, remaining,
dispensed, holds, expectedRemaining}, problems[]}], shipments[{shipmentId, expectedReceived[],
recordedReceived[], status, problems[]}], events[…], alertIds[], durationMs, totalMs, note`.
Statuses: `confirmed_matching, pending, blockchain_unavailable, historical_incomplete,
anchor_failed, missing_confirmed_event, payload_mismatch, state_mismatch`.

New alert categories: `blockchain_integrity` (high), `blockchain_infrastructure` (medium).
New behaviour: `503 service_unavailable` while the server is quiescing for a safe save.
The per-record `ledgerStatus` / `ledgerTxRef` fields of Stages 1–7 are retired placeholders and
stay `not_integrated` / `null`; evidence lives in `ledger_events`.


## 16. Stage 9 contracts – intelligent surveillance (ML, graph, OCR, compliance)

All under `/api/v1`, tag "R. intelligent surveillance", signed-in active users. Every score, metric and OCR
value is computed on the server with the real algorithms (`ML_ARCHITECTURE.md`, `GRAPH_ANALYSIS_SPEC.md`,
`OCR_ARCHITECTURE.md`, `COMPLIANCE_SCORING_RULES.md`). **No endpoint trains, uploads or replaces a model.**
Cached results always carry their computation time. Mock mode in Flutter calls none of these endpoints; it
shows "Needs the local server" instead.

| Method + path | Who | Returns |
|---|---|---|
| `GET /intel/overview` | regulator | `openFindings, findingsByKind{ml_anomaly, graph_flow, ocr_registry, compliance_warning}, blockchainIntegrityAlerts, assessments, models{kind: {version, threshold, trainedAt, test{…}, label}}, ocrStates{waiting, processing, completed, failed, retry_required}, graphComputedAt, evidenceCategories{…}` |
| `GET /intel/models` | every role (evaluation metrics: regulator only) | `{models: {kind: {kind, label, active, previous, features[{name, definition, unit, source, missingPolicy, interpretation}], algorithm, params, threshold, thresholdMethod, scoreDefinition, trainedAt, trainingSeconds, trainingDataset, split, splitPositives, splitMethod, artifactSha256, dependencies, featureVersion, [metrics, perScenario, inference, evaluationRun]}}, note}` |
| `GET /intel/findings?kind&status&org&limit&after` | regulator: all; organisations: findings naming them | `{items: Finding[], next}`; `limit` 1–100 (25) |
| `GET /intel/findings/{id}` | as above (403 otherwise) | `Finding` + `assessment` (ML) or `ocr` (OCR job); `originalExplanation` when a newer assessment refreshed it |
| `PATCH /intel/findings/{id} {reviewStatus, note}` | regulator | updated `Finding`; `reviewStatus` = `open` / `acknowledged` / `reviewed_no_action` / `escalated_for_stage10`; the history is appended, never overwritten |
| `GET /intel/assessments?entity&kind&limit` | regulator: all; organisations: own (`organizationIds`) | `{items: Assessment[]}` (newest first) |
| `GET /intel/assessments/{id}` | as above | `Assessment` |
| `POST /intel/assessments/reassess {kind, entityId}` | regulator | `Assessment` (`replayed: true` when the same observation was already assessed with the same model and explanation version); `kind` = `shipment` / `order` / `pharmacy_week` |
| `GET /intel/graph?scope=operational\|research` | regulator | `{scope, ruleVersion, computedAt, counts{nodes, authorizedEdges, observedEdges, transfers, weaklyConnectedComponents, nonTrivialStronglyConnected}, betweennessMethod, metrics{orgId: {type, name, inDegree, outDegree, unitsIn, unitsOut, transfersIn, transfersOut, degreeCentrality, betweenness, authorizedPartners}}, weaklyConnected[{members}], stronglyConnected[{members}], findings[], notes[], edges[{from, to, transfers, units, authorized, returns, refs[]}], authorized[{from, to}], [label]}` |
| `POST /intel/graph/recompute` | regulator | the operational graph, freshly computed and cached in `analytics_snapshots/graph` |
| `GET /intel/ocr?documentId&state&limit` | regulator: all; owner organisation / driver: own documents | `{items: OcrJob[]}` (newest first) |
| `GET /intel/ocr/{jobId}` | owner or regulator (403 otherwise) | `OcrJob` |
| `POST /intel/ocr/{documentId}/retry` | owner or regulator | `{jobId, state: "queued"}`; re-processes the **same** file version, and the job ID does not change |
| `GET /intel/compliance` | regulator | `{items: [latest per organisation: id, organizationId, role, assessedAt, overallScore, band, reliability, evidenceCoverage, priorityReview, priorityFlags, policyVersion]}` |
| `GET /intel/compliance/{orgId}` | the organisation itself or the regulator | latest `ComplianceAssessment` (computed now if none exists) |
| `POST /intel/compliance/{orgId}/assess` | the organisation itself or the regulator | a new `ComplianceAssessment` |
| `GET /intel/compliance/{orgId}/history?limit` | the organisation itself or the regulator | `{items: ComplianceAssessment[]}` |

**`Finding`**: `id (FND-…, deterministic from dedupeKey), kind, dedupeKey, title, explanation, organizationIds[],
entityType, entityId, refs[], version (model / rule / policy version), severity, severityRationale,
reviewStatus, reviewHistory[{status, note, by, at}], assessedAt, evidence{…}, [latestEvidence,
latestExplanation, updatedAt], alertId, automaticAction: "none (human review only)"`.

**`Assessment`** (`ml_assessments`, ID `kind__entity__model__explainVersion__featureHash`): `kind, entityType,
entityId, status (assessed / insufficient_data / no_active_model), message, modelVersion, featureVersion,
explanationVersion, assessedAt, features{name: value|null}, evidenceCoverage, score, threshold, decision
(review_recommended / within_normal_range), explanation[{feature, definition, unit, value, missing,
trainingMedian, referenceLow, referenceHigh, outsideReference, sensitivity}], explanationMethod, reasons[],
ruleFlags[], organizationIds[], driverIds[], refs[], notes[], trigger, evidenceCategory`.
`insufficient_data` carries `message = "Insufficient data for reliable assessment."` and `score = null`.

**`OcrJob`** (`ocr_assessments`, ID `doc__v<version>__<sha12>__<config>`): `documentId, documentVersion,
fileSha256, ownerId, typeCode, configVersion, state (waiting / processing / completed / failed /
retry_required), attempts, createdAt, startedAt, completedAt, engine, preprocessingProfile, pages, steps[],
quality[], meanConfidence, seconds, textExcerpt, fields{name: {raw, normalized, confidence, method}},
assessment{outcome, label, reviewRequired, reasons[], comparisons[{field, extracted, expected, source,
matches}], registryEntryId, ruleVersion, officialVerification: false, disclaimer}, error, message`.

**`ComplianceAssessment`**: `id, organizationId, role, policyVersion, assessedAt, periodDays, components[{component,
label, weight, weightUsed, status, score, evidence, deductions[{points, reason, refs[], capped?}], notes[],
inputs{…}}], overallScore (null when coverage < 0.6), band, reliability, evidenceCoverage,
priorityFlags[{flag, text, refs[]}], priorityReview, weightsNote, disclaimer`.

New alert categories (deduplicated, regulator notified): `ml_anomaly`, `graph_flow`, `ocr_registry`,
`compliance_warning`. Their alerts carry `findingId`, `evidenceType` and `aiGenerated` (true only for
`ml_anomaly`).
New Firestore collections: `ml_assessments`, `surveillance_findings`, `ocr_assessments`,
`compliance_assessments`, `analytics_snapshots` (`graph`, `integrity`). New field:
`iot_devices/{id}.sensorSummary` (written by the simulator).
Hooks (after the commit, never inside the business transaction): order created → order assessment;
first receipt of a truck shipment → shipment assessment + graph recompute; dispensing → pharmacy-week
assessment; document upload or replacement → OCR job; "verify everything" → integrity snapshot.

## 17. Stage 10 contracts – regulatory surveillance centre, India map, triage, investigations

All under `/api/v1`, tag "S. regulatory surveillance" (`backend/app/stage10_api.py`). Roles come from the
server-side account. **Regulator only**, except the clarification inbox (§17.5). Every write needs a
`clientRequestId` (idempotent: a repeated request returns the first result) and runs in one Firestore
transaction with its audit event. Mock mode in Flutter calls none of these endpoints and shows "Needs the local
server". Rules: `GEOGRAPHIC_SURVEILLANCE_SPEC.md`, `ALERT_TRIAGE_RULES.md`, `REGULATORY_INVESTIGATION_RULES.md`,
`REGULATORY_INTERVENTION_POLICY.md`, `ASSESSMENT_JOB_ARCHITECTURE.md`.

### 17.1 Surveillance centre and India map

| Method + path | Returns |
|---|---|
| `GET /surveillance/summary` | `{cards[{key, label, value, link}], computedAt, dataLoadedAt, jobs{pending, processing, retry, failed, completed}, coverage{limitPerCollection, truncated}, label}`. Card keys: `registeredOrganizations, activeShipments, activeTrucks, openOperationalAlerts, mlFindings, ocrMismatches, graphFindings, integrityDiscrepancies, priorityReviewOrganizations, openCases, casesAwaitingResponse, resolvedCases, heldCartons, unresolvedDiscrepancies` |
| `GET /surveillance/regions` (any signed-in user) | `{scheme: "psc-1", regions[{code, name, kind: state\|ut}], unassigned: "UNASSIGNED", layers{key: label}, researchLayers{…}, periods[]}` |
| `GET /surveillance/map?mode=operational&layer&period` | `{mode, layer, layerLabel, period, periodDays, denominator (organizations\|shipments), states[{code, name, kind, observedOrganizations, observedShipments, heldCartons, openIntegrityDiscrepancies, count, openCount, denominator, rate, class, roles}], national{distinctRecords, distinctOpen, stateAttributions, note}, thresholds{…}, computedAt, dataLoadedAt, coverage{…}, label}`. Layers: `findings, ml, integrity, documents, transport, compliance, cases_open, cases_resolved`; periods `7d, 30d, 90d, all`. `class` = `no_records`, `observed_zero`, `insufficient_evidence`, `low`, `moderate`, `high` |
| `GET /surveillance/map?mode=research&layer&dataset` | `{mode, available, dataset, layer (ml\|scenarios\|rules), layerLabel, models{…}, states[{…, observations, ratePer100Observations, class, byKind}], national, stateMapping, label, denominator, thresholds}`; computed from the isolated synthetic dataset files, cached in `exports/research_geo/` |
| `GET /surveillance/states/{code}?period&page&size` | `{code, name, period, organizations[{id, name, type, city, compliance{…}}], observedShipments, shipments[{id, status, leg, roles}], openAlerts, findingsByCategory{…}, complianceDistribution{…}, priorityReviewOrganizations, openInvestigations[{id, title, status, priority}], recentActivity{items, page, size, total}, heldCartons, coverage, computedAt, privacy}`; unknown code → 404 `not_found`; `UNASSIGNED` allowed |

### 17.2 Triage

| Method + path | Body / returns |
|---|---|
| `GET /triage?q&source&type&severity&status&org&state&shipment&assignee&case&overdue&period&sort&page&size` | `{items[TriageItem], page, size, total, correlatedIncidentGroups, facets{evidenceType, triageStatus, severity}, computedAt}` |
| `POST /triage/action` | `{clientRequestId, source: alert\|finding, id, action, reason?, text?, assigneeUid?, days?}`; `action` = `acknowledge, start_review, no_action (reason required), resolve (reason required), reopen (reason), assign, note, set_deadline (1–60 days, reason)` → `{id, triageStatus, triage}` (`note` → `{id, triageStatus}`); `no_action` / `resolve` on a record of an active case → 409 `linked_to_active_case` |
| `GET /triage/{source}/{id}/history` | `{items[review_events]}` |
| `GET /triage/escalated` | `{items}`: Stage 9 findings with `reviewStatus = escalated_for_stage10` and no case yet |
| `GET /regulators` | `{items[{uid, label}]}` (reviewer choices) |

**`TriageItem`**: `source, id, evidenceType, evidenceLabel, title, severity, triageStatus, sourceStatus,
organizationIds, stateCodes, shipmentId, entityType, entityId, raisedAt, assignee, deadlineAt, overdue, caseIds,
refs, aiGenerated, correlationGroup, linkedRecords`. Text is scrubbed (no patient, prescription, referral or
identity-check identifiers).

### 17.3 Investigations

| Method + path | Body / returns |
|---|---|
| `GET /investigations?status&q` | `{items[Case + overdue], total}`; status `all, active, resolved` or one lifecycle state |
| `POST /investigations` (201) | `{clientRequestId, title, summary?, priority, alertIds[], findingIds[], evidence[{type, id}], assigneeUid?, origin?}` → `{case, existing}`; `existing: true` when a linked record is already in an active case |
| `GET /investigations/{id}` | `{case, events[], evidence[], clarifications[], decisions[], shipments[], cartons[], ledgerEvents[], integrityVerification, compliance[], audit[], openCargoObligations[], labels{policy, note}}` |
| `POST /investigations/{id}/evidence` | `{clientRequestId, type, id, reason?}`; type = `alert, finding, ml_assessment, ocr_assessment, compliance_assessment, ledger_event, shipment, package, document` |
| `POST /investigations/{id}/notes` | `{clientRequestId, text}` (regulator-only visibility) |
| `POST /investigations/{id}/assign` | `{clientRequestId, assigneeUid}` |
| `POST /investigations/{id}/transition` | `{clientRequestId, status, reason, outcome?}`; illegal move → 409; `resolved` needs `outcome` |
| `POST /investigations/{id}/clarifications` (201) | `{clientRequestId, recipientType: organization\|driver, recipientId, question, refs[], dueDays 1–30}` |
| `POST /investigations/{id}/decisions` (201) | `{clientRequestId, type, reason (≥ 10), confirm: true, packageIds[], shipmentId?, targetOrgId?, communicate, message?}`; without `confirm` → 400 `confirmation_required` |

**Case**: see `REGULATORY_INVESTIGATION_RULES.md` §1. **Evidence**: `id, caseId, type, refId, reason, capturedAt,
capturedBy, version, snapshot, sourceFingerprint, currentStatus (current\|superseded\|unavailable),
newerAssessmentId, assessment, ocr`. **Event**: `id, caseId, kind, text, refs, visibility (regulator\|shared),
by, byLabel, at`. **Decision**: `id (RDC-…), caseId, type, label, reason, message, packageIds, shipmentId,
targetOrgId, by, at, official: false, policy, ledgerEventIds, communicatedTo, effects`.

### 17.4 Reports

`GET /reports/{kind}?format=json|csv|pdf&period&caseId`; kinds `state_summary, alerts_findings, compliance,
investigations, investigation_timeline (caseId), quality_holds, blockchain_integrity`. JSON: `{kind, title,
period, caseId, generatedAt, label ("… NOT an official CDSCO report …"), sources[], limitations[], coverage,
columns[], rows[], rowCount}`. CSV and PDF carry the same label, sources and limitations.

### 17.5 Clarification inbox (organisations and drivers)

| Method + path | Who | Returns |
|---|---|---|
| `GET /clarifications/mine` | any organisation user or driver | `{requests[{id, caseId, recipientType, recipientId, question, refs, requestedAt, dueAt, status, respondedAt, responses[], reviews[shared only], overdue}], decisions[decisions communicated to me]}` |
| `GET /clarifications/{id}` | recipient or regulator (403 otherwise) | the request (no regulator-only remarks for the recipient) |
| `POST /clarifications/{id}/respond` | recipient | `{clientRequestId, text, documentIds[] (own documents only; SHA-256 recorded)}` |
| `POST /clarifications/{id}/review` | regulator | `{clientRequestId, outcome: accepted\|further_information_requested\|withdrawn, remarks, shareRemarks, dueDays?}` |

### 17.6 Durable assessment jobs

| Method + path | Returns |
|---|---|
| `GET /assessment-jobs?state` | `{items[Job], counts{pending, processing, retry, failed, completed}, workerRunning, stats{processed, failed, retried, recovered, lastScanAt}}` |
| `POST /assessment-jobs/{id}/retry` | `{id, state: "pending"}` (only `failed` or `retry` jobs) |

Job fields: `ASSESSMENT_JOB_ARCHITECTURE.md` §3.

### 17.7 Changed Stage 1–9 contracts

* `Package` adds `holdCaseId` and `qualityReviewFlag`; regulator holds use `holdKind = regulatory_review`.
  Hold-decision history entries made from a case carry `caseId`.
* Orders and dispatch / allocation shipments carry `supplyAuthorization{linkId, sellerOrgId, buyerOrgId, basis:
  "active_supply_link_at_operation", checkedAt, version: "auth-1"}` (or `null` when no active link existed),
  recorded inside the creating transaction.
* Order assessments add `shortWindowContext` (orders_1h, orders_24h, orders_7d, min_gap_hours, units_24h_rel,
  normal_weekly_orders), `shortWindowNote`, and – when the tuned burst rule matches – an informational entry in
  `ruleFlags`. Neither creates a finding by itself.
* `GET /intel/graph` uses rule version `graph-rules-1.1`. An edge to a pair without an active link today is
  reported as a note `authorized_at_time` (every transfer recorded its authorising link) or
  `historical_authorization_unknown` (the link exists but is inactive, and older transfers recorded nothing), and
  only otherwise as the finding `unauthorized_transfer`.

## 18. Stage 11 contracts – administration, reconciliation, compliance 1.1

Tag "T. administration and reconciliation" (`backend/app/stage11_api.py`), 18 new paths (151 in total). Active
accounts only (pending / suspended → 403); roles and organisations from the server-side account; every write needs a
`clientRequestId` and is idempotent. Rules: `ORGANIZATION_ADMINISTRATION_SPEC.md`, `PRODUCT_CATALOGUE_RULES.md`,
`SUPPLY_LINK_AUTHORIZATION_RULES.md`, `INVENTORY_RECONCILIATION_POLICY.md`, `COMPLIANCE_POLICY_1_1.md`.

| Method + path | Who | Body / returns |
|---|---|---|
| `GET /setup/checklist` | any active user | `{role, items[{key, label, done, route, hint}], done, total, complete, next}` |
| `GET /catalogue/products?status&q` | manufacturer (own) / regulator (all) | `{items[Product + status, productCode, unitsPerCarton, specVersion, batchCount, legacy], storageProfiles[], forms[], eligibility}` |
| `GET /catalogue/products/{id}` | owner / regulator | Product + `versions[]`, `history[]`, `batches[{id, batchNumber, status, specVersion, totalUnits, cartonCount}]` |
| `POST /catalogue/products` (201) | manufacturer | `{productCode, name, strength, form, category, unitsPerCarton, storageProfileId, shelfLifeDays, prescriptionRequired}` → draft product, spec v1; `duplicate_product_code` 409 |
| `PATCH /catalogue/products/{id}` | owner | changed spec fields + `reason` → new immutable version; `product_retired`, `no_change` |
| `POST /catalogue/products/{id}/status` | owner | `{status: active\|retired, reason}`; activation needs the manufacturing eligibility (`not_eligible`) |
| `GET /facilities/mine` | organisation users | `{items[Facility + status, coldStorage], states[36]}` |
| `PATCH /facilities/{id}` | own organisation | `{name?, city?, stateCode?, capacityCartons?, coldStorage?, status?}` → `{facility}` |
| `PATCH /trucks/me` | driver | `{vehicleType?, registrationNo?, capacityCartons?, refrigerated?}`; `truck_busy` 409 during an active job |
| `GET /supply-links` | organisation (own) / regulator (all) | `{links[{id, sellerOrgId, buyerOrgId, active, version, agreedAt, authorizedAt, effectiveAt, deactivatedAt, deactivationReason, history[], seller, buyer}], requests[SLR], allowedPartnerTypes, policy}` |
| `GET /supply-links/candidates?type` | organisation | `{items[{id, name, type, stateCode, city}]}` – active organisations of an allowed partner type |
| `POST /supply-links/requests` (201) | organisation | `{counterpartyOrgId, note?}`; `invalid_role_pair`, `duplicate_link`, `duplicate_request` |
| `POST /supply-links/requests/{id}/respond` | counterparty | `{decision: accept\|decline, note}` |
| `POST /supply-links/requests/{id}/withdraw` | requester | – |
| `POST /supply-links/requests/{id}/authorize` | regulator | `{decision: authorize\|reject, reason}`; `counterparty_agreement_required` |
| `POST /supply-links/{linkId}/deactivate` | either organisation / regulator | `{reason}` → `{link, openOrdersKept[]}` |
| `GET /registry?q` · `POST /registry` · `PATCH /registry/{id}` | regulator | synthetic entries `{id, referenceNumber, typeCode, registryName, holderName, holderReference, issuedAt, expiresAt, registryStatus, revision, history[]}` (never `groundTruth` / `expectedOutcome`) |
| `GET /registry/{id}/sample-document?format=pdf\|png` | regulator | watermarked fictional sample file |
| `GET /compliance/{orgId}/compare` | regulator / the organisation | `{policies, latest{policy: assessment}, differences[], history[], classifications{}}` |

Changed existing contracts:
* `POST /investigations/{id}/decisions` – new `type: record_permanent_loss` with `shipmentId`, `packageIds`,
  optional `clarificationUnavailableReason`; the response adds `reconciliation{shipmentId, writtenOffPackageIds,
  writtenOffUnits, obligationsLeft, shipmentStatus, journeyCompleted, truckReleased, orderStatus,
  clarificationBasis}` and `realtimeSync`. Errors: `clarification_required`, `already_written_off`,
  `already_received`, `not_outstanding`, `custody_mismatch`, `not_eligible`.
* `POST /triage/action` – new `action: classify` with `classification`, `reason`, optional `duplicateOf`.
* `POST /intel/compliance/{org}/assess?policy=1.0|1.1` – default 1.1; 1.0 regulator only. Assessments add
  `reviewAdjustments`, `previousAssessmentId`, `differencesFromPrevious`, `trigger`.
* `GET /reports/inventory_reconciliation` – new report kind.
* `GET /ledger/status` adds `reconciliation{contract, contractAddress, deployBlock, deployTxHash, eventCount,
  identityOk}`; ledger events add `contract` (`ledger` / `reconciliation`) and `tx.contract`, `tx.contractName`.
* Records: Package `writtenOffUnits`, `writtenOffAt`, `lossDisposition`; Shipment `writtenOffPackageIds`,
  `lossCaseId`, status `received_with_loss`; Order status `completed_with_loss`, `lossUnits`; Order item
  `writtenOffUnits`; Batch `productSpec`; Product `status`, `productCode`, `unitsPerCarton`, `specVersion`.
* Delivery scans: outcome `loss_disposition_exists`; receipt of a closed shipment: `already_resolved`.
