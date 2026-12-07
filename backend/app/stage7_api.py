"""Stage 7 routes: destination receipt (both driver legs), minimal quality hold, synthetic
patients / prescriptions, simulated identity confirmation, dispensing, carton traceability.

Contract: docs/DATA_API_CONTRACTS.md §14. Rules: docs/DISTRIBUTION_AND_DISPENSING_RULES.md.
Every mutating route is idempotent (``clientRequestId``) and runs in one Firestore transaction.
"""

from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from . import delivery as DV
from . import dispensing as DS
from .auth import active_actor
from .errors import ApiError
from .operations import Actor, Ctx
from .records import project
from .schemas import ClientRequestId, Req

log = logging.getLogger("pharmasentinel")
TAG_RCV, TAG_RX, TAG_TRACE = "N. delivery receipt", "O. patients & dispensing", "P. traceability"


class DeliveryScanRequest(Req):
    code: str = Field(max_length=200)


class DeliveryDiscrepancyRequest(Req):
    kind: Literal["missing", "damaged", "incorrect", "quantity", "tampering"]
    note: str = Field(max_length=500)
    packageIds: list[str] = []
    clientRequestId: str = ClientRequestId


class ConfirmDeliveryRequest(Req):
    acceptPartial: bool = False
    note: Optional[str] = Field(default=None, max_length=500)
    clientRequestId: str = ClientRequestId


class HoldDecisionRequest(Req):
    decision: Literal["release", "keep_hold"]
    remarks: str = Field(max_length=500)
    confirm: bool = False
    clientRequestId: str = ClientRequestId


class CreatePatientRequest(Req):
    displayName: str = Field(max_length=60)
    referralIssuer: Optional[str] = Field(default=None, max_length=80)
    clientRequestId: str = ClientRequestId


class UpdatePatientRequest(Req):
    displayName: Optional[str] = Field(default=None, max_length=60)
    status: Optional[Literal["active", "inactive"]] = None
    clientRequestId: str = ClientRequestId


class PrescriptionCheckRequest(Req):
    prescriptionId: str = Field(max_length=40)
    patientId: str = Field(max_length=40)
    referralId: Optional[str] = Field(default=None, max_length=40)
    productId: Optional[str] = Field(default=None, max_length=40)
    units: Optional[int] = None


class IdentityRequest(Req):
    patientId: str = Field(max_length=40)
    referralId: str = Field(max_length=40)
    prescriptionId: str = Field(max_length=40)
    clientRequestId: str = ClientRequestId


class DispenseRequest(Req):
    patientId: str = Field(max_length=40)
    referralId: str = Field(max_length=40)
    prescriptionId: str = Field(max_length=40)
    identityConfirmationId: Optional[str] = Field(default=None, max_length=40)
    packageId: str = Field(max_length=40)
    units: int
    clientRequestId: str = ClientRequestId


def build_router(service, get_engine) -> APIRouter:
    r = APIRouter()
    A = Depends(active_actor)

    def found(value, what):
        if value is None:
            raise ApiError("not_found", f"{what} not found.")
        return value

    def _replay(actor: Actor, operation: str, payload: dict):
        """Fast answer for repeats outside the transaction (the transaction stays the authority)."""
        from .firebase import db
        from .operations import _fingerprint, idempotency_doc_id

        hit = db().collection("idempotency_keys").document(
            idempotency_doc_id(operation, actor.uid, payload["clientRequestId"])).get()
        if hit.exists:
            h = hit.to_dict()
            if h.get("fingerprint") != _fingerprint(payload):
                raise ApiError("idempotency_conflict", "This request ID was already used for a different request.")
            return h["response"]
        return None

    # ------------------------------------------------------------------ delivery receipt
    @r.get("/deliveries/{shipment_id}", tags=[TAG_RCV])
    def delivery(shipment_id: str, actor: Actor = A):
        """Receipt manifest of an arrived driver delivery (warehouse → distributor, distributor → pharmacy):
        cartons, journey history, transport alerts, quality-hold note, scan session, preconditions."""
        return found(service.read(actor, DV.delivery_view, shipment_id.strip().upper()), "Delivery")

    @r.post("/deliveries/{shipment_id}/scans", tags=[TAG_RCV])
    def delivery_scan(shipment_id: str, body: DeliveryScanRequest, actor: Actor = A):
        """Validates one camera / image / typed / simulated code. Updates the receipt session only."""
        return service.write(actor, DV.record_delivery_scan, {"shipmentId": shipment_id.strip().upper(),
                                                              "code": body.code})

    @r.delete("/deliveries/{shipment_id}/scans", tags=[TAG_RCV])
    def delivery_restart(shipment_id: str, actor: Actor = A):
        return service.write(actor, DV.clear_delivery_scans, shipment_id.strip().upper())

    @r.post("/deliveries/{shipment_id}/discrepancies", status_code=201, tags=[TAG_RCV])
    def delivery_discrepancy(shipment_id: str, body: DeliveryDiscrepancyRequest, actor: Actor = A):
        """Missing / damaged / incorrect / quantity / tampering report → alert + notifications. Moves nothing."""
        return service.write(actor, DV.report_delivery_discrepancy,
                             {**body.model_dump(), "shipmentId": shipment_id.strip().upper()})

    @r.post("/deliveries/{shipment_id}/confirm", tags=[TAG_RCV])
    def delivery_confirm(shipment_id: str, body: ConfirmDeliveryRequest, actor: Actor = A):
        """Full (or explicitly partial) receipt in ONE transaction. A full receipt completes the journey,
        archives the truck sensor, releases the truck; RTDB is updated afterwards (sequence-aware)."""
        sid = shipment_id.strip().upper()
        payload = {**body.model_dump(), "shipmentId": sid}
        early = _replay(actor, "confirm_delivery", payload)
        if early is not None:
            return {**early, "replayed": True}
        jid = service.read(actor, lambda ctx: (DV.journey_of(ctx, s) or {}).get("id")
                           if (s := ctx.shipment(sid)) is not None else None)
        eng = get_engine()
        if jid:
            with eng.lock_for(jid):  # no tick / command of this journey runs while the receipt commits
                e = eng.entries.get(jid)
                floor = e.state["sequence"] if e is not None else 0
                result = service.write(actor, lambda ctx, req: DV.confirm_delivery(ctx, req, floor), payload)
                synced = eng.complete_journey(jid, {**result["journey"], "status": "completed"}) \
                    if result.get("journeyCompleted") else True
        else:
            result = service.write(actor, DV.confirm_delivery, payload)
            synced = True
        from . import jobs

        jobs.wake()        # Stage 10: shipment / graph / compliance jobs were written in the receipt transaction
        return {**result, "realtimeSync": "written" if synced else "pending", "replayed": False}

    @r.post("/journeys/{journey_id}/sync-final", tags=[TAG_RCV])
    def sync_final(journey_id: str, actor: Actor = A):
        """Repair: re-projects a completed journey from Firestore to RTDB (never repeats the custody transfer)."""
        jid = journey_id.strip().upper()

        def check(ctx: Ctx):
            j = ctx.get("journeys", jid)
            s = ctx.shipment((j or {}).get("shipmentId"))
            return bool(j) and bool(s) and (ctx.actor.is_regulator or DV.is_receiver(ctx, s))

        if not service.read(actor, check):
            raise ApiError("not_found", "Journey not found.")
        return {"journeyId": jid, "realtimeSync": "written" if get_engine().sync_final(jid) else "pending"}

    # ------------------------------------------------------------------ quality hold (minimal)
    @r.get("/quality-holds", tags=[TAG_RCV])
    def holds(actor: Actor = A):
        """Cartons on the simulated quality hold (regulator: all; organisations: their own)."""
        return service.read(actor, DV.quality_holds)

    @r.post("/quality-holds/{package_id}/decision", tags=[TAG_RCV])
    def hold_decision(package_id: str, body: HoldDecisionRequest, actor: Actor = A):
        """Demo regulator disposition (release / keep on hold). Not an official CDSCO decision."""
        return service.write(actor, DV.decide_quality_hold, {**body.model_dump(), "packageId": package_id.strip().upper()})

    # ------------------------------------------------------------------ patients (pharmacy only)
    @r.get("/patients", tags=[TAG_RX])
    def patients(q: Optional[str] = Query(None, max_length=60), actor: Actor = A):
        return service.read(actor, DS.list_patients, q)

    @r.post("/patients", status_code=201, tags=[TAG_RX])
    def create_patient(body: CreatePatientRequest, actor: Actor = A):
        return service.write(actor, DS.create_patient, body.model_dump())

    @r.get("/patients/{patient_id}", tags=[TAG_RX])
    def patient(patient_id: str, actor: Actor = A):
        return service.read(actor, DS.patient_detail, patient_id)

    @r.patch("/patients/{patient_id}", tags=[TAG_RX])
    def update_patient(patient_id: str, body: UpdatePatientRequest, actor: Actor = A):
        return service.write(actor, DS.update_patient, {**body.model_dump(), "patientId": patient_id.strip().upper()})

    @r.post("/prescriptions/check", tags=[TAG_RX])
    def prescription_check(body: PrescriptionCheckRequest, actor: Actor = A):
        """Deterministic match against the synthetic registry (not a medical or government verification)."""
        return service.read(actor, DS.check_prescription, body.model_dump())

    @r.post("/identity-confirmations", status_code=201, tags=[TAG_RX])
    def identity(body: IdentityRequest, actor: Actor = A):
        """SIMULATED fingerprint confirmation – stores a flag-like event only, no biometric data."""
        return service.write(actor, DS.confirm_identity, body.model_dump())

    @r.get("/dispensing/stock", tags=[TAG_RX])
    def dispensing_stock(productId: str = Query(..., max_length=40), actor: Actor = A):  # noqa: N803
        return service.read(actor, DS.stock_options, productId)

    @r.post("/dispensing/preview", tags=[TAG_RX])
    def dispensing_preview(body: DispenseRequest, actor: Actor = A):
        """All checks, no change. ``canConfirm`` is true only with a matching identity confirmation."""
        return service.read(actor, DS.preview_dispensing, body.model_dump())

    @r.post("/dispensing", status_code=201, tags=[TAG_RX])
    def dispense(body: DispenseRequest, actor: Actor = A):
        """ONE transaction: dispensing record, carton units, prescription allowance, identity use, audit."""
        payload = body.model_dump()
        early = _replay(actor, "dispense", payload)
        if early is not None:
            return {**early, "replayed": True}
        try:
            res = service.write(actor, DS.dispense, payload)
        except ApiError as exc:
            if exc.code in ("exceeds_prescription", "prescription_expired", "wrong_patient", "identity_mismatch",
                            "prescription_ineligible", "prescription_exhausted"):
                _blocked_alert(actor, payload, exc)
            raise
        from . import jobs

        jobs.wake()        # Stage 10: pharmacy-week job written in the dispensing transaction
        return {**res, "replayed": False}

    def _blocked_alert(actor: Actor, payload: dict, exc: ApiError) -> None:
        """Surveillance record of a blocked dispensing attempt (separate small transaction, de-duplicated)."""
        from .documents import raise_alert

        def op(ctx: Ctx):
            org = ctx.org(actor.organizationId) or {}
            day = ctx.now().strftime("%Y%m%d")
            raise_alert(ctx, dedupe_key=f"dispense_blocked:{payload['prescriptionId']}:{exc.code}:{day}",
                        title="Dispensing blocked (rule-based demo check)",
                        description=f"{exc.message} Prescription {payload['prescriptionId']} (fictional).",
                        severity="high" if exc.code in ("wrong_patient", "identity_mismatch") else "medium",
                        entity_type="prescription", entity_id=str(payload["prescriptionId"]).upper(),
                        org_ids=[org.get("id")], driver_ids=[], state_code=org.get("stateCode"),
                        category="prescription", extra={"ruleBased": True})

        try:
            service.write(actor, lambda ctx, _req: op(ctx), {})
        except Exception as e:  # noqa: BLE001 – the refusal itself is what matters
            log.warning("blocked-dispensing alert not recorded: %s", e)

    # ------------------------------------------------------------------ inventory detail + traceability
    @r.get("/inventory/cartons", tags=[TAG_TRACE])
    def carton_inventory(actor: Actor = A):
        """Every carton in the organisation's custody (plus its incoming cartons), with derived states."""
        return service.read(actor, _carton_inventory)

    @r.get("/packages/{package_id}/trace", tags=[TAG_TRACE])
    def trace(package_id: str, actor: Actor = A):
        """Lifecycle of one carton (same QR identity across both journeys and dispensing)."""
        return found(service.read(actor, _trace, package_id.strip().upper()), "Carton")

    return r


def _carton_view(ctx: Ctx, p: dict) -> dict:
    b = ctx.batch(p["batchId"])
    expired = p["state"] == "expired" or (b is not None and not b["expiresAt"] > ctx.now())
    return {"package": project("packages", p), "batch": project("batches", b),
            "product": project("products", ctx.product((b or {}).get("productId"))),
            "facility": project("facilities", ctx.facility(p["custodianId"])) if p["custodianType"] == "facility" else None,
            "opened": p["remainingUnits"] < p["initialUnits"], "expired": expired,
            "allocated": p["id"] in ctx.committed_package_ids()}


def _carton_inventory(ctx: Ctx) -> dict:
    v = ctx.actor
    if v.role == "driver":
        raise ApiError("forbidden", "Drivers see their cartons in the pickup manifest.")
    own = [f["id"] for f in ctx.data.all("facilities")] if v.is_regulator else \
        [f["id"] for f in ctx.facilities_of(v.organizationId)]
    held = [p for p in ctx.data.all("packages") if p["custodianType"] == "facility" and p["custodianId"] in own]
    incoming = []
    for s in ctx.data.all("shipments"):
        if s["destinationFacilityId"] in own and s["status"] in ("assigned", "pickup_pending", "in_transit",
                                                                  "awaiting_receipt", "partially_received"):
            for pid in s["packageIds"]:
                if pid not in (s.get("receivedPackageIds") or []):
                    p = ctx.package(pid)
                    if p:
                        incoming.append({**_carton_view(ctx, p), "shipmentId": s["id"], "shipmentStatus": s["status"]})
    rows = [_carton_view(ctx, p) for p in held]
    rows.sort(key=lambda x: (x["batch"]["expiresAt"], x["batch"]["id"], x["package"]["id"]))
    return {"cartons": rows, "incoming": sorted(incoming, key=lambda x: x["package"]["id"])}


def _trace(ctx: Ctx, package_id: str) -> dict | None:
    v = ctx.actor
    p = ctx.package(package_id) or (ctx.package(ctx.data.get("qr_registry", package_id)["packageId"])
                                     if ctx.data.get("qr_registry", package_id) else None)
    if p is None:
        return None
    b = ctx.batch(p["batchId"])
    ships = sorted(ctx.data.where("shipments", "packageIds", "array_contains", p["id"]), key=lambda s: s["id"])
    involved = {b["manufacturerId"], p["ownerOrgId"]}
    for s in ships:
        for fid in (s["sourceFacilityId"], s["destinationFacilityId"]):
            involved.add((ctx.facility(fid) or {}).get("organizationId"))
    if not v.is_regulator and v.organizationId not in involved:
        return None
    steps = [{"kind": "manufactured", "at": b.get("manufacturedAt"), "label": f"Batch {b['batchNumber']} manufactured",
              "organizationId": b["manufacturerId"]}]
    for s in ships:
        j = DV.journey_of(ctx, s)
        src, dst = ctx.facility(s["sourceFacilityId"]), ctx.facility(s["destinationFacilityId"])
        steps.append({"kind": "shipment", "shipmentId": s["id"], "leg": s["leg"], "status": s["status"],
                      "from": src["name"], "to": dst["name"], "journeyId": (j or {}).get("id"),
                      "journeyStatus": (j or {}).get("status"), "pickedUpAt": s.get("pickedUpAt") or s.get("dispatchedAt"),
                      "arrivedAt": s.get("arrivedAt"), "receivedAt": s.get("receivedAt") if p["id"] in
                      (s.get("receivedPackageIds") or []) else None})
    dsp = sorted(ctx.data.where("dispensing", "packageId", "==", p["id"]), key=lambda d: d["dispensedAt"])
    show_patient = v.role == "pharmacy" and p["ownerOrgId"] == v.organizationId
    for d in dsp:
        steps.append({"kind": "dispensed", "at": d["dispensedAt"], "units": d["units"],
                      "dispensingRef": d.get("dispensingRef"), "prescriptionId": d.get("prescriptionId"),
                      "patientRef": d.get("patientRef"), "patientId": d.get("patientId") if show_patient else None})
    return {"package": project("packages", p), "batch": project("batches", b),
            "product": project("products", ctx.product(b["productId"])), "steps": steps,
            "conservation": {"initialUnits": p["initialUnits"], "remainingUnits": p["remainingUnits"],
                             "dispensedUnits": p["initialUnits"] - p["remainingUnits"],
                             "recordedDispensingUnits": sum(d["units"] for d in dsp)},
            "ledgerStatus": "not_integrated", "ledgerTxRef": None}
