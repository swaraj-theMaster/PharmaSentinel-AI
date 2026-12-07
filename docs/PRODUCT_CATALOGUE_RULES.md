# Product catalogue rules (Stage 11, Modules D and E)

Code: `backend/app/catalogue.py`, page *Products* (manufacturer), API `/catalogue/products…`
(`DATA_API_CONTRACTS.md` §18). All products are **fictional**; no dosage text or recommendation is stored or
generated.

## 1. Who can do what

* Only a **manufacturer** manages products, and only **its own** (the organisation comes from the server-side
  account; another manufacturer's product → 403). The regulator can read all products. Other roles see products only
  through ordering and inventory pages.
* The manufacturer's organisation must be **approved** to create a product.
* **Activation** needs the existing manufacturing eligibility (active organisation, GMP certificate and
  manufacturing licence on file and not rejected or expired, a plant). Creating a draft therefore never bypasses the
  document rules – a draft cannot be manufactured.

## 2. Fields

| Field | Rule |
|---|---|
| `id` | `PRD-…`, server generated, never reused |
| `productCode` | fictional code, 3–24 letters / digits / `-`, unique (`unique_keys/product_code__…`) |
| `name`, `strength`, `form`, `category` | display information; form from a fixed list |
| `unitsPerCarton` | 1–10,000 – every carton of a new batch must contain exactly this number |
| `storageProfileId` | one of the configured profiles (ambient 15–25 °C / 30–60 % RH, cold chain 2–8 °C / 30–65 % RH) – the profile carries the temperature and humidity range |
| `shelfLifeDays` | 30–3,650; the batch expiry may not exceed it |
| `prescriptionRequired` | fictional rule used by dispensing |
| `status` | `draft` → `active` → `retired` (retired is final) |
| `specVersion`, `history`, `createdAt`, `updatedAt` | maintained by the server |

## 3. Specification versions

* Every create and every specification change writes an **immutable** document `product_specs/{PRD}__v{n}`
  (all specification fields, reason, author, time).
* A new batch stores the **snapshot** of the current specification in `batch.productSpec` (version, units per carton,
  shelf life, storage profile with its range, cold chain yes / no).
* Transport (cold-chain requirement of a transport request), pickup (refrigerated truck check), the virtual truck
  sensor limits and the ML shipment features read the **batch snapshot first** and fall back to the live product only
  for batches made before Stage 11 (they have no snapshot).
* Example (tested): a batch made with 50 units per carton keeps 50 units per carton and specification v1 after the
  product moves to 100 units per carton (v2); the next batch must use 100.
* Blockchain evidence of existing batches is never changed (the payload of `BATCH_CREATED` is unchanged).
* Products seeded before Stage 11 have no versions; they are shown as "seeded (before versioning)" and stay usable;
  their batches choose the packaging per batch as before. A new batch of such a product still stores a snapshot, marked
  `legacy: true` with `specVersion: 0` and `unitsPerCarton: null` (no fixed carton size) – seen in the final regression
  for BAT-17 (seeded Alprazolam PRD-03); a catalogue product gives version ≥ 1 (e.g. BAT-15 / PRD-04: version 1, 100).

## 4. Retirement

* A retired product cannot be used for **new batches** (`product_not_active`).
* **Existing eligible stock of a retired product** stays traceable and **stays usable**: it can still be ordered,
  reserved by FEFO, transported, received and dispensed until it is used up or expires. Retirement is a manufacturing
  decision, not a recall; a recall-like stop would be a quality hold decided by the regulator.
* Products referenced by any record are never deleted – there is no delete operation at all.

## 5. Tests

`test_stage11_api.py::test_product_catalogue_versions_retirement_and_batches` (roles, ownership, validation, duplicate
code, draft cannot be manufactured, activation, packaging mismatch, versioning keeps old batches, retirement) and
`test_stage11_unit.py::test_product_specification_validation`; Flutter `stage11_test.dart` (catalogue page, form,
detail with versions). Demonstration: the new manufacturer created and activated PRD-04 through the page
(`docs/research/stage11/NEW_USER_DEMONSTRATION.md`).
