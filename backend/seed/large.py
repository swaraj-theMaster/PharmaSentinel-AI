"""Larger synthetic test-data mode (seed version ``stage3-large-v1``).

Starts from the exact baseline and adds deterministic, clearly fictional
records (``random.Random(seed)``): more batches and cartons in three
consistent situations (at the plant, dispatched, received at the
warehouse), more pending distributor requests in whole cartons, and more
driver/truck pairs with their own demo logins. The result passes the same
validator as the baseline. Nothing here is real.
"""

from __future__ import annotations

import random
from datetime import timedelta

from app.clock import DEMO_NOW, UTC, date_only

from .baseline import DEMO_PASSWORD, build_baseline, derive_support_records

LARGE_VERSION = "stage3-large-v1"


def build_large(scale: int = 3, seed: int = 20261128, anchor=DEMO_NOW) -> dict[str, list[dict]]:
    if scale < 1 or scale > 50:
        raise ValueError("scale must be between 1 and 50")
    rng = random.Random(seed)
    col = build_baseline(anchor)

    def add(name, doc):
        lst = col.setdefault(name, [])
        lst.append({**doc, "seq": len(lst) + 1, "synthetic": True})

    products = {p["id"]: p for p in col["products"]}
    next_batch = len(col["batches"]) + 1
    next_pkg = len(col["packages"]) + 1
    next_shp = len(col["shipments"]) + 1
    next_evt = len(col["audit_logs"]) + 1
    next_ord = len(col["orders"]) + 1
    warehouse_stock = 0

    for _ in range(scale * 4):
        bid = f"BAT-{next_batch:02d}"
        next_batch += 1
        product = products[rng.choice(sorted(products))]
        cartons = rng.randint(4, 16)
        size = rng.choice([50, 100, 100, 100, 200])
        mfg = date_only(anchor - timedelta(days=rng.randint(5, 200)))
        exp = mfg + timedelta(days=product["shelfLifeDays"] - rng.randint(0, 60))
        situation = rng.choice(["plant", "plant", "dispatched", "received", "received"])
        status = {"plant": "created", "dispatched": "dispatched", "received": "at_warehouse"}[situation]
        prefix = {"PRD-01": "TRM", "PRD-02": "INS", "PRD-03": "ALP"}[product["id"]]
        add("batches", {
            "id": bid, "productId": product["id"], "manufacturerId": "ORG-M01",
            "batchNumber": f"{prefix}-SYN-{next_batch - 1:03d}", "manufacturedAt": mfg, "expiresAt": exp,
            "totalUnits": cartons * size, "cartonCount": cartons, "status": status, "plannedWarehouseFacilityId": "FAC-W01",
            "qrPayload": bid, "ledgerStatus": "not_integrated", "ledgerTxRef": None,
            "createdAt": mfg + timedelta(hours=9), "createdBy": "USR-M01",
        })
        pkg_ids = [f"PKG-{n:03d}" for n in range(next_pkg, next_pkg + cartons)]
        next_pkg += cartons
        sid = None
        if situation != "plant":
            sid = f"SHP-{next_shp:02d}"
            next_shp += 1
            dispatched = mfg + timedelta(days=1)
            add("shipments", {
                "id": sid, "leg": "manufacturer_to_warehouse", "sourceFacilityId": "FAC-M01",
                "destinationFacilityId": "FAC-W01", "status": "in_transit" if situation == "dispatched" else "received",
                "packageIds": pkg_ids, "receivedPackageIds": pkg_ids if situation == "received" else [],
                "orderId": None, "allocationId": None, "driverId": None, "truckId": None,
                "dispatchedAt": dispatched, "expectedAt": dispatched + timedelta(days=1),
                "receivedAt": dispatched + timedelta(days=1) if situation == "received" else None,
                "createdBy": "USR-M01", "ledgerStatus": "not_integrated", "ledgerTxRef": None,
            })
        for pid in pkg_ids:
            if situation == "plant":
                owner, ctype, cust, state = "ORG-M01", "facility", "FAC-M01", "available"
            elif situation == "dispatched":
                owner, ctype, cust, state = "ORG-M01", "shipment", sid, "in_transit"
            else:
                owner, ctype, cust = "ORG-W01", "facility", "FAC-W01"
                state = "available" if exp > anchor else "expired"
                if state == "available" and product["id"] == "PRD-01":
                    warehouse_stock += size
            add("packages", {"id": pid, "batchId": bid, "qrId": f"QR-{pid}", "initialUnits": size,
                             "remainingUnits": size, "ownerOrgId": owner, "custodianType": ctype, "custodianId": cust,
                             "state": state, "ledgerStatus": "not_integrated", "ledgerTxRef": None})
        add("audit_logs", {"id": f"EVT-{next_evt:02d}", "actorLabel": "Sentinel Demo Pharmaceuticals",
                           "action": f"Created batch {bid} ({cartons} cartons, synthetic test data)",
                           "entityType": "batch", "entityId": bid, "occurredAt": mfg + timedelta(hours=9),
                           "organizationIds": ["ORG-M01"], "driverIds": [], "actorUid": "USR-M01"})
        next_evt += 1

    # Extra driver / truck pairs with demo logins (driver7@demo.example …).
    first = len(col["drivers"]) + 1
    for n in range(first, first + scale * 2):
        did, tid, uid = f"DRV-{n:02d}", f"TRK-{n:02d}", f"USR-DRV{n:02d}"
        cap = rng.choice([2, 4, 6, 10, 20])
        cold = rng.random() < 0.4
        name = f"Synthetic Driver {n:02d} (demo)"
        add("users", {"uid": uid, "role": "driver", "displayName": name, "email": f"driver{n}@demo.example",
                      "status": "active", "organizationId": None, "driverId": did, "phone": None, "isDemoAccount": True,
                      "createdAt": anchor - timedelta(days=30), "createdBy": "seed", "demoGroup": "synthetic"})
        add("drivers", {"id": did, "userId": uid, "displayName": name, "demoLicenseRef": f"DEMO-DL-{n:04d}",
                        "verificationStatus": "submitted", "available": rng.random() < 0.85, "truckId": tid})
        add("trucks", {"id": tid, "driverId": did, "registrationNo": f"MH-{10 + n:02d}-DEMO-{n:04d}",
                       "vehicleType": "Refrigerated van" if cold else "Box truck", "capacityCartons": cap,
                       "available": True, "activeShipmentId": None, "refrigerated": cold})

    # Extra pending purchase requests (whole cartons of 100 units of PRD-01; no reservation yet).
    for k in range(scale):
        oid = f"ORD-{next_ord:02d}"
        next_ord += 1
        buyer, dest = rng.choice([("ORG-D01", "FAC-D01"), ("ORG-D02", "FAC-D02")])
        units = 100 * rng.randint(1, 3)
        add("orders", {"id": oid, "buyerOrgId": buyer, "sellerOrgId": "ORG-W01", "destinationFacilityId": dest,
                       "status": "pending", "requestedAt": anchor - timedelta(hours=k + 1), "acceptedAt": None,
                       "requestedBy": "USR-D01" if buyer == "ORG-D01" else "ORG-D02 buyer (no demo login)",
                       "decidedBy": None, "decisionNote": None, "reservationId": None, "itemCount": 1,
                       "ledgerStatus": "not_integrated", "ledgerTxRef": None})
        add("order_items", {"id": f"{oid}-1", "orderId": oid, "lineNo": 1, "productId": "PRD-01",
                            "requestedUnits": units, "approvedUnits": 0, "receivedUnits": 0})

    derive_support_records(col)
    return col


def large_auth_accounts(col) -> list[dict]:
    return [{"uid": u["uid"], "email": u["email"], "password": DEMO_PASSWORD, "displayName": u["displayName"]}
            for u in col["users"] if u.get("isDemoAccount")]


__all__ = ["build_large", "large_auth_accounts", "LARGE_VERSION", "UTC"]
