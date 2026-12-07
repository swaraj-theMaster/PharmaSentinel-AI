# Firebase setup (Stages 3–7 – Local Emulator Suite only)

Everything runs **on this computer**. No Google account, no cloud project, no
billing, no service-account key. The project ID `demo-pharmasentinel-ai`
starts with `demo-`, which Firebase reserves for emulator-only projects: the
tools refuse to contact real Google services for it.

## 1. What is installed

| Tool | Version | Where | Why |
|---|---|---|---|
| Firebase CLI (`firebase-tools`) | **15.37.0** (pinned) | `tools/firebase/node_modules` (project-local, `npm ci`) | runs the emulators |
| Java (JDK) | 21 (Android Studio's bundled `jbr`, found automatically) | not changed system-wide; the scripts set `JAVA_HOME` for their own process | Firestore, Database and Storage emulators need Java |
| Emulator binaries | Firestore 1.22.0, Database 4.11.2, Storage rules runtime 1.1.3, UI 1.15.0 | downloaded once by the CLI into `%USERPROFILE%\.cache\firebase\emulators` | |

No `firebase login` is ever needed.

## 2. Configuration files (`firebase/`)

| File | Content |
|---|---|
| `.firebaserc` | default project `demo-pharmasentinel-ai` |
| `firebase.json` | development emulators on **127.0.0.1**: Auth 9099, Firestore 8080, Realtime Database 9000, Storage 9199, Emulator UI 4000, hub 4400, logging 4500; `singleProjectMode` |
| `firebase.test.json` | a second, isolated set for the automated tests: Auth 19099, Firestore 18080, Database 19000, Storage 19199, hub 14400, no UI |
| `firestore.rules` | deny all direct client access (the API is the only door) |
| `firestore.indexes.json` | composite indexes + TTL on `idempotency_keys.expiresAt` |
| `database.rules.json` | `.read`/`.write` false |
| `storage.rules` | deny all |

## 3. Start, stop, persistence

```powershell
scripts\start-emulators.ps1     # or scripts\start-all.ps1 (everything)
scripts\stop-all.ps1            # stops the backend, saves the data, then stops the rest
```

* **Stage 6 – quiesce first:** `stop-all.ps1` now stops the FastAPI backend
  (which runs the truck simulation) **before** saving, so nothing writes to the
  emulators while they are exported. Moving trucks come back **paused** after
  the next start (`recovered_after_restart` event). If the save fails, the
  emulators stay up and the script tells you to restart the backend with
  `scripts\start-backend.ps1`.

* **Emulator UI:** http://127.0.0.1:4000 – browse Firestore documents, Auth
  users, Realtime Database, Storage, and see logs.
* **Persistence across emulator restarts:** the emulators start with
  `--import=firebase/emulator-data` (when it exists) and `--export-on-exit=firebase/emulator-data`.
  `stop-all.ps1` saves *before* stopping anything (Windows processes are stopped,
  not shut down with Ctrl+C). **Stage 4 – verified saving** (`Save-EmulatorData`
  in `scripts/common.ps1`):
  1. export into a new folder `firebase/emulator-data.saving` (the previous save is untouched);
  2. verify it with `backend/tools/verify_export.py --live`: Firestore, Auth,
     Realtime Database **and Storage** must be present, every exported file must
     have its recorded size, every object in the running Storage emulator must be
     in the export, and every document file must match the SHA-256 stored in Firestore;
  3. only then replace the old save (kept one generation back as `firebase/emulator-data.previous`).

  If any step fails, the script prints **SAVING FAILED**, keeps the previous
  save, leaves the emulators running and `stop-all.ps1` stops nothing (unless
  `-Force`). There is no longer a "save without Storage" fallback – a save that
  would lose uploaded documents is reported as a failure. `reset-demo-data.ps1`
  uses the same verified save. All three folders are git-ignored (local synthetic data only).
* **Browser refresh vs emulator restart:**
  * *Browser refresh / a second browser:* data lives in the Firestore emulator,
    not in the page, so a reload shows the same data and keeps you signed in
    (the Auth emulator refresh token is stored in the browser's local storage).
  * *Emulator restart:* only what was exported to `firebase/emulator-data`
    survives. Closing the emulator window with the **X** skips the export – use
    `stop-all.ps1`.
  * *Mock mode* (`APP_MODE=mock`) is unchanged: data lives only in the tab.

## 4. Demo data

* First start: `start-all.ps1` runs `python -m seed ensure`, which loads the
  baseline **only when the database is empty**. It never reseeds automatically.
* Explicit reset (asks you to type `RESET`): `scripts\reset-demo-data.ps1`
  (`-Large -Scale 3` adds the larger synthetic test data).
* The 11 demo logins are created in the Auth emulator with the shared local
  password `DemoOnly123!`. Passwords are never written to Firestore.

## 5. Password reset in the emulator

"Forgot password" calls the Auth emulator, which **does not send email**. The
reset link appears in the Emulator UI → Authentication (and in the emulator
window log). Open it to set a new password.

## 6. Safety checks

The backend refuses to start (`backend/app/config.py`) when the project ID does
not start with `demo-`, when an emulator host is not 127.0.0.1/localhost, when
`GOOGLE_APPLICATION_CREDENTIALS` is set, or when `PHARMA_ENV` is not
`development`. The seed/reset tools use the same checks. The automated tests
refuse to run against the development ports, so they never wipe your demo data.

`run-tests.ps1` starts the test emulators with their own temporary folder
(`firebase/.test-tmp`): the Storage emulator deletes `%TEMP%\firebase\storage`
when it exits, which would otherwise break saving a development emulator that
is running at the same time. Saving (`stop-all.ps1`, `reset-demo-data.ps1`)
uses `firebase emulators:export`, falls back to the emulator hub
(`POST 127.0.0.1:4400/_admin/export`) **with Storage**, and is verified before it
replaces the previous save (Stage 4 – the Stage 3 "save without Storage" fallback
was removed because it could silently lose uploaded files).

## 6a. Storage (Stage 4)

* Bucket `demo-pharmasentinel-ai.appspot.com` in the Storage emulator. Document
  files live under `documents/{ownerId}/…`; seeded documents use
  `seed-DOC-nn.pdf|png`, uploads a server-generated name. `storage.rules` still
  deny every direct client request – the backend uses the emulator's admin
  access and is the only way to read or write a file.
* `start-all.ps1` runs `python -m seed storage-check` after start-up and warns
  if a document file is missing or damaged; `--fix` removes orphaned objects
  (older than 10 minutes) left by interrupted uploads.
* **Upgrade of an existing Stage 3 database:** `python -m seed ensure` (run by
  `start-all.ps1`) detects that the Stage 4 document data is missing and adds it
  *without changing operational records*: missing document fields, the sample
  files of the seven seeded documents, the fictional reference registry, the new
  ID counters and draft applications for pending users. It then records
  `documentsVersion` so it runs only once.

## 7. Moving to a real Firebase project later (not Stage 3)

Requires a team decision, your own Google account (`firebase login` by you),
a new non-`demo-` project, real security rules for any direct client access,
the official `firebase_auth` Flutter package, Admin SDK credentials from a
secret manager (never committed), and a production mode in `config.py` that
verifies real tokens and rejects emulator tokens. None of this exists yet.

## 6b. Realtime Database journey snapshots (Stage 5)

The confirmed pickup creates the journey in **Firestore** (authoritative). Right
after the commit the backend writes `/journeys/{journeyId}/live` in the
Realtime Database emulator as the starting point for the Stage 6 simulation.
The write is idempotent; if it fails, run (in `backend\`, emulators running):

```powershell
.venv\Scripts\python -m seed sync-journeys
```

The snapshot is included in the verified save (`stop-all.ps1`) like the rest of
the Realtime Database. Security rules still deny direct client access.

## 6c. Realtime Database live state and telemetry (Stage 6)

* `/journeys/{journeyId}/live` is rewritten by the simulation engine about once
  per second with an increasing `sequence`; Firestore receives a checkpoint every
  10 s plus every milestone. On load the engine uses whichever copy has the
  higher sequence, so a stale snapshot never overwrites newer data.
* `/telemetry/{deviceId}` holds the latest virtual sensor reading and a bounded
  history (120 samples).
* **Security rules are unchanged**: browsers still cannot read or write
  Firestore or the Realtime Database directly. All live data reaches the app
  through FastAPI (scoped by role), which uses the Admin SDK against the
  emulators only.

## 6d. Stage 7

* `scripts\start-all.ps1` runs `python -m seed ensure`, which adds the Stage 7 fictional
  patients, referrals and prescriptions to an existing database once (nothing else changes).
* New collections (`patients`, `referrals`, `prescriptions`, `identity_confirmations`) are
  covered by the same closed security rules: browsers cannot read or write them; only the
  FastAPI backend (Admin SDK, emulators only) can. Patient data never leaves the pharmacy's
  scope except as pseudonymous references.
* Completed journeys keep their final RTDB state (`/journeys/{id}/live`, `status: completed`);
  truck telemetry history stays in `/telemetry/{device}`.
* The verified save (`stop-all.ps1`) and the document SHA-256 checks are unchanged.


## 6e. Stage 8

* New collection `ledger_events` (the blockchain outbox) and `system/ledger_*` documents; they are
  included in every Firestore export; the verified save (`tools/verify_export.py`) checks that the export is complete, and `seed validate` checks the ledger rules.
* The Firebase project stays `demo-pharmasentinel-ai` (emulators only). Real Firebase (Spark) is a
  later stage – see `ZERO_COST_DEPLOYMENT_PLAN.md` for indexes and quota notes.
