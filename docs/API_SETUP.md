# API setup and reference (Stages 3–7 – FastAPI, local only)

* Base URL: **http://127.0.0.1:8000/api/v1** (bound to 127.0.0.1 only)
* Interactive docs: **http://127.0.0.1:8000/docs** (Swagger UI) and **/redoc**;
  machine-readable schema: `/openapi.json`
* Code: `backend/app/` – `main.py` (routes), `auth.py` (token → actor),
  `operations.py` (Stage 2 workflows in transactions), `reads.py` (portal
  views), `store.py` (Firestore transactions), `schemas.py` (Pydantic models),
  `domain.py` (FEFO / FIFO / batch rules), `config.py` (safety checks).

## 1. Install and run

```powershell
scripts\setup.ps1          # once: Python 3.13 venv + requirements, local Firebase CLI, flutter pub get
scripts\start-all.ps1      # emulators → seed (only if empty) → backend → Flutter (API mode)
scripts\stop-all.ps1       # save emulator data, stop services
```

Backend alone (emulators must run): `scripts\start-backend.ps1`. By hand:
copy `backend/.env.example` to `backend/.env`, then
`backend\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.

### Dependency versions (verified together, `backend/requirements.txt`)

Python 3.13.16 · FastAPI 0.165.0 · Starlette 1.10.0 · Uvicorn 0.54.0 ·
Pydantic 2.14.4 · firebase-admin 7.8.0 · google-cloud-firestore 2.34.1 ·
google-auth 2.63.1 · grpcio 1.85.4 · requests 2.34.2 · pytest 9.2.0 ·
pytest-asyncio 1.5.0 · httpx 0.28.1. Flutter side: Dio 5.11.1,
shared_preferences 2.5.6 (Flutter 3.47.7 / Dart 3.13.5).

### Settings (`backend/.env.example`)

`PHARMA_ENV=development` (only value accepted), `FIREBASE_PROJECT_ID=demo-pharmasentinel-ai`
(must start with `demo-`), the four `*_EMULATOR_HOST` values (must be local),
`API_HOST=127.0.0.1`, `API_PORT=8000`, `PHARMA_CLOCK=system|demo|fixed:<ISO>`,
`CORS_ORIGIN_REGEX` (localhost origins), `MAX_TRANSACTION_ATTEMPTS=60`.
Missing or unsafe values stop the backend with a message that says what to fix.

## 2. Authentication and authorisation

1. The Flutter app signs in against the **Auth emulator** (REST
   `accounts:signInWithPassword`) and receives a Firebase **ID token**.
2. Every API call sends `Authorization: Bearer <ID token>`.
3. FastAPI verifies the token with the Admin SDK (`check_revoked=True`, so a
   disabled login is refused even with an unexpired token) and loads
   `users/{uid}`. **Role, organisation, driver and truck always come from that
   server-side profile** – never from the request body (unknown body fields are
   rejected with `400 validation_failed`) and never from token claims.
4. Status gate: `profile_missing` (login without profile) and
   `account_pending` / `account_suspended` get **no data and no operations**.
   `GET /me` still answers for pending/suspended users so the app can show the
   account-status page.
5. Each endpoint enforces role + organisation/driver scoping itself
   (`operations.py`, `reads.py`). The Admin SDK bypasses Firestore rules, so
   this check is the security boundary; the rules deny all direct client access.
6. Registration: the app creates the Auth login (`accounts:signUp`), then
   `POST /users/register` creates a **pending** profile with no organisation.
   `regulator` is refused (`403 forbidden`); an existing profile → `409 conflict`.
   An interrupted registration (login without profile) is completed by
   registering again with the same email + password.
7. Emulator tokens are unsigned. That is acceptable only because the backend
   has no production mode: `PHARMA_ENV` must be `development` and the project
   must be a `demo-` project, so these tokens can never be accepted by a
   production deployment.

## 3. Error shape

Every error: `{"code", "message", "fieldErrors"?, "correlationId"}` (also in the
`X-Correlation-Id` header). HTTP status per code: 400 validation family, 401
`unauthenticated` / `token_expired` / `invalid_token`, 403 `forbidden` /
`unauthorized_supplier` / `unauthorized_destination` / `account_pending` /
`account_suspended` / `profile_missing`, 404 `not_found` / `product_not_found`,
422 eligibility codes, 409 every state conflict (incl. `idempotency_conflict`),
503 `service_unavailable` (emulator down) and `contention` (gave up after
repeated transaction aborts – nothing was written; retry with the same
`clientRequestId`). Unexpected errors → 500 `internal_error` with a correlation
ID (details only in the backend log).

## 4. Endpoint inventory

Public (no token): `GET /healthz`, `GET /api/v1/system/status` (project, server
time, clock, seed version, emulator hosts, refresh model),
`GET /api/v1/auth/demo-accounts` (demo identities for the sign-in picker – no passwords).

| Method + path | Who | Purpose / contract |
|---|---|---|
| `GET /me` · `PATCH /me` | any profile | own profile; update `displayName`, `phone` |
| `POST /users/register` | valid token, no profile | create a pending profile (never regulator) |
| `GET /reference-data` | active | organisations, facilities, products, storage profiles, drivers, trucks |
| `GET /dashboard` | active | role KPIs + chart (`DashboardSummary`) |
| `GET /alerts` · `PATCH /alerts/{id}` | scoped · regulator | list; validated status transition |
| `GET /audit` | scoped | activity / history |
| `GET /notifications` · `PATCH /notifications/{id}` · `POST /notifications/read-all` | own | list, mark read |
| `GET /batches` · `GET /batches/{id}` | manufacturer own, regulator | list; trace (`BatchTrace`) |
| `GET /batches/eligibility` · `POST /batches` | manufacturer | §7.1 demo_policy_v1; create batch |
| `GET /inventory` | own facilities, regulator | derived from cartons, FEFO order |
| `GET /orders?direction=purchases\|sales` | buyer / seller, regulator | `OrderView[]` |
| `POST /orders` · `GET /orders/{id}` | distributor · parties | §7.5 purchase request; one order |
| `GET /orders/{id}/reservation-plan` · `POST /orders/{id}/review` | seller warehouse | §7.6 FEFO plan; accept/reject |
| `GET /suppliers` · `GET /suppliers/{orgId}/quote?productId&units` | distributor | linked warehouses; whole-carton quote |
| `GET /shipments?scope=incoming\|outgoing\|ownProducts\|ownJourneys\|all` | scoped | `ShipmentView[]` |
| `GET /shipments/dispatch-options` · `POST /shipments/dispatch` | manufacturer | §7.2 |
| `GET /shipments/{id}/receipt` · `POST/DELETE /shipments/{id}/scans` · `POST /shipments/{id}/receipt` | destination warehouse (regulator read-only view) | §7.3–7.4 |
| `GET /transport-requests[?shape=records]` · `GET /transport-requests/{id}` | warehouse/distributor own, driver visible+own, regulator | board with allocations (+ driver eligibility) / plain records |
| `POST /transport-requests/{id}/accept` | driver | §7.7 FIFO allocation |
| `GET /drivers/me/work` · `PATCH /drivers/me/availability` | driver | truck, active job, manifest, eligibility; on/off duty |
| `GET /documents` · `GET /telemetry` · `GET /dispensing` · `GET /heatmap` · `GET /organizations` | scoped (heatmap: regulator) | portal reads (`/documents` gained filters in Stage 4) |
| **Stage 4** `GET /onboarding` · `PUT /onboarding/profile` · `POST /onboarding/submit` | own profile (changes: pending only) | account application (contract §11) |
| **Stage 4** `GET /documents/types` · `POST /documents` (multipart) · `POST /documents/{id}/replace` · `GET /documents/{id}` · `GET /documents/{id}/file` | owner (active or pending), regulator reads | upload, new version, detail with versions + history, the file itself |
| **Stage 4** `POST /documents/{id}/start-review` · `POST /documents/{id}/review` · `POST /documents/expiry-check` | regulator | demo review decision; on-demand expiry check |
| **Stage 4** `GET /account-applications` · `GET /account-applications/{uid}` · `POST /account-applications/{uid}/decision` | regulator | list / detail with approval blockers / approve, request correction, reject |
| **Stage 7** `/deliveries/{shipmentId}` (+ `/scans`, `/discrepancies`, `/confirm`) · `/journeys/{id}/sync-final` · `/quality-holds` (+ `/{packageId}/decision`) · `/patients` · `/prescriptions/check` · `/identity-confirmations` · `/dispensing/stock` · `/dispensing/preview` · `POST /dispensing` · `/inventory/cartons` · `/packages/{id}/trace` | receiver of the delivery; regulator (holds); pharmacy (patients / dispensing) | receipt, simulated quality hold, synthetic patients and prescriptions, simulated identity, dispensing, traceability (contract §14) |
| **Stage 6** `GET /simulation/network` · `GET /simulation/journeys` · `GET /simulation/journeys/{id}` · `GET /simulation/journeys/{id}/live` · `POST /simulation/journeys/{id}/commands` · `POST /simulation/journeys/{id}/issues` · `GET /simulation/sensors` · `POST /simulation/sensors/{deviceId}/scenario` | watchers per §13.4; commands/issues: assigned driver; scenarios: regulator, own facility org, own truck driver | live truck simulation, virtual sensors, synthetic test controls (contract §13) |
| **Stage 5** `GET /pickups/{shipmentId}` · `POST /pickups/{id}/scans` · `DELETE /pickups/{id}/scans` · `POST /pickups/{id}/discrepancies` · `POST /pickups/{id}/confirm` · `GET /journeys/{id}` | assigned driver (reads also for involved organisations + regulator) | pickup manifest and session, server-validated scans, problem reports, full-pickup confirmation (contract §12) |
| **Stage 4** `GET /batches/{id}/labels` · `/batches/{id}/qr.png` · `/batches/{id}/labels.pdf` · `/packages/{id}/qr.png` · `/packages/{id}/label.pdf` | batch manufacturer, regulator | QR codes (existing `qrId` / batch ID) and printable labels |

Every request/response body is a Pydantic model visible in `/docs`. Response
models drop unknown fields, so only contract fields leave the server, and
`ledgerTxRef` is typed as always `null`.

## 5. Transactions and idempotency

* Every mutating endpoint runs **one Firestore transaction**
  (`store.run_transaction`): all reads go through the transaction (Firestore
  checks them at commit), writes are buffered and committed together. A
  failure (`ApiError`) commits nothing.
* If Firestore aborts the transaction because a competing request changed
  something it read, the whole function runs again from scratch, against the
  new data, after a random growing pause ("exponential backoff with jitter",
  up to 60 attempts / 60 s). Because IDs, audit records and notifications are
  created inside the transaction, a retried attempt never leaves duplicates.
  There is **no Python lock**; correctness comes from Firestore.
* IDs come from `counters/{prefix}` inside the transaction; batch numbers are
  reserved through `unique_keys/…` inside the transaction.
* Idempotency (`idempotency_keys`, contract §7.0): key = `operation:uid:clientRequestId`
  (SHA-256 as doc ID), fingerprint = canonical JSON of the body without the key.
  Same key + same body → the stored original response, nothing written. Same key
  + different body → `409 idempotency_conflict`. The record is written in the
  same transaction as the effects, so "done" and "remembered" can never disagree.
  Failed requests store nothing (a corrected retry may reuse the key).
* Server time: `PHARMA_CLOCK=system` (default) uses the server's UTC clock for
  every stored timestamp; tests inject a fixed clock (`demo` / `fixed:<ISO>`).

## 6. Testing the API by hand

```powershell
backend\.venv\Scripts\python backend\tools\smoke.py warehouse@demo.example
```
signs in through the Auth emulator and prints `/system/status`, `/me`,
`/dashboard`, `/batches/eligibility`. In Swagger UI, press **Authorize** and
paste an ID token (from the smoke script or the browser's network tab).

## 7. Stage 4 notes

* **Uploads** are `multipart/form-data` (`python-multipart`). The limit is
  `MAX_UPLOAD_BYTES` (default 10 MiB, `.env`). The type is decided from the
  file content (`app/files.py`): PDF (parsed with pypdf, no active content, not
  encrypted), PNG, JPEG (fully decoded with Pillow). HTML, SVG, executables,
  archives, empty or damaged files are refused (`415` / `400` / `413`).
* **Files never have public URLs.** `GET /documents/{id}/file` streams the bytes
  after checking ownership and the stored SHA-256, with `no-store`, `nosniff`
  and a sandboxing Content-Security-Policy. The Flutter app downloads them with
  the user's token and opens them as a temporary browser object.
* **Upload consistency** (`app/stage4_api.py`): validate → idempotency look-up →
  write the object (server-made name) → one Firestore transaction for the record,
  audit and notifications → 201. If the transaction fails, the object is removed
  again unless a document already uses it; `python -m seed storage-check [--fix]`
  finds leftovers from interrupted uploads, missing files and size mismatches.
* **Who may do what:** pending accounts may only use `/onboarding*`, their own
  documents and `/documents/types`; every operational endpoint still requires an
  active account (`account_pending` 403 otherwise). Review, expiry check and
  account decisions are regulator-only. A request can never choose an
  organisation or driver ID – the server creates and links them.
* **QR / labels** (`app/labels.py`): `qrcode` (error correction M) and ReportLab
  (deterministic "invariant" PDFs, A4 sheet of 8 labels, or one label). The QR
  text is exactly the existing `qrId` / batch ID; the tests decode the images and
  the rendered PDFs with zxing-cpp / pypdfium2 (test-only packages).
* **CORS** now also allows `PUT` and exposes `Content-Disposition` (file names).
* New dependency versions (verified together): python-multipart 0.0.34,
  pillow 13.0.0, pypdf 7.2.0, qrcode 8.2, reportlab 5.1.2; tests: zxing-cpp
  3.2.0.post1, pypdfium2 5.15.2.

## 8. Stage 5 notes

* Every pickup scan – camera, image or typed – arrives as the same
  `POST /pickups/{id}/scans {code}` and is validated on the server; the browser
  only decodes the QR picture into text.
* `POST /pickups/{id}/confirm` is one Firestore transaction (contract §12.5)
  with persistent idempotency; parallel confirmations of the same shipment were
  tested: exactly one transfer and one journey, the others get the stored answer
  or `409 already_picked_up`.
* **Retry pause change (all operations):** `store.run_transaction` now spreads
  retries over a window that grows with the measured attempt length (at least
  1.5 s, up to 4× the longest attempt). Before, eight long transactions could
  keep aborting each other for 60 s (livelock, found by the Stage 5 parallel
  test).
* After a confirmation the backend writes the Realtime Database snapshot
  `/journeys/{id}/live` (`realtimeSnapshot` in the response); repair with
  `python -m seed sync-journeys`.

## 9. Stage 6 notes

* **One simulation engine per backend process.** It starts with the backend
  (thread, 1 tick per second) and stops with it. A Firestore lease
  (`system/sim_engine`, 15 s) prevents two backend processes from driving the
  same trucks. Set `PHARMA_SIM_AUTOSTART=0` to start the API without the engine
  (the tests do this and tick the engine themselves with a fake clock).
* **Live synchronisation = short polling through FastAPI:** the app asks
  `GET /simulation/journeys/{id}/live` about once per second and ignores any
  answer whose `sequence` is lower than one it already showed. It is *not*
  instantaneous: measured command → observer screen latency in the local demo was
  0.6–0.8 s median, about 1.25 s worst case (see `STAGE_6_HANDOFF.md`).
* Commands are idempotent (`clientRequestId`, operation `sim_command`).
* The driver's own live polling is the controller heartbeat: after 60 s without
  it a moving truck is paused (`controller_timeout`).
* After a backend restart moving trucks are loaded **paused**; nothing moves
  during downtime.
* The OpenAPI document has 69 paths (`/docs`, tag "M. simulation").

## 10. Stage 7 notes

* Delivery confirmation runs while holding the journey's simulation lock: the Firestore
  transaction completes the journey, then the engine is aligned and the final state is
  written to RTDB with a higher sequence. If RTDB is unavailable the answer says
  `realtimeSync: "pending"`; `POST /journeys/{id}/sync-final` or `python -m seed sync-journeys`
  repairs it without repeating the custody transfer.
* Purchase requests, FEFO review, transport requests, FIFO allocation and pickup are the same
  code for both legs (`operations.BUYER_SELLER`, `SELLER_LEG`).
* Repeats of `POST /deliveries/{id}/confirm` and `POST /dispensing` are answered from the stored
  idempotency record before the transaction (fast path); the transaction stays the authority.
* A refused dispensing for a prescription reason raises one rule-based `prescription` alert per
  prescription, reason and day (separate small transaction).
* OpenAPI: 84 paths.


## 11. Stage 8 notes (blockchain)

* Extra environment variables (set by the scripts): `PHARMA_LEDGER_MODE` (`besu` | `anvil` |
  `disabled`), `PHARMA_LEDGER_NETWORK` (`besu-local` | `besu-test` | `anvil-test`),
  `PHARMA_LEDGER_RPC_URLS` (comma list, loopback http only), `PHARMA_LEDGER_MANIFEST`,
  `PHARMA_LEDGER_KEY_FILE`, `PHARMA_LEDGER_AUTOSTART` (worker thread, default 1),
  `PHARMA_LEDGER_BATCH` (events per transaction, default 20), `PHARMA_LEDGER_OUTAGE_ALERT_S` (600).
* The backend starts without the blockchain: business operations keep working and evidence stays
  `pending` until the network is reachable.
* Tests force `anvil` mode with an isolated Anvil chain and never autostart the worker.
* Swagger: tag **Q. blockchain ledger** (93 paths in total).

## 12. Stage 9 notes (intelligent surveillance)

* New endpoints under `/intel/...` (tag "R. intelligent surveillance", 109 OpenAPI paths in total): see
  `DATA_API_CONTRACTS.md` §16. None of them trains or uploads a model.
* One background **intel worker** (thread, bounded queue of 200) runs model assessments, OCR jobs, graph
  recomputation and compliance snapshots after business transactions have committed. `PHARMA_INTEL_AUTOSTART=0`
  switches it off (the tests do this and drive it explicitly). `/internal/quiesce` stops it with the simulator
  and the ledger worker.
* Environment variables (all optional): `PHARMA_ML_MODELS_DIR`, `PHARMA_ML_REPORTS_DIR` (model store / reports;
  tests use temporary folders), `PHARMA_TESSERACT` (path to `tesseract.exe`, default `tools\tesseract`),
  `PHARMA_OCR_PROFILE` (`light` default, `none`, `full`).
* Without an active model, assessments answer `no_active_model`. Without Tesseract, OCR jobs end as
  `retry_required` with a clear message. Business operations are never affected in either case.
* After `scripts\ml-train.ps1 -Activate` restart the backend so that it loads the new active versions (the
  server caches each loaded model after checking its SHA-256).

## 13. Stage 10 notes (regulatory surveillance centre)

* Backend version 10.0.0. New endpoints (tag "S. regulatory surveillance", 133 OpenAPI paths in total): see
  `DATA_API_CONTRACTS.md` §17. Regulator only, except `/clarifications/mine` and answering one's own requests.
* The **durable assessment job worker** (`app/jobs.py`, one thread) starts and stops with the intel worker:
  `PHARMA_INTEL_AUTOSTART=0` switches both off (tests), and `/internal/quiesce` stops both. Jobs are Firestore
  documents (`assessment_jobs`), so stopping the backend never loses work; the next start continues it.
* No new environment variables, Python packages or paid services. PDF reports use `reportlab`, which was
  already installed. The India map is a bundled asset (`frontend/assets/maps/`); the backend uses only the
  state codes (`app/geo.py`).
* Rebuilding the map asset is optional and needs the free `mapshaper` tool outside the project
  (`MAP_DATA_PROVENANCE.md` §4). The build script verifies the pinned source checksums.
* Offline web build (no CDN): `flutter build web --release --no-web-resources-cdn`. Roboto is bundled
  (`frontend/assets/fonts/`, Apache 2.0). The page, map and data work with the internet disconnected.

## 14. Stage 11 notes

* Backend 11.0.0, 151 OpenAPI paths (`DATA_API_CONTRACTS.md` §18). No new Python package.
* Ledger: the worker and the explorer use two contracts on the same chain. The companion manifest is
  `blockchain/deployment/<network>-reconciliation.json` (override `PHARMA_LEDGER_RECON_MANIFEST`); if it is missing,
  loss-disposition evidence stays pending. Deploy once with
  `backend\.venv\Scripts\python blockchain\scripts\besunet.py deploy-reconciliation` (already done for chain 2026118).
* Offline build: `scripts\serve-offline-build.ps1 [-Build]` (clean API-mode build, port 7358); `stop-all` stops it.
* `REFRESH_SECONDS` (dart-define, default 10) – the periodic refresh pauses while the tab is hidden.
