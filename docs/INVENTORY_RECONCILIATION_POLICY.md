# Inventory reconciliation policy (Stage 11) – `demo-loss-disposition-1.0`

An **academic accounting disposition** for cartons that never arrive. It records, in fictional data, that a
specific outstanding carton is permanently unaccounted for. It is **not** a statement that a real medicine was
lost, stolen or destroyed, not a receipt, and not an official write-off.
Code: `backend/app/reconciliation.py` (called by `investigations.record_decision`), companion contract
`blockchain/contracts/PharmaSentinelReconciliation.sol`.

## 1. Default behaviour (unchanged)

After a confirmed **partial receipt** the missing carton stays recorded in the driver's custody (`in_transit`),
the truck stays assigned, the allocation stays open and the shipment stays `partially_received`. The receiver can
still receive the carton later with the normal receipt screen. Nothing is written off automatically – ever.

## 2. The separate authorised disposition

Decision type **`record_permanent_loss`** inside an investigation case ("Record decision → Record outstanding
carton(s) as permanently unaccounted for").

**Preconditions (all checked again on the server inside the transaction):**
1. the demo regulator is signed in (every other role gets 403) and the case is active;
2. the shipment is **linked to the case**; it is a driver delivery with **existing partial-receipt evidence**
   (`partially_received` and at least one received carton) – the discrepancy alert from that receipt;
3. every carton is **named explicitly**, is still **outstanding** on that shipment, and is still `in_transit` with
   **that shipment's driver** (current custody validation); it has no dispensed units and no earlier disposition;
4. the case has a **clarification request** to the driver or to an organisation of the shipment, **or** the
   regulator documents why clarification is not available (at least 10 characters);
5. an explicit **reason** (at least 10 characters) and the **confirmation** box;
6. a `clientRequestId` – a repeated request returns the same decision.

Refused: received cartons (`already_received`), cartons of another shipment or any available carton
(`not_outstanding`), a second disposition (`already_written_off`), custody that does not match
(`custody_mismatch`), a shipment without partial-receipt evidence (`not_eligible`).

## 3. Quantity accounting

`originalQuantity = remainingQuantity + dispensedQuantity + writtenOffQuantity`
(`initialUnits = remainingUnits + dispensedUnits + writtenOffUnits`).

* `initialUnits` (the manufactured quantity) never changes.
* The written-off carton gets `state = written_off`, `remainingUnits = 0`, `writtenOffUnits` = the units it still
  carried, `writtenOffAt` and a `lossDisposition` record (case, decision, reason, policy, clarification basis,
  last known custody and owner). Its **last known custody and owner stay visible** – a disposition is never a
  receipt.
* For records created before Stage 11 a missing `writtenOffUnits` means 0: no write-off operation existed before.
* Written-off cartons are not `available`, so FEFO excludes them (`not_available`), they cannot be reserved,
  dispatched or dispensed, and they never appear as facility stock. They are listed in the report
  *Inventory reconciliation – recorded loss dispositions* with the conservation check per carton.
* Held, reserved and in-transit stock are unaffected; nothing is counted twice.

## 4. Transport obligations (one transaction)

* Only the named cargo obligation is resolved. The shipment keeps its **manifest**, **received list** and **scan
  history**; it gains `writtenOffPackageIds`.
* If other cartons are still owed, the truck **stays assigned** and the shipment stays `partially_received`.
* When every manifest carton is received or has a disposition: shipment → **`received_with_loss`** ("Received –
  loss recorded", never "Received"), allocation completed with `lossRecorded`, journey completed (sensor archived,
  real-time view updated), truck released. The driver's own on-duty switch and document eligibility are not
  touched; other shipments and trucks are not touched.
* Reservation: the written-off cartons are recorded; the order becomes **`completed_with_loss`** when nothing else
  is open, with `lossUnits` and the order line's `writtenOffUnits`.
* Audit event, case timeline entry (decision), notifications to the two organisations and the driver.

## 5. Blockchain evidence

The deployed `PharmaSentinelLedger` accepts event types 1–13 and has no loss type. Reusing an unrelated type (for
example a hold or a receipt) would misrepresent the evidence, so a **companion contract**
`PharmaSentinelReconciliation` was deployed once on the **same** development chain (chain 2026118):

| | Value |
|---|---|
| Address | `0x509c9ab5Bf0961802Aa22f58b3eB75e17fF72DcC` |
| Deployment | tx `0x3767bb1c934fabb784fe5ba03055c51697e6ecdcf69695c9983cde411d99a9fe`, block 17,925, gas price 0 |
| Manifest | `blockchain/deployment/besu-local-reconciliation.json` (backed up and restored with the chain) |
| Event types | 1 = `CARTON_LOSS_DISPOSITION` only |

The original contract, its manifest (`besu-local.json`, SHA-256 `191702e7…2743`) and every historical transaction
are untouched. The disposition writes one outbox event per carton in the same transaction (`contract =
reconciliation`); the existing worker anchors it with the same writer key, one transaction at a time (no nonce race),
with its own sequence. Payload: case and decision IDs, carton / QR / batch / shipment IDs, units before, units
written off, remaining after, original units, last known custody and owner, policy – **never** the reason text,
case notes, clarification answers or personal data. If the companion contract is unavailable the event stays
**pending** with a visible reason and is anchored later; nothing is lost and no hash is invented. Integrity
verification checks each event against the contract it belongs to and applies the disposition when it rebuilds the
expected carton state.

## 6. Late recovery (Module M)

Ordinary receipt scanning never reverses a disposition: a written-off carton is refused with
`loss_disposition_exists` (or, when the shipment is closed, `already_resolved`), with the message "put it aside and
ask the regulator for a review". **A recovery workflow is not implemented in Stage 11**: it would need a
compensating quantity record, a second companion event type and a quarantine rule that were not designed and tested.
Recovered stock can therefore never become dispensable by accident. This is a documented limitation.

## 7. Tests and demonstration

* `backend/tests/test_stage11_api.py` – preconditions, roles, confirmation, wrong case, received / arbitrary carton,
  idempotency, conservation, truck release, multi-truck isolation, partial disposition keeps the truck, FEFO
  exclusion, receipt refusal, report.
* `backend/tests/test_stage11_ledger.py` – isolated Anvil chain: pending while the companion contract is missing,
  anchored after deployment (own sequence, zero fee, real receipt), verification across both contracts.
* `backend/tests/test_stage11_unit.py` – verifier state with written-off units, recorded state of never-opened
  cartons, event routing.
* Demonstration on disposable records: `docs/research/stage11/LOSS_RECONCILIATION_DEMONSTRATION.md`.
