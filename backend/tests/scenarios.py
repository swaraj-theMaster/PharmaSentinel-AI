"""Extra test datasets (Python versions of the Dart fixtures in frontend/test/fixtures.dart)."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.clock import DEMO_NOW, UTC

from seed.baseline import DEMO_PASSWORD


def fifo_scenario(count: int = 100, capacities=(20,) * 6, cold: bool = False, request_id: str = "TRQ-90",
                  first_driver: int = 91, tag: str = "90") -> dict[str, list[dict]]:
    """An isolated, fully reserved transport request plus eligible drivers.

    BAT-<tag> with ``count`` 100-unit cartons reserved at FAC-W01 for ORD-<tag>
    (accepted, RSV-<tag>), transport request ``request_id`` open for all of
    them, and one available driver + truck (capacity from ``capacities``) per
    entry, each with an active demo login.
    """
    bid, oid, rid = f"BAT-{tag}", f"ORD-{tag}", f"RSV-{tag}"
    pkgs = [f"PKG-{tag}{n:03d}" for n in range(1, count + 1)]
    product = "PRD-02" if cold else "PRD-01"
    col: dict[str, list[dict]] = {
        "batches": [{"id": bid, "productId": product, "manufacturerId": "ORG-M01", "batchNumber": f"FIFO-{tag}",
                     "manufacturedAt": datetime(2026, 11, 1, tzinfo=UTC), "expiresAt": datetime(2028, 1, 1, tzinfo=UTC),
                     "totalUnits": count * 100, "cartonCount": count, "status": "at_warehouse",
                     "plannedWarehouseFacilityId": "FAC-W01", "qrPayload": bid, "ledgerStatus": "not_integrated",
                     "ledgerTxRef": None, "createdAt": None, "createdBy": None}],
        "packages": [{"id": p, "batchId": bid, "qrId": f"QR-{p}", "initialUnits": 100, "remainingUnits": 100,
                      "ownerOrgId": "ORG-W01", "custodianType": "facility", "custodianId": "FAC-W01",
                      "state": "reserved", "ledgerStatus": "not_integrated", "ledgerTxRef": None} for p in pkgs],
        "qr_registry": [{"id": f"QR-{p}", "qrId": f"QR-{p}", "packageId": p, "batchId": bid, "createdAt": None}
                        for p in pkgs],
        "orders": [{"id": oid, "buyerOrgId": "ORG-D01", "sellerOrgId": "ORG-W01", "destinationFacilityId": "FAC-D01",
                    "status": "accepted", "requestedAt": DEMO_NOW - timedelta(hours=3),
                    "acceptedAt": DEMO_NOW - timedelta(hours=2), "requestedBy": "USR-D01", "decidedBy": "USR-W01",
                    "decisionNote": None, "reservationId": rid, "itemCount": 1, "ledgerStatus": "not_integrated",
                    "ledgerTxRef": None}],
        "order_items": [{"id": f"{oid}-1", "orderId": oid, "lineNo": 1, "productId": product,
                         "requestedUnits": count * 100, "approvedUnits": count * 100, "receivedUnits": 0}],
        "reservations": [{"id": rid, "orderId": oid, "facilityId": "FAC-W01", "packageIds": pkgs, "units": count * 100,
                          "status": "active", "createdAt": DEMO_NOW - timedelta(hours=2), "createdBy": "USR-W01",
                          "ledgerStatus": "not_integrated", "ledgerTxRef": None}],
        "transport_requests": [{"id": request_id, "orderId": oid, "sourceFacilityId": "FAC-W01",
                                "destinationFacilityId": "FAC-D01", "totalCartons": count, "remainingCartons": count,
                                "status": "open", "createdAt": DEMO_NOW - timedelta(hours=2), "packageIds": pkgs,
                                "requiresColdChain": cold, "leg": "warehouse_to_distributor", "reservationId": rid,
                                "ledgerStatus": "not_integrated", "ledgerTxRef": None}],
        "drivers": [], "trucks": [], "users": [],
    }
    for i, cap in enumerate(capacities):
        n = first_driver + i
        did, tid, uid = f"DRV-{n}", f"TRK-{n}", f"USR-DRV{n}"
        col["users"].append({"uid": uid, "role": "driver", "displayName": f"Test Driver {n} (demo)",
                             "email": f"driver{n}@demo.example", "status": "active", "organizationId": None,
                             "driverId": did, "phone": None, "isDemoAccount": True, "demoGroup": "test"})
        col["drivers"].append({"id": did, "userId": uid, "displayName": f"Test Driver {n} (demo)",
                               "demoLicenseRef": f"DEMO-DL-{n:04d}", "verificationStatus": "submitted",
                               "available": True, "truckId": tid})
        col["trucks"].append({"id": tid, "driverId": did, "registrationNo": f"TS-{n:02d}-DEMO-{n:04d}",
                              "vehicleType": "Test truck", "capacityCartons": cap, "available": True,
                              "activeShipmentId": None, "refrigerated": True})
    return col


def accounts_for(col: dict[str, list[dict]]) -> list[dict]:
    return [{"uid": u["uid"], "email": u["email"], "password": DEMO_PASSWORD, "displayName": u["displayName"]}
            for u in col.get("users", [])]
