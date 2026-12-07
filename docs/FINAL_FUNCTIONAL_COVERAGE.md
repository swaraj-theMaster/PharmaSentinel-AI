# Final functional coverage (Stage 11, Module A)

Audit of every role's navigation, pages, dialogs and supported workflows after Stage 11, based on the code
(`frontend/lib/app/navigation/role_navigation.dart`, `features/modules/module_screen.dart`, the backend routers –
151 API paths) and on running the application. Legend:

* **IT** – implemented and tested (automated tests and / or a recorded browser demonstration);
* **IP** – implemented, partly tested (works, but not every branch has a test);
* **SIM** – intentionally simulated (fictional / synthetic by design);
* **S12 / S13 / S14** – needs the Stage 12 cloud migration, the Stage 13 public deployment or Stage 14 native Android;
* **GAP** – missing local functionality.

## 1. Gaps found in this audit and what happened

| Finding | Type | Resolution |
|---|---|---|
| Manufacturer *Warehouses* and *Distributors* pages were read-only previews | placeholder | replaced by the working *Trading partners* page (all four organisation roles) |
| *Products* listed as "not scheduled"; no way to create or change a product | missing feature | product catalogue with versions (Module D/E) |
| No way to create trading relationships – new organisations could not trade without database edits | operations needing manual Firestore changes | supply-link workflow (Module G/H) |
| No way to add synthetic registry entries for new organisations | operations needing manual Firestore changes | regulator registry administration (Module C) |
| Facility and truck details could not be changed after approval | missing feature | facility / truck administration (Module F) |
| Registration offered only 5 states | features restricted to preconfigured data | all 36 canonical states / UTs |
| New users saw unexplained empty pages | missing guidance | setup checklist card + empty-state explanations |
| Regulator dashboard said "Not run yet / Not built yet / Not computed – Stage 9" for ML, graph and compliance | hard-coded false status | accurate descriptions; the compliance KPI now counts assessed organisations |
| Several pages said "arrives in Stage 5 / Stage 9" for features that exist | inconsistent / stale terminology | texts updated (dashboards, documents, receipt, mock captions, navigation) |
| "Last 30 days Â· 0 records" on dashboards | encoding error (backend) | fixed, with correct plural |
| Prescription check card talked about "documents" | wrong wording | prescription-specific explanation |
| Evidence type `expiry` shown as a raw code | raw code | readable label (and two more) |
| `stop-all` did not stop the offline build server (port 7358) | unsafe shutdown | stopped by `stop-all`; new `serve-offline-build.ps1` |
| Web build downloaded a Noto symbols font from fonts.gstatic.com | external runtime request | bundled symbol subset – no external font request in a 15-page check |
| Two compliance assessments in the same second overwrote each other | data-loss bug | unique IDs (`-2` suffix) |
| Driver licence accepted for the demo is still shown as "Under review" on *My truck* | inconsistent terminology (Stage 4 status model) | **remaining** – documented; the document page shows "Accepted for demo" |
| Dark theme | cosmetic | **remaining** (labelled "planned") |

## 2. Inventory by role

### Manufacturer
| Feature | Status |
|---|---|
| Dashboard, setup checklist | IT |
| Product catalogue: create, versions, activate, retire, search, batches per product | IT (new) |
| Create batch (QR IDs, printable labels, spec snapshot) | IT |
| Dispatch to an authorised warehouse | IT |
| Trading partners (request, withdraw, deactivate, facility edit) | IT (new) |
| Transport tracking (live) | IT |
| Certificates (upload, replace, OCR panel) | IT |
| My compliance (with 1.0 / 1.1 comparison) | IT |
| Regulator requests inbox | IT |
| Alerts, history | IP |

### Warehouse / Distributor
| Feature | Status |
|---|---|
| Incoming, scan and receive (full / partial), discrepancies | IT |
| Inventory (FEFO order, held, expired, written-off excluded) | IT |
| Purchase requests and reviews (FEFO reservation, partial accept, reject) | IT |
| Transport requests, shipments, live tracking | IT |
| Virtual sensors (warehouse) | IT / SIM |
| Trading partners, facility administration | IT (new) |
| Documents, compliance, regulator requests | IT |

### Pharmacy
| Feature | Status |
|---|---|
| Orders, receipt, inventory | IT |
| Fictional patients, synthetic prescriptions (fixtures), simulated fingerprint, unit dispensing | IT / SIM |
| Trading partners, documents, compliance, regulator requests | IT |

### Driver
| Feature | Status |
|---|---|
| Requests (FIFO), accept, pickup scanner (camera / image / typing / simulated scan) | IT (camera only in Chrome: S14 for native) |
| Driving simulator (fictional road network, sensors) | IT / SIM |
| My truck: availability, edit truck | IT (edit new) |
| Documents, regulator requests | IT |

### Regulator
| Feature | Status |
|---|---|
| Surveillance centre, India map (operational + research), drill-down | IT |
| Alerts & findings triage, classification for compliance | IT (classification new) |
| Investigations, clarifications, decisions incl. demo holds and the new loss disposition | IT |
| Trading relationships (authorise / reject / deactivate) | IT (new) |
| Synthetic registry administration | IT (new) |
| Account applications, document review, expiry check | IT |
| Transport monitor, IoT sensors, quality holds | IT |
| Blockchain explorer (both contracts), integrity verification | IT |
| AI anomalies, network graph, compliance (1.0 / 1.1) | IT |
| Reports (8 kinds, CSV / PDF) | IT |
| Batch trace, organisations, audit | IP |

## 3. Intentionally simulated (SIM)

Fictional organisations, people, documents, patients and prescriptions; synthetic registry; simulated fingerprint;
virtual trucks, road network and sensors; demo decisions (holds, releases, loss dispositions); all blockchain
validators on one laptop; the ML models trained on synthetic data.

## 4. Needs a later stage

| Item | Stage |
|---|---|
| Real Firebase Authentication (signed ID tokens), Spark Firestore / RTDB, private file storage adapter | S12 (`STAGE_12_MIGRATION_PLAN.md`) |
| Public HTTPS, rate limits, separate OCR / job workers, monitoring | S13 |
| Signed Android APK, native camera / file / PDF handling, multi-device tests | S14 (`ANDROID_READINESS_CHECKLIST.md`) |
| Prescription creation by a (fictional) prescriber role | not planned – prescriptions stay synthetic fixtures |
| Late recovery of a written-off carton into quarantine | not implemented (documented in `INVENTORY_RECONCILIATION_POLICY.md` §6) |
| Additional facilities per organisation | not implemented (one facility per organisation) |

## 5. Permission checks

All new endpoints derive the role and organisation from the server-side account and refuse pending / suspended
accounts (tested). Details: `SECURITY_READINESS_REVIEW.md`.
