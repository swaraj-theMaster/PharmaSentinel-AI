"""Record projections: stored Firestore documents → API JSON (contract field names).

Firestore documents carry the same camelCase names as the API. These lists
decide exactly which fields each record exposes, so internal bookkeeping never
leaks into responses. Timestamps stay ``datetime`` here and are rendered as
ISO-8601 UTC strings by :func:`to_wire`.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .clock import UTC

LEDGER = ["ledgerStatus", "ledgerTxRef"]

FIELDS: dict[str, list[str]] = {
    "users": ["uid", "role", "displayName", "email", "status", "organizationId", "driverId", "phone", "isDemoAccount"],
    "organizations": ["id", "name", "type", "registrationRef", "stateCode", "city", "status"],
    "facilities": ["id", "organizationId", "name", "stateCode", "city", "capacityCartons"],
    "drivers": ["id", "userId", "displayName", "demoLicenseRef", "verificationStatus", "available", "truckId", "stateCode"],
    "trucks": ["id", "driverId", "registrationNo", "vehicleType", "capacityCartons", "available", "activeShipmentId", "refrigerated"],
    "storage_profiles": ["id", "label", "minTempC", "maxTempC", "minHumidityPct", "maxHumidityPct"],
    "products": ["id", "manufacturerId", "name", "category", "strength", "form", "shelfLifeDays", "prescriptionRequired", "storageProfileId",
                 "status", "productCode", "unitsPerCarton", "specVersion"],  # Stage 11 (additive)
    "batches": [
        "id", "productId", "manufacturerId", "batchNumber", "manufacturedAt", "expiresAt", "totalUnits",
        "cartonCount", "status", "plannedWarehouseFacilityId", "qrPayload", "ledgerStatus", "ledgerTxRef",
        "createdAt", "createdBy",
        "productSpec",  # Stage 11
    ],
    "packages": ["id", "batchId", "qrId", "initialUnits", "remainingUnits", "ownerOrgId", "custodianType", "custodianId", "state", *LEDGER,
                 # Stage 7 (additive): unit accounting + simulated quality hold
                 "dispensedUnits", "openedAt", "exhaustedAt", "custodyChangedAt", "lastReceivedShipmentId",
                 "holdKind", "holdReason", "heldAt", "holdShipmentId", "holdJourneyId", "holdAlertIds",
                 "holdDecision", "holdReleasedAt",
                 # Stage 10 (additive): authorised demo hold from an investigation, quality-review flag
                 "holdCaseId", "qualityReviewFlag", "writtenOffUnits", "writtenOffAt", "lossDisposition"],
    "orders": [
        "id", "buyerOrgId", "sellerOrgId", "destinationFacilityId", "status", "requestedAt", "acceptedAt",
        "requestedBy", "decidedBy", "decisionNote", "reservationId", *LEDGER,
        "completedAt",  # Stage 7
        "lossUnits",  # Stage 11
    ],
    "order_items": ["productId", "requestedUnits", "approvedUnits", "receivedUnits", "writtenOffUnits"],
    "transport_requests": [
        "id", "orderId", "sourceFacilityId", "destinationFacilityId", "totalCartons", "remainingCartons",
        "status", "createdAt", "packageIds", "requiresColdChain", "leg", *LEDGER,
    ],
    "allocations": ["id", "requestId", "driverId", "truckId", "packageIds", "acceptedAt", "idempotencyKey", "status", *LEDGER,
                    "pickedUpAt", "completedAt"],
    "shipments": [
        "id", "leg", "sourceFacilityId", "destinationFacilityId", "status", "packageIds", "receivedPackageIds",
        "orderId", "allocationId", "driverId", "truckId", "dispatchedAt", "expectedAt", "receivedAt", "createdBy", *LEDGER,
        # Stage 5 (additive)
        "pickupStartedAt", "pickedUpAt", "journeyId", "arrivedAt",
        "receivedBy",  # Stage 7
        "writtenOffPackageIds", "lossCaseId",  # Stage 11
    ],
    "reservations": ["id", "orderId", "facilityId", "packageIds", "units", "status", "createdAt", "createdBy", *LEDGER,
                     "consumedPackageIds", "consumedAt"],
    "supply_links": ["sellerOrgId", "buyerOrgId", "active"],
    "journeys": [
        "id", "shipmentId", "routeId", "driverId", "truckId", "status", "progressPct", "speedKph",
        "clockMultiplier", "trackingActive", "offRoute", "sequence", "updatedAt", "startedAt", "endedAt",
        # Stage 5 (additive)
        "allocationId", "sourceFacilityId", "destinationFacilityId", "leg", "pickedUpAt", "simulated",
        # Stage 6 (additive)
        "simulatorVersion", "arrivedAt",
        "completedAt",  # Stage 7
    ],
    "alerts": [
        "id", "title", "description", "category", "severity", "status", "entityType", "entityId",
        "organizationIds", "driverIds", "stateCode", "raisedAt", "dedupeKey",
        # Stage 6 (additive)
        "conditionEndedAt", "journeyId", "ruleBased",
        "shipmentId", "packageIds",  # Stage 7
    ],
    "notifications": ["id", "recipientUid", "message", "targetRoute", "read", "createdAt", "alertId"],
    "audit_logs": ["id", "actorLabel", "action", "entityType", "entityId", "occurredAt", "organizationIds", "driverIds"],
    "documents": [
        "id", "ownerId", "type", "number", "status", "submittedAt", "expiresAt",
        # Stage 4 (additive)
        "ownerType", "typeCode", "issuingAuthority", "issuedAt", "fileName", "mimeType", "sizeBytes", "sha256",
        "pages", "uploadedAt", "uploadedBy", "uploadedByLabel", "reviewDecision", "reviewRemarks", "reviewedBy",
        "reviewedByLabel", "reviewedAt", "reviewStartedAt", "version", "replacesDocumentId", "replacedByDocumentId",
        "verificationPolicy", "verified",
    ],
    "iot_devices": ["deviceId", "label", "temperatureC", "humidityPct", "heartbeatAt", "storageProfileId", "facilityId", "shipmentId"],
    "dispensing": ["id", "pharmacyOrgId", "batchId", "productId", "units", "dispensedAt", "prescriptionRef", "identityMode",
                   # Stage 7 (additive)
                   "packageId", "patientId", "patientRef", "referralId", "prescriptionId", "identityConfirmationId",
                   "dispensingRef", "dispensedBy", "remainingCartonUnits", "remainingPrescriptionUnits",
                   "dosageText", *LEDGER],
    # Stage 7 – synthetic patient records (fictional only)
    "patients": ["id", "displayName", "pharmacyOrgId", "referralIds", "status", "createdAt", "createdBy",
                 "updatedAt", "patientRef", "synthetic"],
    "referrals": ["id", "patientId", "issuerRef", "issuedAt", "status", "pharmacyOrgId", "synthetic"],
    "prescriptions": ["id", "patientId", "referralId", "prescriberRef", "productId", "authorizedUnits",
                      "dispensedUnits", "issuedAt", "validUntil", "status", "dosageText", "pharmacyOrgId",
                      "synthetic", "caseLabel"],
    "identity_confirmations": ["id", "patientId", "referralId", "prescriptionId", "pharmacyOrgId", "mode",
                               "confirmedBy", "confirmedAt", "expiresAt", "usedByDispensingId", "usedAt"],
}

# Fields that are lists and default to [] when absent.
LIST_DEFAULTS = {"packageIds", "receivedPackageIds", "organizationIds", "driverIds", "consumedPackageIds",
                 "holdAlertIds", "referralIds"}
BOOL_DEFAULTS = {"requiresColdChain": False, "refrigerated": False, "isDemoAccount": False, "read": False,
                 "verified": False}


def project(col: str, doc: dict | None) -> dict | None:
    if doc is None:
        return None
    out: dict[str, Any] = {}
    for f in FIELDS[col]:
        if f in doc:
            out[f] = doc[f]
        elif f in LIST_DEFAULTS:
            out[f] = []
        elif f in BOOL_DEFAULTS:
            out[f] = BOOL_DEFAULTS[f]
        else:
            out[f] = None
    if col == "batches":
        out["qrPayload"] = doc.get("qrPayload") or doc["id"]
        out["ledgerStatus"] = doc.get("ledgerStatus", "not_integrated")
    if "ledgerStatus" in out and out["ledgerStatus"] is None:
        out["ledgerStatus"] = "not_integrated"  # older records without the field: never invent a ledger state
    if col == "transport_requests" and out.get("leg") is None:
        out["leg"] = "warehouse_to_distributor"
    if col == "order_items" and out.get("writtenOffUnits") is None:
        # Stage 11: only order lines touched by a regulator loss decision carry this field; unchanged lines keep
        # exactly the earlier record shape (the Dart seed golden and earlier API fixtures have no such key).
        out.pop("writtenOffUnits", None)
    return out


def iso(dt: datetime) -> str:
    """UTC ISO-8601 with milliseconds and a Z suffix, e.g. 2026-11-28T04:30:00.000Z."""
    u = dt.astimezone(UTC)
    return u.strftime("%Y-%m-%dT%H:%M:%S.") + f"{u.microsecond // 1000:03d}Z"


def to_wire(value: Any) -> Any:
    """Recursively converts datetimes to ISO strings (JSON-ready)."""
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: to_wire(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_wire(v) for v in value]
    return value
