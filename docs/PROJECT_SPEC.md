# PharmaSentinel AI — Project specification (text summary)

Source of truth: `PharmaSentinel_AI_Master_Blueprint_V2.docx` (V2.0, six-role
architecture, 28 Nov 2026). This file is a faithful, text-readable summary for
developers and AI coding agents. If this summary and the blueprint disagree,
**the blueprint wins**. V2.0 supersedes the earlier four-role brief.

## 1. Purpose and baseline

* Title: *AI Integrated Surveillance Framework for Ensuring Integrity and Traceability in High-Risk Drug Distribution*. Brand: **PharmaSentinel AI — Track. Verify. Protect.**
* Academic prototype: VIT Pune, CSE (Data Science), AY 2026–27, Sem 5, Group TY-C16.
* One responsive Flutter codebase, six roles, mock-first development.
* Excluded now: physical hardware, real patient/biometric data, live government integration, production claims.

## 2. Requirements (blueprint §02)

| ID | Status | Requirement |
|---|---|---|
| R01 | Required | Six independent roles: manufacturer, warehouse, driver, distributor, pharmacy, CDSCO regulator. **Patient is a record, not an account.** |
| R02 | Required | GMP / licence upload, OCR extraction, verification against fictional registries; uncertain matches go to review. |
| R03 | Required | Batch / package IDs, QR/barcode verification; dispatch, receipt, inventory, traceability, event history. |
| R04 | Required | Warehouse→distributor and distributor→pharmacy requests, capacity-based driver assignment, pickup scanning, receipt. |
| R05 | Required | Driver-controlled shared truck simulation (play/pause/resume, turn, speed, fast-forward); live observer dashboards. |
| R06 | Required | Simulated storage/transport telemetry, route deviation, expiry, pending dispatch and operational alerts. |
| R07 | Required | Synthetic patient/referral/prescription, mock fingerprint confirmation, dispensing quantity and dosage as prescribed. |
| R08 | Required | Isolation Forest, NetworkX, actual local-test blockchain, compliance scores, regulator alert feed / heatmap / investigations. |
| R09 | Required | Synthetic training/evaluation/seed data; no hardware or real government connections. |
| R10 | Proposed | FEFO, server-committed FIFO, partial receipt, role-scoped visibility, demo reset, explicit exception handling. |

**Open decisions (do not decide in Stage 1):** blockchain platform (Hyperledger Fabric vs Ganache/Ethereum), compliance formula, alert thresholds, exact legal rules, map boundary source, cloud billing, production deployment.

## 3. System journey (§03)

Purchase requests travel **upstream**; medicine moves **downstream**; the regulator observes everything.

1. Manufacturer verifies GMP/licence, creates product and batch (unique batch/package IDs).
2. Manufacturer dispatches → warehouse scans and confirms (simple dispatch/receipt leg, **no driver allocation**).
3. Distributor requests stock → warehouse approves and reserves → transport request; eligible drivers notified.
4. Driver accepts, scans assigned packages, submits pickup → one truck shipment starts; shared GPS active.
5. Driver operates the simulation; distributor observes live.
6. Distributor scans and confirms receipt → inventory credited, custody handover, tracking ends.
7. Pharmacy requests from distributor → same allocation/pickup flow (second journey).
8. Pharmacy receives and verifies packages.
9. Pharmacy validates mock patient, referral, prescription and quantity → dispensing reduces stock; patient data stays off ledger.
10. Regulator observes continuously and investigates exceptions.

**Single source of truth:** one shared transaction/journey record read by all authorised actors — never duplicate histories per role. **Ownership ≠ physical custody** (driver pickup changes custody, not ownership).

## 4. Roles and screens (§04–§11)

Common routes: `/` splash, `/welcome`, `/login`, `/register`, `/account-status`, `/forgot-password`, `/profile`, `/settings`, `/notifications`, `/forbidden`, `/not-found`.

| Role | Route prefix | Primary navigation (§13) | Sections |
|---|---|---|---|
| Manufacturer | `/manufacturer` | Home, Batches, Transport, Alerts, More | dashboard, documents, products, batches, batches/new, batches/:id, warehouses, transport, distributors, tracking/:id, alerts, history |
| Warehouse | `/warehouse` | Home, Incoming, Inventory, Requests, More | dashboard, incoming, incoming/:id/receive, inventory, sensors, orders, orders/:id, transport, shipments, tracking/:id, history, documents, alerts |
| Driver | `/driver` | Home, Requests, Pickup/Simulation, History, More | dashboard, profile, truck, requests, requests/:id, assignments, assignments/:id/pickup, journeys/:id, journeys/:id/detail, history |
| Distributor | `/distributor` | Home, Orders, Shipments, Inventory, More | dashboard, documents, catalogue, orders/new, orders, incoming, incoming/:id/receive, inventory, sales, transport, shipments, tracking/:id, history, alerts |
| Pharmacy | `/pharmacy` | Home, Orders, Verify/Dispense, Inventory, More | dashboard, documents, catalogue, orders/new, orders, incoming, incoming/:id/receive, tracking/:id, inventory, patients, prescriptions, identity, dispense, history, alerts |
| Regulator | `/regulator` | Home, Alerts, Heatmap, Monitor, More | dashboard, alerts, heatmap, organizations, documents, batches, transport, sensors, anomalies, network, compliance, ledger, investigations, audit, reports |

Key business rules:
* **Registration:** regulator is never publicly assignable (pre-seeded only). Role-specific fields per §04.
* **Manufacturer:** quantity > 0; expiry after production; package quantities sum to batch quantity; dispatch reserves stock; never expose other manufacturers' data.
* **Warehouse:** receive only expected packages; reject duplicates/unexpected codes; a confirmed receipt increases inventory **once**; **FEFO** (earliest expiry among eligible, unexpired, non-held stock); reserve before broadcasting; never dispatch expired/held/already-allocated packages.
* **Driver / FIFO allocation (§07):** broadcast to eligible, verified, available drivers with a compatible truck. First committed acceptance gets `min(truck capacity, remaining packages)`, allocated atomically. Example: 100 cartons, 20-carton trucks → 5 allocations, the 6th sees *closed*. **One active allocation per truck/driver.** Capacity is in standardized **cartons** — do not confuse batches, units and cartons.
* **Simulation (§08):** submit pickup (all packages matched) → tracking active, no movement; play/pause/turn/speed/fast-forward (clock multiplier ≠ vehicle speed); arrival → *awaiting receipt*; receiver confirms → tracking off, truck freed; dispute/connection loss → preserve state, never falsely complete. Only the assigned driver controls; observers are read-only.
* **Distributor:** each accepted order can produce several truck shipments; an order is complete only when all agreed packages are accounted for; reuse the same allocator, scanner and simulation for both legs.
* **Pharmacy:** fictional patients/prescribers only; referral ID never replaces a prescription; quantity ≤ remaining authorised amount and available units; dosage as prescribed (system never prescribes); identity confirmation is simulated, no biometrics; patient data off-ledger and out of supply-chain views.
* **Regulator:** fictional portal, no government connectivity; all relevant events appear in the feed; routine transactions need no approval; heatmap shows counts **and** normalised rates with denominator/period; states with no activity show *no data*, not zero risk; flags are not proof of misconduct; no real enforcement.

## 5. Intelligence and integrity (§12)

* **Isolation Forest** (scikit-learn) on synthetic history; features available at prediction time only; store score, model version, flag, review status; time-aware split; precision/recall/F1/FP analysis; planted labels never used as features.
* **NetworkX**: nodes = organisations, edges = real generated transactions.
* **OCR**: Tesseract on visibly watermarked fictional documents; match against synthetic registry; low confidence → review.
* **QR**: encodes opaque batch/package ID only (no secrets/personal data); supports traceability, not physical authenticity proof.
* **Blockchain**: actual local test ledger; Firebase stores references and pending/failed/confirmed state. **Never fabricate transaction hashes.**
* **Compliance**: rule checks (certificate validity, unsent/expired stock, storage/route deviation, delay, scan mismatch, invalid QR, prescription discrepancy, AI/network flag, ledger inconsistency). Illustrative weights GMP 25 %, licence 20 %, storage 20 %, shipment 20 %, record integrity 15 %; critical violations independent of score; no legal compliance claim.

## 6. Canonical state vocabulary (§14, draft)

| Entity | States |
|---|---|
| Account | pending, active, suspended |
| Document | submitted, processing, under_review, verified, rejected, expired |
| Order | pending, accepted, partially_allocated, allocated, in_transit, partially_received, completed, rejected, cancelled |
| Transport request | open, partially_allocated, filled, cancelled |
| Shipment | assigned, pickup_pending, in_transit, awaiting_receipt, partially_received, received, disputed, cancelled |
| Journey | ready, moving, paused, arrived, completed, disputed |
| Inventory (quantity buckets) | available, reserved, in_transit, held, expired, dispensed |
| Alert | open, acknowledged, investigating, resolved, reopened |
| Ledger | not_integrated, pending, confirmed, failed |

Status transitions must be validated, not freely editable. Cancellation after pickup and disputed partial receipts need explicit review.

## 7. Access control (§14)

Scope everything to own organisation or explicitly linked shipments. Observers of a shipment: linked manufacturer, supplier, driver, receiver and regulator (read-only except assigned driver control). Patient/prescription/dispensing: pharmacy own records; regulator restricted review only; others none. Investigate/hold/release: regulator only, with reason and audit event.

## 8. UI/UX tokens (§13)

Navy `#102D4F`, teal `#0D9488`, slate background `#F1F5F9`, white, text `#334155`; semantic blue `#2563EB`, green `#16A34A`, amber `#D97706`, red `#DC2626`. Material 3, system sans-serif, body 14–16 px, 48 px touch targets. Breakpoints: < 600 mobile (bottom nav + More), 600–1023 rail, ≥ 1024 desktop sidebar. One main action per screen, inline errors, no dead buttons, status = text + colour. All Stage 1 charts/KPIs labelled demo and derived from mock records.

## 9. Target technology (§12)

Flutter/Dart, Material 3, Riverpod, GoRouter; later Dio, file_picker, qr_flutter, mobile_scanner, fl_chart, flutter_map. Python 3.10+, FastAPI, Firebase Admin SDK, Faker, Pandas, NumPy, Tesseract, scikit-learn, NetworkX, optional spaCy, Python qrcode. No hardware.

## 10. Roadmap (§23)

1. Stage 1 – frontend foundation *(done)*.
2. Operational frontend vertical slices and exact DTOs *(done – see §11)*.
3. **Firebase/FastAPI foundation and synthetic seed generator** *(done, local emulators only – see §12)*.
4. **Document management, account approval, document review and QR labels** *(done, local only – see §13)*.
5. **Driver pickup: QR scan manifests, custody transfer, journey initialisation** *(done, local only – see §14)*.
6. **Shared truck/sensor simulation, live synchronisation, virtual IoT sensors, surveillance alerts** *(done, local only – see §15)*.
7. **Distribution completion: receipt, second leg, synthetic patients, prescriptions, simulated identity, dispensing** *(done, local only – see §16)*.
8. Local-test blockchain and reconciliation.
9. Isolation Forest, OCR, NetworkX and compliance.
10. Regulator heatmap, alerts/investigation.
11. End-to-end/security/concurrency tests, research metrics, submission deliverables.

Integrate and test each slice; do not wait until all UI is built. Do not start a stage automatically.

## 11. Stage 2 decisions (implemented on mock data)

Where the blueprint leaves a rule open, Stage 2 chose the following
documented behaviour. Exact contracts: `DATA_API_CONTRACTS.md` §7.

* **Demo eligibility policy (`demo_policy_v1`)** – until OCR verification exists (Stage 9), a manufacturer may create batches and a driver may accept work when the relevant documents are *on file and not rejected or expired*. The UI labels this as demo-only; nothing is ever marked verified.
* **Units vs cartons** – orders are in medicine units; cartons are never split in transport. A purchase request must equal a whole-carton total in FEFO order; the screen offers the nearest lower and higher totals. Nothing is rounded silently.
* **Strict FEFO** – eligible cartons (at the seller, available, sealed, unexpired, not reserved or allocated) are ranked by expiry, batch ID, carton ID. Whole cartons are taken while they fit; the walk stops at the first carton that would exceed the request. Result: full, partial (needs explicit confirmation; buyer told the approved amount; no back-order) or none (reject with reason).
* **Reservation before broadcast** – accepting an order reserves the cartons and opens a transport request offering exactly those cartons.
* **FIFO allocation** – `min(truck capacity, remaining cartons)` to each accepting driver in arrival order; one open job per driver and truck; cold-chain loads need a refrigerated truck; the request closes at zero; repeats with the same request ID are idempotent.
* **Ownership vs custody** – dispatch moves custody only; confirmed warehouse receipt moves custody and ownership; driver acceptance changes neither.
* **Partial receipt** – needs explicit confirmation; missing cartons stay *in transit*; a `scan_mismatch` alert goes to the manufacturer, the warehouse and the regulator.
* **Derived values** – inventory and batch status are derived from carton custody, never stored separately.
* **Supply links** – who may order from whom and which warehouses a manufacturer may dispatch to are explicit records (`supply_links`).

## 12. Stage 3 decisions (local Firebase emulators + FastAPI)

Details: `STAGE_3_HANDOFF.md`, `API_SETUP.md`, `DATABASE_SCHEMA.md`, `FIREBASE_SETUP.md`.

* **Local only** – Firebase Local Emulator Suite (Auth, Firestore, Realtime Database, Storage, UI) with the emulator-only project ID `demo-pharmasentinel-ai`; FastAPI on `127.0.0.1:8000/api/v1`. The backend refuses non-`demo-` projects, non-local hosts, service-account keys and any non-development mode.
* **Two app modes** – *Mock mode* (default; the unchanged Stage 1/2 offline prototype) and *Emulator/API mode* (`--dart-define=APP_MODE=api`). Each is labelled in the UI. No silent fallback from API to mock data.
* **The API is the only door** – Firestore / RTDB / Storage security rules deny all direct client access; FastAPI verifies the Firebase ID token, derives the actor from the server-side `users` profile and enforces role and organisation/driver scoping in every endpoint (the Admin SDK bypasses rules).
* **Same rules, real transactions** – the Stage 2 business rules were ported line by line to Python (`backend/app/operations.py`, `domain.py`) and run inside one Firestore transaction per operation, with persistent idempotency (`idempotency_keys`), transactional ID counters and batch-number keys, and jittered retry on contention. Verified with real parallel requests (100 cartons, six 20-carton trucks → exactly 5 × 20 + 1 refusal).
* **Authentication** – Firebase Auth emulator (Identity Toolkit REST from Flutter; tokens verified by the Admin SDK with revocation check). Registration creates *pending* profiles; regulator is never self-assignable; a login without a profile has no privileges. The refresh token is kept in browser storage so a reload keeps the session.
* **Synthetic data** – a deterministic Python generator reproduces the Stage 2 Dart seed exactly (proved against a JSON export of the Dart seed) plus a larger deterministic test mode; a validator checks IDs, relationships, carton conservation, custody, capacity, allocation overlap, reservations, inventory, ledger fields and login↔profile mapping. The database is seeded only when empty; resets are explicit local scripts.
* **Shared data refresh** – API mode re-fetches every 10 s while signed in, after every action and on demand (refresh button). This is periodic polling, not live push; live journeys/telemetry streams remain Stage 6.
* **Additive contract changes only** – see `DATA_API_CONTRACTS.md` §10.

## 13. Stage 4 decisions (documents, onboarding, review, QR labels)

Details: `STAGE_4_HANDOFF.md`, `DATA_API_CONTRACTS.md` §11, `API_SETUP.md` §7, `FIREBASE_SETUP.md` §3/§6a.

* **No new status values.** Accounts keep `pending / active / suspended`; the
  review workflow is a separate `account_applications` record
  (`draft → submitted → approved | correction_requested | rejected`). Documents
  keep the blueprint status vocabulary; the human demo review is a separate
  `reviewDecision` (`accepted_for_demo`, `correction_requested`, `rejected`).
  "Accepted for demo" keeps status `under_review` because real verification
  (OCR + registry, Stage 9) is still outstanding – nothing is ever `verified`.
* **demo_policy_v1 kept**, with one documented addition: a version replaced by a
  newer upload no longer counts. Correction-requested documents have status
  `rejected`, so they no longer satisfy batch creation / driver eligibility.
* **Document types per role** are the academic prototype policy
  (`DATA_API_CONTRACTS.md` §11.2), not real legal requirements.
* **Onboarding never joins existing organisations:** the server creates the
  applicant's own organisation + facility (or driver + truck) and refuses
  duplicate registration references / truck numbers. Approval requires all
  required documents to be *accepted for demo*.
* **Files go through the API only** (Storage emulator, deny-all rules,
  server-made object names, content-based type checks, 10 MiB default limit,
  SHA-256 checked on download, explicit two-step upload with clean-up).
* **QR codes reuse the existing identifiers** (`qrId` = `QR-PKG-nnn`, batch
  `qrPayload` = batch ID); labels are deterministic PDFs. Decoded label codes
  are accepted by the unchanged warehouse receipt workflow.
* **Saving is verified** – a save that would lose any document file fails loudly
  and keeps the previous save.
* **Roadmap note:** the Stage 1 navigation tagged product catalogue editing and the
  manufacturer's warehouse overview as "Stage 4"; they were not part of the
  approved Stage 4 scope and are now labelled "a later stage (not scheduled yet)".

## 14. Stage 5 decisions (driver pickup)

Details: `STAGE_5_HANDOFF.md`, `DATA_API_CONTRACTS.md` §12.

* **Full pickup only.** Every carton of the allocation must be scanned and still
  collectable; partial departure, reassignment and replacement cartons are not
  part of Stage 5. Discrepancy reports raise alerts and notifications but
  release, reassign or complete nothing.
* **Scans never move custody.** Custody moves only in the confirmation
  transaction: cartons go from the source facility to the driver (`custodianType:
  driver`, state `in_transit`), ownership stays with the seller until receipt.
* **Pickup and receipt scans are separate** sessions (`pickup__{shipmentId}`) in
  the same collections; a receipt scan can never count as a pickup scan.
* **A batch QR is not a carton scan** (`batch_code` outcome).
* **One journey per shipment**, created in the same transaction (uniqueness key),
  `ready` and explicitly simulated; no GPS, no movement before Stage 6. Firestore
  is authoritative; the Realtime Database snapshot is written after the commit
  and can be repaired with `python -m seed sync-journeys`.
* **QR decoding is local** (pure-Dart ZXing port): camera frames and images are
  decoded in the browser, only the text is sent, no CDN or external decoding
  service, no video stored, no microphone.
* **Contention:** the transaction retry pause now scales with how long an attempt
  takes (fixes a livelock found with 8 parallel confirmations); repeats are
  answered by a fast pre-check, the transaction stays the authority.
* The pickup logic is leg-agnostic (shipment → allocation → source facility), so
  the Stage 7 distributor → pharmacy leg can reuse it.

## 15. Stage 6 decisions (live simulation)

Details: `STAGE_6_HANDOFF.md`, `SIMULATION_ARCHITECTURE.md`, `DATA_API_CONTRACTS.md` §13.

* **Server-authoritative engine.** One backend engine (lease-protected) owns
  every simulated journey; the driver sends commands, all other screens only
  read. Flutter animates between confirmed positions only.
* **Fictional road network** (4 × 6 junction grid with removed links and
  diagonals, facility nodes) – no real geography, maps, routing API or GPS.
  Routes are stored on the journey and stay the same after refresh or restart;
  Stage 7 can reuse them.
* **Speed vs. time:** vehicle speed 10–80 km/h; a separate time multiplier
  (1–20×) only speeds up simulated time.
* **Progress only counts the planned route.** Off-route driving freezes
  progress; 100 % only at the destination.
* **Live sync by 1 s polling through FastAPI** (Firebase rules unchanged).
  Measured, not claimed instantaneous.
* **Rule-based alerts** (no AI): route deviation (per episode), delay, storage
  excursion (3 readings), device offline (30 s), driver-reported issues; alerts
  record when the condition ended but are never auto-dismissed.
* **Virtual sensors** use the products' storage profiles (strictest limits for
  mixed loads), deterministic gradual readings, bounded history; synthetic
  scenarios are clearly labelled test controls.
* **Arrival is not receipt.** Arrival sets the journey `arrived` and the shipment
  `awaiting_receipt`; custody, ownership, inventory, allocation, truck and driver
  are unchanged until Stage 7.
* **Restart safety:** moving journeys come back paused; `stop-all.ps1` stops
  the backend before the verified save.
* **Legacy seeded journeys are not reinterpreted** (shown as illustrative
  snapshots).

## 16. Stage 7 decisions (distribution and dispensing)

Details: `STAGE_7_HANDOFF.md`, `DISTRIBUTION_AND_DISPENSING_RULES.md`, `DATA_API_CONTRACTS.md` §14.

* **One generic receipt** for both driver legs, gated by an *arrived* simulated journey with a
  recorded arrival; illustrative journeys never become deliveries.
* **Scanning never transfers anything**; one idempotent transaction transfers custody and
  ownership, completes allocation / journey, releases the truck (not the driver's own on-duty
  switch) and recalculates the order.
* **Partial receipt** keeps the missing cartons with the driver, keeps the truck busy and
  raises an alert; no automatic loss write-off (reconciliation is documented for Stage 10).
* **Simulated quality hold**: unresolved storage excursions on the truck sensor or reported
  damage hold the received cartons (counted, not usable) until a demo regulator decision;
  route deviation alone does not hold.
* **Second leg reuses everything** (purchase, FEFO, FIFO, pickup, simulation, receipt) with the
  existing distributor → pharmacy supply links.
* **Synthetic patients and prescriptions**, pharmacy-scoped, pseudonymous references for the
  regulator; the app never calculates or recommends doses.
* **Simulated fingerprint** = a flag-like, context-bound, single-use confirmation event.
* **Unit accounting**: one source carton per dispensing transaction, `initialUnits =
  remainingUnits + dispensedUnits`, opened cartons never travel again, exhausted cartons stay in
  history; non-personal `dispensingRef` prepared for the Stage 8 ledger.


## 17. Stage 8 decisions (blockchain evidence)

* **Target chain:** Hyperledger Besu 26.11.3, private permissioned QBFT network with four
  validators (chain ID 2026118), zero gas price, local only. Anvil (Foundry 1.10.1) only for fast
  isolated tests; the real Besu network is tested separately (`blockchain-test-besu.ps1`).
* **Contract:** `PharmaSentinelLedger` – append-only evidence, deterministic event IDs, global
  sequence, writer allowlist, no tokens / payments (`SMART_CONTRACT_SPEC.md`).
* **Trust model:** the backend is the only writer; users need no wallets. Four validators on one
  laptop demonstrate consensus mechanics, not independent organisations.
* **Outbox:** ledger events are written in the same Firestore transaction as the business change;
  a leased worker anchors them; recovery never duplicates evidence (`BLOCKCHAIN_INTEGRITY_RULES.md`).
* **Privacy:** no patient / prescription / referral / identity / account data on-chain or in a
  payload – excluded, not hashed.
* **Migration:** retrospective events (labelled) + one baseline checkpoint per carton; no invented
  history for records without operation times.
* **Verification:** evidence-backed reconstruction (owner, custody, units, holds, conservation,
  receipt sets) with honest statuses; pending is never tampering; nothing is modified automatically.
* Not in Stage 8: cloud Firebase, public deployment, Tailscale, OCR, ML, NetworkX, compliance
  scores, investigations, Android release, Git.
