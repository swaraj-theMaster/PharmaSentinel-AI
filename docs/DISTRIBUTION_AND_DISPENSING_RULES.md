# Distribution and dispensing rules (Stage 7)

The exact rules the server enforces for delivery receipt, the simulated quality hold, the
second transport leg, synthetic patients and prescriptions, the simulated identity check and
dispensing. Code: `backend/app/delivery.py`, `backend/app/dispensing.py`,
`backend/app/operations.py` (purchase / FEFO / FIFO, shared by both legs). API: contract §14.

Everything is an **academic demonstration with fictional data**. Nothing here is a real
pharmaceutical quality assessment, a medical or government verification, a biometric check or
an official CDSCO decision.

## 1. Who receives what

| Leg (`shipment.leg`) | Receiver | Screen |
|---|---|---|
| `manufacturer_to_warehouse` | warehouse | Stage 2 receipt (unchanged) |
| `warehouse_to_distributor` | the distributor that owns the destination facility | `/distributor/incoming/{id}/receive` |
| `distributor_to_pharmacy` | the pharmacy that owns the destination facility | `/pharmacy/incoming/{id}/receive` |

One generic implementation serves both driver legs. The regulator, the sender, the
manufacturer of the goods and the driver can open the receipt view read-only.

## 2. Preconditions (checked on every scan and again inside the confirmation transaction)

1. The shipment is a driver leg and its status is `awaiting_receipt` (or `partially_received`
   for the rest of an earlier partial receipt).
2. Its journey is a **simulated** Stage 5/6 journey with status `arrived`, and the arrival
   milestone `unique_keys/arrival__{journeyId}` exists. Older illustrative journeys (e.g.
   `JRN-01` with 100 % progress on the screen) are never receivable.
3. The signed-in user is the receiving organisation (role + destination facility).
4. The allocation exists, is `active`, belongs to the shipment's driver and contains all of
   the shipment's cartons.
5. Every carton being received is still recorded with that driver (`custodianType: driver`,
   `custodianId` = the driver, `state: in_transit`), or was already received earlier in this
   shipment.

Ready, moving or paused trucks → `409 not_arrived`. Wrong organisation → `403 forbidden`
(or `404` when it cannot see the shipment at all).

## 3. Receipt scanning

* Session `scan_sessions/delivery__{shipmentId}` (`purpose: delivery`). It is separate from
  the pickup session (`pickup__…`) and from Stage 2 warehouse receipt sessions, so a pickup
  scan or an earlier receipt of another shipment can never count.
* Every attempt is stored in `scan_events` (`purpose: delivery`), accepted or rejected.
* Outcomes: `accepted`, `duplicate_scan`, `unknown_code`, `batch_code` (a batch QR is not a
  carton), `wrong_shipment` (belongs to another active delivery / truck), `unexpected_carton`,
  `already_received`, `carton_unavailable` (not with this driver any more).
* Camera, image, typed and "Simulate scan (demo)" all send the same code to the same endpoint.
* **Scanning never changes custody, ownership or inventory.**
* *Start again* clears the matched list only; attempts and reported problems are kept.

## 4. Reported problems

Kinds: missing, damaged, incorrect, quantity, tampering / quality concern. A description of at
least 5 characters is required; damaged and tampering need the affected cartons. Each report
raises one alert (category `scan_mismatch`, or `quality_hold` for damage / tampering) and
notifies the sender, the driver and the regulator. A report moves nothing.

## 5. Confirmation – one Firestore transaction (idempotent, `confirm_delivery`)

For the scanned cartons only:

* custody → the receiving facility, **ownership → the receiving organisation**;
* state → `available`, or `held` (quality hold, §7), or `expired` (batch already expired);
* shipment item → `received`.

Then:

| Record | Full receipt (all outstanding cartons scanned) | Partial receipt (explicit `acceptPartial`) |
|---|---|---|
| shipment | `received` (+ `receivedAt`, `receivedBy`) | `partially_received` |
| reservation of the order | the received cartons are added to `consumedPackageIds`; status `consumed` only when every carton of the reservation is consumed | same – the rest of the reservation stays `active` |
| allocation | `completed` | stays `active` |
| journey | `completed`, `trackingActive: false`, speed 0, sequence + 1, `completedAt` | stays `arrived` |
| truck sensor `DEV-{journey}` | `archived: true` (history kept, no new readings) | keeps reporting |
| truck | released (`available: true`, `activeShipmentId: null`) – the driver's own *on duty* switch and licence checks are **not** changed | stays busy |
| order | `completed` when its reservation is consumed and its transport requests are filled; otherwise `partially_received` | `partially_received` |
| alert | – | one high-severity `scan_mismatch` alert listing the missing cartons |

Plus audit events (delivery + journey completion), a `delivered` / `partially_received`
journey event and notifications to the sender, receiver, driver (and the regulator for partial
receipts or holds).

Only after the commit the backend aligns the simulation engine (under the journey's lock) and
writes the final state to RTDB with a higher sequence. If that projection fails, the response
says `realtimeSync: "pending"`; `POST /journeys/{id}/sync-final` or `python -m seed
sync-journeys` repairs it **without** repeating the custody transfer.

### Partial receipt and disputes

* Missing cartons are never marked received, never erased, never written off.
* They stay recorded with the driver; the truck stays assigned; the order keeps its open
  obligation.
* The receiver can scan and confirm them later (the same screen; the first confirmation's
  cartons show as *Received*).
* **Reconciliation policy (documented, not automated):** if cartons cannot be found, the
  records stay as they are, with the partial-receipt alert open for human review. Stock-loss
  write-off, cancellation and re-assignment are **not** part of Stage 7 (planned with the
  investigation features of Stage 10). There is no automatic loss adjustment.

### Multi-truck orders

Each truck has its own shipment and allocation. A receipt changes only that shipment's cartons,
its allocation, its truck and its part of the reservation. Other trucks of the same order keep
moving independently; the order is `partially_received` until everything is received.

## 6. Simulation integration

* A completed journey is final: the engine never moves it, never checkpoints over it
  (`TERMINAL` guard), never merges a stale RTDB copy into it and does not recover it after a
  restart. Commands are refused (`journey_arrived`), the driver's screen no longer offers
  controls.
* The route, distance, arrival time, events, alerts and sensor history are kept.
* A released truck can accept the next eligible transport request (FIFO, capacity rules).

## 7. Simulated quality-hold policy (`demo_quality_hold_v1`)

| Situation at receipt | Result |
|---|---|
| route deviation only | no hold (shown on the receipt screen for information) |
| an **unresolved** storage excursion alert (temperature / humidity) of this journey's truck sensor | **every** carton received from that truck is `held` (`holdKind: storage_excursion`) |
| a carton reported damaged / tampered before confirmation | that carton is `held` (`holdKind: reported_damage`) |

* "Unresolved" = the alert's review status is not `resolved`. Sensor recovery
  (`conditionEndedAt`) does **not** prove the medicine is fine and does not lift a hold.
* Physical receipt and availability are separate: held cartons are owned by and in custody of
  the receiver, counted in total inventory (`heldUnits`), but excluded from FEFO, purchase
  offers and dispensing.
* Only the demo regulator records a decision (`POST /quality-holds/{packageId}/decision`):
  `release` (→ `available`, or `expired`) or `keep_hold`; remarks of at least 10 characters
  and an explicit confirmation are required; the decision is stored on the carton
  (`holdDecision`, `holdHistory`, `official: false`) and in the audit log.

## 8. Second leg (distributor → pharmacy)

The Stage 2/5/6 flows are generalised, not copied:

* Purchase requests: distributors buy from linked warehouses, **pharmacies buy from linked
  distributors** (`supply_links`; the seed already links ORG-D01 → ORG-P01 and ORG-D02 →
  ORG-P02 – no new links were needed). Other roles → `403`; unlinked sellers →
  `unauthorized_supplier`. Whole cartons only (`quantity_not_whole_cartons`), one product per
  request (unchanged).
* Review: the seller (warehouse or distributor) uses the **same** FEFO function and the same
  transaction (`review_order`); exclusions: expired, held, reserved, allocated, opened,
  not available, other owner. Competing reviews cannot reserve the same carton.
* The transport request carries `leg: distributor_to_pharmacy`; driver eligibility, FIFO
  allocation, pickup scanning (ownership stays with the distributor) and the journey are the
  existing ones. Routes use `fictional-net-v1` (pharmacy nodes `F-P01`, `F-P02`).
* A pharmacy sees only its own incoming journeys.
* The carton keeps its ID and QR identity across both legs (no replacement IDs).

## 9. Synthetic patients, referrals, prescriptions

* Patients have no app account. A record holds only: server ID (`PAT-nnnn`), a fictional
  display name (always ending in "(demo)"), the pharmacy scope, referral IDs, status,
  timestamps and a pseudonymous `patientRef` (`PREF-…`, a salted hash of the ID). No ID
  numbers, contact details, medical history or documents.
* Only the pharmacy of the record can list / read / update it (name, active / inactive).
  Manufacturers, warehouses, distributors, drivers **and the regulator** get `403`; the
  regulator sees dispensing records with `patientRef` only.
* Seeded fictional prescriptions (`RX-01` … `RX-08`) cover: valid, partly used, exhausted,
  expired, revoked, another medicine and another pharmacy. Unknown IDs are simply not found.
* Check (`POST /prescriptions/check`): exists, pharmacy scope, patient match, referral match,
  medicine match, active, not expired, quantity left. It is a deterministic match against
  the synthetic registry – no OCR, no document verification, no medical judgement.
* The dosage text is copied from the fictional record. The app never calculates, recommends
  or changes a dose.

## 10. Simulated identity confirmation ("fingerprint")

* A button, clearly labelled SIMULATED. No sensor, no image, no template, no device
  biometrics, no matching.
* Stored: `identity_confirmations/IDC-nnnn` with the pharmacy, the patient, referral and
  prescription, who confirmed it and when.
* Bound to that context: a confirmation for another patient, referral or prescription is
  refused (`identity_mismatch`); it is valid for 30 minutes (`identity_expired`) and for one
  dispensing only (`identity_already_used`).

## 11. Dispensing and unit accounting

Checks, all on the server and again inside the transaction (idempotent, `dispense`):
active pharmacy account + retail licence on file (demo policy), patient of this pharmacy and
active, referral of the patient, prescription found / same patient and referral / active /
not expired / enough left, identity confirmation valid for this context, carton owned by and
at this pharmacy, right medicine, not held / expired / reserved / in transit / empty, units
> 0 and ≤ the carton's remaining units and ≤ the prescription's remaining units.

* **One source carton per transaction** (documented restriction). If a prescription needs
  more than a carton holds, the pharmacist dispenses the carton's remainder and continues
  with the next carton in a second transaction (with a new simulated confirmation).
* FEFO recommendation: earliest expiry first; within the same expiry an already opened
  carton first. The pharmacist may choose another eligible carton.
* Effects: a `dispensing` record (non-personal `dispensingRef` `DREF-…` for a future ledger,
  `ledgerStatus: not_integrated`, `ledgerTxRef: null`), carton `remainingUnits` −,
  `dispensedUnits` +, `openedAt`; at 0 units `state: dispensed` + `exhaustedAt` (the carton
  stays in history); prescription `dispensedUnits` +; the confirmation is marked used; audit.
* **Conservation:** for every carton `initialUnits = remainingUnits + dispensedUnits`; for every
  prescription `dispensedUnits` = the sum of its dispensing records; batch totals and
  original quantities are never changed. Opened cartons can never be reserved or
  transported again (FEFO exclusion `opened`).
* Blocked attempts (too much, expired / ineligible prescription, wrong patient, identity
  mismatch) are refused and recorded once per day and reason as a rule-based
  `prescription` alert.

## 12. Concurrency and idempotency

All mutating operations use the existing Firestore transactions with adaptive retry and
persistent idempotency (`once`): same request ID → stored answer (`replayed: true`), same ID
with different content → `idempotency_conflict`. Tested with real parallel HTTP requests:
several confirmations of one delivery (one transfer), two 60-unit dispensings from a 100-unit
carton (one succeeds), two 60-unit dispensings on a 100-unit prescription (one succeeds),
competing pharmacy reservations (no carton reserved twice).


## 13. Stage 8 – blockchain evidence of these operations

Pickups, arrivals, receipts (full or partial – only the cartons received in that operation),
quality holds, regulator decisions and dispensing each write one ledger event in the same
transaction (`BLOCKCHAIN_INTEGRITY_RULES.md` §3). The dispensing event contains the dispensing
record ID, carton, batch, product, units and the carton's units before / after – never the
patient, referral, prescription, identity confirmation, dosage text or `dispensingRef`. New
`dispensingRef` values are random (no longer derived from the prescription).
