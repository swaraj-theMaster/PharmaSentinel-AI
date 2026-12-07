"""Stage 5 routes: driver pickup (manifest, scans, discrepancies, confirmation) and journeys.

Authorisation: every pickup action needs an ACTIVE driver account that owns the
shipment's allocation (others get 404). The pickup view is also readable by the
source / destination organisations, the batches' manufacturers and the
regulator (read-only). Journey reads follow the same rule.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from . import pickup as P
from . import schemas as S
from .auth import active_actor
from .errors import ApiError
from .operations import Actor

log = logging.getLogger("pharmasentinel")


def sync_journey_snapshot(journey: dict) -> bool:
    """Writes the initial Realtime Database snapshot /journeys/{id}/live (Stage 6 prep).

    Firestore is authoritative; RTDB cannot join a Firestore transaction, so this
    runs AFTER the commit and is idempotent (it writes the same values every
    time). If it fails, the response says ``realtimeSnapshot: "pending"`` and
    ``python -m seed sync-journeys`` (or the next pickup read) repairs it."""
    try:
        from firebase_admin import db as rtdb

        from .firebase import admin_app
        from .records import to_wire

        ref = rtdb.reference(f"/journeys/{journey['id']}/live", app=admin_app())
        current = ref.get()
        # Stage 6: never replace a newer live state (higher sequence) with an older record.
        if isinstance(current, dict) and int(current.get("sequence") or 0) > int(journey.get("sequence") or 0):
            return True
        ref.set(to_wire({**journey, "simulated": True}))
        return True
    except Exception as exc:  # noqa: BLE001 – recoverable, Firestore already committed
        log.warning("Realtime Database snapshot for %s not written: %s", journey.get("id"), exc)
        return False


def build_router(service) -> APIRouter:
    r = APIRouter()
    A = Depends(active_actor)

    def found(value, what):
        if value is None:
            raise ApiError("not_found", f"{what} not found.")
        return value

    def same(body_id, path_id):
        if body_id not in (None, "", path_id):
            raise ApiError("validation_failed", "shipmentId in the body does not match the URL.")
        return path_id

    def _precheck(actor: Actor, payload: dict):
        """Fast answer for repeats, outside the transaction (the transaction stays the
        authority): same request ID → the stored answer; already picked up → 409."""
        from .firebase import db
        from .operations import _fingerprint, idempotency_doc_id

        hit = db().collection("idempotency_keys").document(
            idempotency_doc_id("confirm_pickup", actor.uid, payload["clientRequestId"])).get()
        if hit.exists:
            h = hit.to_dict()
            if h.get("fingerprint") != _fingerprint(payload):
                raise ApiError("idempotency_conflict", "This request ID was already used for a different request.")
            return h["response"]  # stored answer of the first successful confirmation
        snap = db().collection("shipments").document(payload["shipmentId"]).get()
        s = snap.to_dict() if snap.exists else None
        if s is not None and s.get("driverId") == actor.driverId and s.get("status") not in P.PICKUP_STATES:
            raise ApiError("already_picked_up", f"{s['id']} was already picked up.")
        return None

    @r.get("/pickups/{shipment_id}", response_model=S.PickupViewOut, tags=["L. pickup"])
    def pickup(shipment_id: str, actor: Actor = A):
        """Manifest + pickup scan session of one driver job (from the allocation and shipment records)."""
        return found(service.read(actor, P.pickup_view, shipment_id.strip().upper()), "Pickup job")

    @r.post("/pickups/{shipment_id}/scans", response_model=S.PickupScanResponse, tags=["L. pickup"])
    def scan(shipment_id: str, body: S.PickupScanRequest, actor: Actor = A):
        """Validates one camera / image / typed code. Updates the scan session only – never custody."""
        sid = same(body.shipmentId, shipment_id.strip().upper())
        return service.write(actor, P.record_pickup_scan, {"shipmentId": sid, "code": body.code})

    @r.delete("/pickups/{shipment_id}/scans", response_model=S.PickupViewOut, tags=["L. pickup"])
    def restart(shipment_id: str, actor: Actor = A):
        """Starts the unconfirmed scan session again (attempt history is kept)."""
        return service.write(actor, P.clear_pickup_scans, shipment_id.strip().upper())

    @r.post("/pickups/{shipment_id}/discrepancies", response_model=S.PickupDiscrepancyResponse, status_code=201,
            tags=["L. pickup"])
    def discrepancy(shipment_id: str, body: S.PickupDiscrepancyRequest, actor: Actor = A):
        """Reports missing / damaged / mismatched / unavailable cartons. Releases or reassigns nothing."""
        payload = body.model_dump()
        payload["shipmentId"] = same(body.shipmentId, shipment_id.strip().upper())
        return service.write(actor, P.report_discrepancy, payload)

    @r.post("/pickups/{shipment_id}/confirm", response_model=S.ConfirmPickupResponse, tags=["L. pickup"])
    def confirm(shipment_id: str, body: S.ConfirmPickupRequest, actor: Actor = A):
        """Full pickup in one transaction: custody → driver, shipment in_transit, one journey (ready)."""
        payload = body.model_dump()
        payload["shipmentId"] = same(body.shipmentId, shipment_id.strip().upper())
        early = _precheck(actor, payload)
        if early is not None:
            return early
        result = service.write(actor, P.confirm_pickup, payload)
        j = result["journey"]
        full = service.read(actor, lambda ctx: ctx.get("journeys", j["id"]))
        result = {**result, "realtimeSnapshot": "written" if full and sync_journey_snapshot(full) else "pending"}
        return result

    @r.get("/journeys/{journey_id}", response_model=S.JourneyDetailOut, tags=["L. pickup"])
    def journey(journey_id: str, actor: Actor = A):
        return found(service.read(actor, P.journey_view, journey_id), "Journey")

    return r
