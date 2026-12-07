# Organisation administration (Stage 11, Modules B, C and F)

How a **newly approved** fictional organisation or driver sets itself up through the application – without anyone
editing the database. Code: `backend/app/admin.py`, `backend/app/onboarding.py`, pages *Trading partners*, *Products*,
*My truck*, *Synthetic registry* and the dashboard setup card.

## 1. Registration and approval (unchanged rules, Stage 4)

1. Sign-up (Auth emulator) → `POST /users/register` with a public role (never regulator – the server refuses it).
2. Pending account: only the account application is available; every operational API answers 403.
3. Profile (`PUT /onboarding/profile`): the server creates **its own** organisation + facility (or driver + truck).
   IDs are never accepted from the client, so nobody can join another organisation by typing its ID.
   **Stage 11:** the state list now contains all 36 states and union territories (canonical `psc-1` codes; aliases
   such as "Telangana" or "TS" are normalised to `TG`; unknown values are refused, never guessed).
4. Required documents are uploaded; the automatic OCR compares them with the synthetic registry (never a
   verification); the applicant submits.
5. The demo regulator reviews the documents (accept for demo / correction / reject) and approves the account.

## 2. Setup checklist after approval

`GET /setup/checklist` (shown as *Finish your setup* on the dashboard until everything is done; hidden when complete;
each line opens the right page):

| Role | Items |
|---|---|
| Manufacturer | profile approved · facility details · documents · at least one **active product** · authorised trading partners (warehouse) |
| Warehouse | profile · facility · documents · partners (manufacturers and distributors) |
| Distributor | profile · facility · documents · partners (warehouses and pharmacies) |
| Pharmacy | profile · facility · documents · partners (distributors) · fictional patients and synthetic prescriptions |
| Driver | profile and fictional licence reference · driving documents · truck details · on duty |

Empty pages explain the next step instead of staying empty (for example "No trading partners yet – you cannot order,
dispatch or sell until a relationship is authorised").

## 3. Facility administration (organisations)

*Trading partners → My facility → Edit* (`PATCH /facilities/{id}`), own facility only:

* name, city, canonical state / UT, capacity, **cold-storage capability**, active / inactive;
* capacity cannot drop below the cartons stored there now; cold storage cannot be switched off while cold-chain
  stock is stored; a facility with stock or an open shipment cannot be deactivated;
* every change is kept in the facility's `history` (from / to, who, when) and audited; historical shipments keep the
  facility IDs they used. One facility per organisation is created at registration (adding more facilities is not
  part of Stage 11).

## 4. Truck administration (drivers)

*My truck → Edit truck* (`PATCH /trucks/me`), own truck only (another driver's truck cannot be claimed – the truck is
taken from the server-side driver record):

* vehicle type, registration number (unique), carton capacity, refrigeration;
* capacity, refrigeration and registration cannot change while the truck has an active job (`truck_busy`), so an
  active allocation is never invalidated;
* editing never releases, assigns or deactivates the truck; the on-duty switch and document eligibility are separate;
* changes are kept in `history` and audited.

## 5. Product catalogue and trading relationships

See `PRODUCT_CATALOGUE_RULES.md` and `SUPPLY_LINK_AUTHORIZATION_RULES.md`.

## 6. Synthetic academic registry (regulator only)

*Synthetic registry* page (`/registry…`):

* create, revise (with reason; revision number and full history kept) and withdraw fictional entries: document
  category, stable fictional reference (`DEMO-…`, unique), clearly fictional issuing authority ("Demo" /
  "fictional"), holder name, holder reference (an organisation or driver ID of the application), issue and expiry
  dates, registry status `listed` / `expired` / `withdrawn`;
* download a **watermarked** sample PDF for an entry (the existing Stage 4/9 generator: "SAMPLE — ACADEMIC DEMO — NOT
  VALID FOR OFFICIAL USE");
* organisations can never create or change registry entries (403), so nobody can make their own documents "match";
* the registry answers used for OCR evaluation (`groundTruth`, `expectedOutcome`) are never returned by the API;
* a withdrawn entry makes the OCR result `registry_mismatch` with the reason "withdrawn by the demo regulator".

The three steps stay separate and are labelled as such: **OCR text extraction** → **synthetic registry match** →
**human demo acceptance**. None of them is a government verification.

## 7. Tests and demonstration

`test_stage11_api.py::test_registry_facility_truck_checklist_and_pending_account` and Flutter `stage11_test.dart`.
New-user demonstration: `docs/research/stage11/NEW_USER_DEMONSTRATION.md`.
