"""Deterministic Stage 2 baseline dataset (seed version ``stage3-baseline-v1``).

A faithful Python port of ``frontend/lib/mock_data/seed.dart``: the same
stable IDs, values, relationships and relative timestamps. Everything is
fictional and marked "demo". ``tests/test_seed.py`` proves equality with a
JSON export of the Dart seed (``tests/golden/stage2_seed.json``).

The Dart in-memory lists are mapped onto the Firestore collections of
docs/DATABASE_SCHEMA.md (orders → orders + order_items, shipments →
shipments + shipment_items, packages → packages + qr_registry, sensors →
iot_devices, activity → audit_logs). ``seq`` keeps the Stage 2 list order.
Passwords are never stored in Firestore – only in the Auth emulator.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.clock import DEMO_NOW, UTC

SEED_VERSION = "stage3-baseline-v1"
# Stage 4 adds document files, document metadata fields and the fictional
# reference registry on top of the unchanged Stage 3 baseline.
DOCUMENTS_VERSION = "stage4-documents-v1"
# Stage 7: fictional patients, referrals and prescriptions (additive upgrade: loader.upgrade_to_stage7)
STAGE7_VERSION = "stage7-dispensing-v1"
DEMO_PASSWORD = "DemoOnly123!"  # Local-only demo credential (Auth emulator). Never a real password.
UNITS_PER_CARTON = 100


def _utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def _pkg_range(a: int, b: int) -> list[str]:
    return [f"PKG-{n:03d}" for n in range(a, b + 1)]


def build_baseline(anchor: datetime = DEMO_NOW) -> dict[str, list[dict]]:
    """All baseline documents, keyed by collection. ``anchor`` is the demo "now"."""

    def ago(days=0, hours=0, minutes=0):
        return anchor - timedelta(days=days, hours=hours, minutes=minutes)

    def ahead(days=0):
        return anchor + timedelta(days=days)

    col: dict[str, list[dict]] = {}

    def add(name: str, *docs: dict) -> None:
        lst = col.setdefault(name, [])
        for d in docs:
            lst.append({**d, "seq": len(lst) + 1})

    # ------------------------------------------------------------ identity
    def user(uid, role, name, email, org=None, driver=None, phone=None):
        return {"uid": uid, "role": role, "displayName": name, "email": email, "status": "active",
                "organizationId": org, "driverId": driver, "phone": phone, "isDemoAccount": True,
                "createdAt": anchor - timedelta(days=60), "createdBy": "seed"}

    add("users",
        user("USR-M01", "manufacturer", "Asha Kulkarni (demo)", "manufacturer@demo.example", org="ORG-M01", phone="+91 90000 00001"),
        user("USR-W01", "warehouse", "Rahul Deshmukh (demo)", "warehouse@demo.example", org="ORG-W01", phone="+91 90000 00002"),
        user("USR-DRV01", "driver", "Imran Shaikh (demo)", "driver@demo.example", driver="DRV-01", phone="+91 90000 00003"),
        user("USR-D01", "distributor", "Priya Nair (demo)", "distributor@demo.example", org="ORG-D01", phone="+91 90000 00004"),
        user("USR-P01", "pharmacy", "Kavya Rao (demo)", "pharmacy@demo.example", org="ORG-P01", phone="+91 90000 00005"),
        user("USR-R01", "regulator", "Regulatory Officer (demo)", "regulator@demo.example"),
        user("USR-DRV02", "driver", "Sunil Patil (demo)", "driver2@demo.example", driver="DRV-02"),
        user("USR-DRV03", "driver", "Meena Iyer (demo)", "driver3@demo.example", driver="DRV-03"),
        user("USR-DRV04", "driver", "Arjun Singh (demo)", "driver4@demo.example", driver="DRV-04"),
        user("USR-DRV05", "driver", "Farah Khan (demo)", "driver5@demo.example", driver="DRV-05"),
        user("USR-DRV06", "driver", "Vikram Rao (demo)", "driver6@demo.example", driver="DRV-06"))
    for u in col["users"]:
        u["demoGroup"] = "main" if u["seq"] <= 6 else "extra_drivers"

    for seller, buyer in [("ORG-M01", "ORG-W01"), ("ORG-M02", "ORG-W01"), ("ORG-W01", "ORG-D01"),
                          ("ORG-W01", "ORG-D02"), ("ORG-D01", "ORG-P01"), ("ORG-D02", "ORG-P02")]:
        add("supply_links", {"id": f"{seller}__{buyer}", "sellerOrgId": seller, "buyerOrgId": buyer, "active": True})

    def org(oid, name, typ, ref, state, city, status="active"):
        return {"id": oid, "name": name, "type": typ, "registrationRef": ref, "stateCode": state, "city": city,
                "status": status}

    add("organizations",
        org("ORG-M01", "Sentinel Demo Pharmaceuticals", "manufacturer", "DEMO-MFG-0101", "MH", "Pune"),
        org("ORG-W01", "Western Demo Storage Hub", "warehouse", "DEMO-WH-0201", "MH", "Bhiwandi"),
        org("ORG-D01", "Deccan Demo Distributors", "distributor", "DEMO-WS-0301", "KA", "Bengaluru"),
        org("ORG-P01", "Demo Community Pharmacy", "pharmacy", "DEMO-RT-0401", "KA", "Mysuru"),
        org("ORG-M02", "Gujarat Demo Formulations", "manufacturer", "DEMO-MFG-0102", "GJ", "Ahmedabad"),
        org("ORG-D02", "Coromandel Demo Distributors", "distributor", "DEMO-WS-0302", "TN", "Chennai"),
        org("ORG-P02", "Capital Demo Pharmacy", "pharmacy", "DEMO-RT-0402", "DL", "New Delhi", "pending"))

    def fac(fid, org_id, name, state, city, cap):
        return {"id": fid, "organizationId": org_id, "name": name, "stateCode": state, "city": city,
                "capacityCartons": cap}

    add("facilities",
        fac("FAC-M01", "ORG-M01", "Pune Plant 1", "MH", "Pune", 500),
        fac("FAC-W01", "ORG-W01", "Bhiwandi Storage Hub", "MH", "Bhiwandi", 2000),
        fac("FAC-D01", "ORG-D01", "Bengaluru Depot", "KA", "Bengaluru", 800),
        fac("FAC-P01", "ORG-P01", "Mysuru Store", "KA", "Mysuru", 60),
        fac("FAC-M02", "ORG-M02", "Ahmedabad Plant", "GJ", "Ahmedabad", 400),
        fac("FAC-D02", "ORG-D02", "Chennai Depot", "TN", "Chennai", 600),
        fac("FAC-P02", "ORG-P02", "Connaught Place Store", "DL", "New Delhi", 40))

    def drv(did, uid, name, lic, status, available, truck):
        return {"id": did, "userId": uid, "displayName": name, "demoLicenseRef": lic, "verificationStatus": status,
                "available": available, "truckId": truck}

    add("drivers",
        drv("DRV-01", "USR-DRV01", "Imran Shaikh (demo)", "DEMO-DL-0001", "submitted", False, "TRK-01"),
        drv("DRV-02", "USR-DRV02", "Sunil Patil (demo)", "DEMO-DL-0002", "submitted", True, "TRK-02"),
        drv("DRV-03", "USR-DRV03", "Meena Iyer (demo)", "DEMO-DL-0003", "submitted", True, "TRK-03"),
        drv("DRV-04", "USR-DRV04", "Arjun Singh (demo)", "DEMO-DL-0004", "under_review", True, "TRK-04"),
        drv("DRV-05", "USR-DRV05", "Farah Khan (demo)", "DEMO-DL-0005", "submitted", True, "TRK-05"),
        drv("DRV-06", "USR-DRV06", "Vikram Rao (demo)", "DEMO-DL-0006", "submitted", False, "TRK-06"))

    def trk(tid, did, reg, vtype, cap, available=True, active=None, refrigerated=False):
        return {"id": tid, "driverId": did, "registrationNo": reg, "vehicleType": vtype, "capacityCartons": cap,
                "available": available, "activeShipmentId": active, "refrigerated": refrigerated}

    add("trucks",
        trk("TRK-01", "DRV-01", "MH-12-DEMO-0001", "Insulated box truck", 4, False, "SHP-01", True),
        trk("TRK-02", "DRV-02", "KA-01-DEMO-0002", "Box truck", 6),
        trk("TRK-03", "DRV-03", "MH-04-DEMO-0003", "Refrigerated van", 4, refrigerated=True),
        trk("TRK-04", "DRV-04", "MH-14-DEMO-0004", "Small delivery van", 2),
        trk("TRK-05", "DRV-05", "GJ-01-DEMO-0005", "Large refrigerated truck", 20, refrigerated=True),
        trk("TRK-06", "DRV-06", "KA-05-DEMO-0006", "Box truck", 10))

    # ------------------------------------------------------------ products
    add("storage_profiles",
        {"id": "SP-AMB", "label": "Ambient 15–25 °C, 30–60 % RH (illustrative)", "minTempC": 15.0, "maxTempC": 25.0,
         "minHumidityPct": 30.0, "maxHumidityPct": 60.0},
        {"id": "SP-COLD", "label": "Cold chain 2–8 °C, 30–65 % RH (illustrative)", "minTempC": 2.0, "maxTempC": 8.0,
         "minHumidityPct": 30.0, "maxHumidityPct": 65.0})

    def prd(pid, name, cat, strength, form, shelf, profile):
        return {"id": pid, "manufacturerId": "ORG-M01", "name": name, "category": cat, "strength": strength,
                "form": form, "shelfLifeDays": shelf, "prescriptionRequired": True, "storageProfileId": profile}

    add("products",
        prd("PRD-01", "Tramadol HCl 50 mg tablets", "Opioid analgesic (high-risk)", "50 mg", "Tablet", 730, "SP-AMB"),
        prd("PRD-02", "Insulin glargine 100 IU/mL", "Antidiabetic biologic (cold chain)", "100 IU/mL", "Injection vial",
            540, "SP-COLD"),
        prd("PRD-03", "Alprazolam 0.5 mg tablets", "Anxiolytic (high-risk)", "0.5 mg", "Tablet", 730, "SP-AMB"))

    # ------------------------------------------------------------ stock
    def bat(bid, pid, number, mfg, exp, cartons, status):
        return {"id": bid, "productId": pid, "manufacturerId": "ORG-M01", "batchNumber": number, "manufacturedAt": mfg,
                "expiresAt": exp, "totalUnits": cartons * UNITS_PER_CARTON, "cartonCount": cartons, "status": status,
                "plannedWarehouseFacilityId": "FAC-W01", "qrPayload": bid, "ledgerStatus": "not_integrated",
                "ledgerTxRef": None, "createdAt": None, "createdBy": None}

    add("batches",
        bat("BAT-01", "PRD-01", "TRM-2610-A", _utc(2026, 10, 5), _utc(2028, 10, 4), 12, "in_distribution"),
        bat("BAT-02", "PRD-02", "INS-2611-B", _utc(2026, 11, 20), _utc(2028, 5, 13), 6, "dispatched"),
        bat("BAT-03", "PRD-03", "ALP-2611-C", _utc(2026, 11, 22), _utc(2028, 11, 21), 5, "created"),
        bat("BAT-04", "PRD-01", "TRM-2512-Z", _utc(2025, 12, 10), _utc(2027, 1, 20), 4, "in_distribution"))

    def pkg(n, batch, owner, ctype, cust, state, remaining=UNITS_PER_CARTON):
        pid = f"PKG-{n:03d}"
        return {"id": pid, "batchId": batch, "qrId": f"QR-{pid}", "initialUnits": UNITS_PER_CARTON,
                "remainingUnits": remaining, "ownerOrgId": owner, "custodianType": ctype, "custodianId": cust,
                "state": state, "ledgerStatus": "not_integrated", "ledgerTxRef": None}

    for n in range(1, 5):  # on TRK-01 (custody: driver; owner still the warehouse until receipt)
        add("packages", pkg(n, "BAT-01", "ORG-W01", "driver", "DRV-01", "in_transit"))
    for n in range(5, 7):
        add("packages", pkg(n, "BAT-01", "ORG-W01", "facility", "FAC-W01", "reserved"))
    for n in range(7, 13):
        add("packages", pkg(n, "BAT-01", "ORG-W01", "facility", "FAC-W01", "available"))
    for n in range(13, 19):
        add("packages", pkg(n, "BAT-02", "ORG-M01", "shipment", "SHP-02", "in_transit"))
    for n in range(19, 24):
        add("packages", pkg(n, "BAT-03", "ORG-M01", "facility", "FAC-M01", "available"))
    add("packages", pkg(24, "BAT-04", "ORG-P01", "facility", "FAC-P01", "available", remaining=70))
    for n in range(25, 28):
        add("packages", pkg(n, "BAT-04", "ORG-D01", "facility", "FAC-D01", "available"))

    # ------------------------------------------------------------ logistics
    def order(oid, buyer, seller, dest, status, requested_at, accepted_at, by, product, req, appr, recv,
              reservation=None):
        return {"id": oid, "buyerOrgId": buyer, "sellerOrgId": seller, "destinationFacilityId": dest, "status": status,
                "requestedAt": requested_at, "acceptedAt": accepted_at, "requestedBy": by, "decidedBy": None,
                "decisionNote": None, "reservationId": reservation, "itemCount": 1,
                "ledgerStatus": "not_integrated", "ledgerTxRef": None,
                "_items": [{"productId": product, "requestedUnits": req, "approvedUnits": appr, "receivedUnits": recv}]}

    orders = [
        order("ORD-01", "ORG-D01", "ORG-W01", "FAC-D01", "partially_allocated", ago(days=2), ago(days=1, hours=20),
              "USR-D01", "PRD-01", 600, 600, 0),
        order("ORD-02", "ORG-P01", "ORG-D01", "FAC-P01", "completed", ago(days=21), ago(days=20), "USR-P01", "PRD-01",
              100, 100, 100),
        order("ORD-03", "ORG-P01", "ORG-D01", "FAC-P01", "pending", ago(hours=20), None, "USR-P01", "PRD-01", 200, 0, 0),
        order("ORD-04", "ORG-D01", "ORG-W01", "FAC-D01", "completed", _utc(2026, 1, 5), _utc(2026, 1, 6), "USR-D01",
              "PRD-01", 400, 400, 400),
        order("ORD-05", "ORG-D02", "ORG-W01", "FAC-D02", "pending", ago(hours=6), None,
              "ORG-D02 buyer (no demo login)", "PRD-01", 300, 0, 0),
    ]
    for o in orders:
        items = o.pop("_items")
        add("orders", o)
        for i, it in enumerate(items, start=1):
            add("order_items", {"id": f"{o['id']}-{i}", "orderId": o["id"], "lineNo": i, **it})

    def trq(rid, order_id, src, dst, total, remaining, status, created, pool, leg="warehouse_to_distributor",
            reservation=None):
        return {"id": rid, "orderId": order_id, "sourceFacilityId": src, "destinationFacilityId": dst,
                "totalCartons": total, "remainingCartons": remaining, "status": status, "createdAt": created,
                "packageIds": pool, "requiresColdChain": False, "leg": leg, "reservationId": reservation,
                "ledgerStatus": "not_integrated", "ledgerTxRef": None}

    add("transport_requests",
        trq("TRQ-01", "ORD-01", "FAC-W01", "FAC-D01", 6, 2, "partially_allocated", ago(days=1, hours=19),
            _pkg_range(1, 6), reservation="RSV-01"),
        trq("TRQ-02", "ORD-04", "FAC-W01", "FAC-D01", 4, 0, "filled", _utc(2026, 1, 6, 8), _pkg_range(24, 27),
            reservation="RSV-02"),
        trq("TRQ-03", "ORD-02", "FAC-D01", "FAC-P01", 1, 0, "filled", ago(days=20), ["PKG-024"],
            leg="distributor_to_pharmacy", reservation="RSV-03"))

    def rsv(rid, order_id, fac_id, pool, units, status, created, by):
        return {"id": rid, "orderId": order_id, "facilityId": fac_id, "packageIds": pool, "units": units,
                "status": status, "createdAt": created, "createdBy": by, "ledgerStatus": "not_integrated",
                "ledgerTxRef": None}

    add("reservations",
        rsv("RSV-01", "ORD-01", "FAC-W01", _pkg_range(1, 6), 600, "active", ago(days=1, hours=20), "USR-W01"),
        rsv("RSV-02", "ORD-04", "FAC-W01", _pkg_range(24, 27), 400, "consumed", _utc(2026, 1, 6), "USR-W01"),
        rsv("RSV-03", "ORD-02", "FAC-D01", ["PKG-024"], 100, "consumed", ago(days=20), "USR-D01"))

    def alc(aid, rid, pool, accepted, key, status):
        return {"id": aid, "requestId": rid, "driverId": "DRV-01", "truckId": "TRK-01", "packageIds": pool,
                "acceptedAt": accepted, "idempotencyKey": key, "status": status, "ledgerStatus": "not_integrated",
                "ledgerTxRef": None}

    add("allocations",
        alc("ALC-01", "TRQ-01", _pkg_range(1, 4), ago(days=1, hours=18), "demo-seed-ALC-01", "active"),
        alc("ALC-02", "TRQ-02", _pkg_range(24, 27), _utc(2026, 1, 6, 9), "demo-seed-ALC-02", "completed"),
        alc("ALC-03", "TRQ-03", ["PKG-024"], ago(days=19), "demo-seed-ALC-03", "completed"))

    def shp(sid, leg, src, dst, status, pool, received=(), order_id=None, alloc=None, driver=None, truck=None,
            dispatched=None, expected=None, received_at=None):
        return {"id": sid, "leg": leg, "sourceFacilityId": src, "destinationFacilityId": dst, "status": status,
                "packageIds": list(pool), "receivedPackageIds": list(received), "orderId": order_id,
                "allocationId": alloc, "driverId": driver, "truckId": truck, "dispatchedAt": dispatched,
                "expectedAt": expected, "receivedAt": received_at, "createdBy": None,
                "ledgerStatus": "not_integrated", "ledgerTxRef": None}

    shipments = [
        shp("SHP-01", "warehouse_to_distributor", "FAC-W01", "FAC-D01", "in_transit", _pkg_range(1, 4),
            order_id="ORD-01", alloc="ALC-01", driver="DRV-01", truck="TRK-01", dispatched=ago(hours=1, minutes=35),
            expected=ahead(days=1)),
        shp("SHP-02", "manufacturer_to_warehouse", "FAC-M01", "FAC-W01", "in_transit", _pkg_range(13, 18),
            dispatched=ago(hours=22), expected=ahead(days=1)),
        shp("SHP-03", "manufacturer_to_warehouse", "FAC-M01", "FAC-W01", "received", _pkg_range(1, 12),
            received=_pkg_range(1, 12), dispatched=_utc(2026, 10, 7), received_at=_utc(2026, 10, 8, 6)),
        shp("SHP-04", "manufacturer_to_warehouse", "FAC-M01", "FAC-W01", "received", _pkg_range(24, 27),
            received=_pkg_range(24, 27), dispatched=_utc(2025, 12, 14), received_at=_utc(2025, 12, 15, 7)),
        shp("SHP-05", "warehouse_to_distributor", "FAC-W01", "FAC-D01", "received", _pkg_range(24, 27),
            received=_pkg_range(24, 27), order_id="ORD-04", alloc="ALC-02", driver="DRV-01", truck="TRK-01",
            dispatched=_utc(2026, 1, 8, 5), received_at=_utc(2026, 1, 10, 9)),
        shp("SHP-06", "distributor_to_pharmacy", "FAC-D01", "FAC-P01", "received", ["PKG-024"], received=["PKG-024"],
            order_id="ORD-02", alloc="ALC-03", driver="DRV-01", truck="TRK-01", dispatched=ago(days=18, hours=4),
            received_at=ago(days=18)),
    ]
    for s in shipments:
        add("shipments", s)

    def jrn(jid, shipment, route, status, progress, speed, tracking, sequence, updated, started, ended=None):
        return {"id": jid, "shipmentId": shipment, "routeId": route, "driverId": "DRV-01", "truckId": "TRK-01",
                "status": status, "progressPct": float(progress), "speedKph": float(speed), "clockMultiplier": 1.0,
                "trackingActive": tracking, "offRoute": False, "sequence": sequence, "updatedAt": updated,
                "startedAt": started, "endedAt": ended}

    add("journeys",
        jrn("JRN-01", "SHP-01", "RTE-01", "moving", 42, 46, True, 128, ago(minutes=2), ago(hours=1, minutes=35)),
        jrn("JRN-02", "SHP-05", "RTE-01", "completed", 100, 0, False, 512, _utc(2026, 1, 10, 9), _utc(2026, 1, 8, 5),
            _utc(2026, 1, 10, 9)),
        jrn("JRN-03", "SHP-06", "RTE-02", "completed", 100, 0, False, 96, ago(days=18), ago(days=18, hours=4),
            ago(days=18)))

    # ------------------------------------------------------------ oversight
    def alt(aid, title, desc, cat, sev, status, etype, eid, orgs, state, raised, dedupe, drivers=()):
        return {"id": aid, "title": title, "description": desc, "category": cat, "severity": sev, "status": status,
                "entityType": etype, "entityId": eid, "organizationIds": list(orgs), "driverIds": list(drivers),
                "stateCode": state, "raisedAt": raised, "dedupeKey": dedupe}

    add("alerts",
        alt("ALT-01", "Shipment SHP-01 is running behind the demo schedule",
            "The simulated truck TRK-01 is about 20 minutes behind its planned progress on route RTE-01.",
            "delay", "medium", "open", "shipment", "SHP-01", ["ORG-W01", "ORG-D01", "ORG-M01"], "MH",
            ago(minutes=25), "delay:SHP-01", ["DRV-01"]),
        alt("ALT-02", "Humidity above illustrative limit in ambient store",
            "Simulated sensor DEV-W01-AMB reports 63 % RH; the illustrative limit for this storage profile is 60 % RH.",
            "storage", "medium", "open", "facility", "FAC-W01", ["ORG-W01"], "MH", ago(minutes=40),
            "storage:DEV-W01-AMB:humidity"),
        alt("ALT-03", "Batch BAT-04 expires within 60 days",
            "Batch TRM-2512-Z expires on 20 Jan 2027. Prefer it first when selecting stock (FEFO).",
            "expiry", "low", "open", "batch", "BAT-04", ["ORG-D01", "ORG-P01", "ORG-M01"], "KA", ago(days=1),
            "expiry:BAT-04"),
        alt("ALT-04", "Batch BAT-03 has not been dispatched",
            "Batch ALP-2611-C was created 6 days ago and has not been sent to a warehouse yet.",
            "pending_dispatch", "low", "open", "batch", "BAT-03", ["ORG-M01"], "MH", ago(hours=8),
            "pending_dispatch:BAT-03"),
        alt("ALT-05", "Sensor DEV-D01-AMB has not reported recently",
            "No simulated heartbeat for 48 minutes. The last known value is kept; the device is marked stale.",
            "device", "low", "acknowledged", "device", "DEV-D01-AMB", ["ORG-D01"], "KA", ago(minutes=33),
            "stale:DEV-D01-AMB"),
        alt("ALT-06", "Licence for Gujarat Demo Formulations expires in 20 days",
            "Demo manufacturing licence DEMO-MFG-LIC-0102 expires soon. Renewal evidence has not been submitted.",
            "certificate", "medium", "open", "document", "DOC-06", ["ORG-M02"], "GJ", ago(days=2),
            "certificate:DOC-06"),
        alt("ALT-07", "Duplicate carton scan rejected during receipt",
            "During receipt of SHP-05 carton PKG-025 was scanned twice; the duplicate was rejected and stock was "
            "counted once.",
            "scan_mismatch", "low", "resolved", "shipment", "SHP-05", ["ORG-W01", "ORG-D01"], "KA",
            _utc(2026, 1, 10, 9), "scan:SHP-05:PKG-025", ["DRV-01"]),
        alt("ALT-08", "Dispensing blocked: quantity exceeds prescription",
            "A requested quantity was larger than the remaining authorised amount on a fictional prescription. "
            "Dispensing was blocked. Patient details are restricted.",
            "prescription", "high", "open", "prescription", "RX-03", ["ORG-P01"], "KA", ago(hours=3),
            "rx_quantity:RX-03"),
        alt("ALT-09", "Route deviation reported for a Chennai delivery",
            "A simulated truck left its planned route for 6 minutes before returning. Flags are not proof of "
            "misconduct.",
            "route_deviation", "medium", "resolved", "shipment", "SHP-D02-07", ["ORG-D02"], "TN", ago(days=5),
            "route:SHP-D02-07"),
        alt("ALT-10", "Pharmacy registration awaiting documents",
            "Capital Demo Pharmacy registered but has not uploaded its retail licence.",
            "certificate", "low", "open", "organization", "ORG-P02", ["ORG-P02"], "DL", ago(days=3),
            "certificate:ORG-P02"))

    def doc(did, owner, typ, number, status, submitted, expires):
        return {"id": did, "ownerId": owner, "type": typ, "number": number, "status": status, "submittedAt": submitted,
                "expiresAt": expires, "verificationPolicy": "demo_policy_v1", "verified": False}

    add("documents",
        doc("DOC-01", "ORG-M01", "GMP certificate", "DEMO-GMP-0101", "under_review", ago(days=12), _utc(2028, 3, 31)),
        doc("DOC-02", "ORG-M01", "Manufacturing licence", "DEMO-MFG-LIC-0101", "submitted", ago(days=12),
            _utc(2029, 6, 30)),
        doc("DOC-03", "ORG-W01", "Storage / wholesale licence", "DEMO-WH-LIC-0201", "submitted", ago(days=10),
            _utc(2028, 12, 31)),
        doc("DOC-04", "ORG-D01", "Wholesale drug licence", "DEMO-WS-LIC-0301", "submitted", ago(days=9),
            _utc(2028, 9, 30)),
        doc("DOC-05", "ORG-P01", "Retail drug licence", "DEMO-RT-LIC-0401", "under_review", ago(days=7),
            _utc(2028, 7, 31)),
        doc("DOC-06", "ORG-M02", "Manufacturing licence", "DEMO-MFG-LIC-0102", "submitted", _utc(2024, 12, 1),
            ahead(days=20)),
        doc("DOC-07", "DRV-01", "Driving licence (demo reference)", "DEMO-DL-0001", "submitted", ago(days=30),
            _utc(2030, 2, 28)))

    def dev(did, label, t, h, beat, profile, facility=None, shipment=None):
        return {"deviceId": did, "label": label, "temperatureC": t, "humidityPct": h, "heartbeatAt": beat,
                "storageProfileId": profile, "facilityId": facility, "shipmentId": shipment, "simulated": True}

    add("iot_devices",
        dev("DEV-W01-AMB", "Ambient store – Bhiwandi", 22.4, 63.0, ago(minutes=1), "SP-AMB", facility="FAC-W01"),
        dev("DEV-W01-COLD", "Cold room – Bhiwandi", 5.1, 48.0, ago(minutes=1), "SP-COLD", facility="FAC-W01"),
        dev("DEV-TRK-01", "Truck TRK-01 cargo box", 21.8, 55.0, ago(minutes=2), "SP-AMB", shipment="SHP-01"),
        dev("DEV-D01-AMB", "Ambient store – Bengaluru", 24.1, 52.0, ago(minutes=48), "SP-AMB", facility="FAC-D01"))

    def dsp(did, units, when, rx):
        return {"id": did, "pharmacyOrgId": "ORG-P01", "batchId": "BAT-04", "productId": "PRD-01", "units": units,
                "dispensedAt": when, "prescriptionRef": rx, "identityMode": "simulated"}

    add("dispensing", dsp("DSP-01", 10, ago(days=16), "RX-01"), dsp("DSP-02", 6, ago(days=12), "RX-02"),
        dsp("DSP-03", 8, ago(days=7), "RX-01"), dsp("DSP-04", 6, ago(days=2), "RX-02"))

    def evt(eid, actor, action, etype, entity, when, orgs, drivers=()):
        return {"id": eid, "actorLabel": actor, "action": action, "entityType": etype, "entityId": entity,
                "occurredAt": when, "organizationIds": list(orgs), "driverIds": list(drivers), "actorUid": None}

    M, W, Dd, P = "Sentinel Demo Pharmaceuticals", "Western Demo Storage Hub", "Deccan Demo Distributors", "Demo Community Pharmacy"
    add("audit_logs",
        evt("EVT-01", M, "Dispatched batch BAT-04 (4 cartons) to Bhiwandi Storage Hub", "shipment", "SHP-04",
            _utc(2025, 12, 14), ["ORG-M01", "ORG-W01"]),
        evt("EVT-02", W, "Confirmed receipt of BAT-04 (4 cartons)", "shipment", "SHP-04", _utc(2025, 12, 15, 7),
            ["ORG-M01", "ORG-W01"]),
        evt("EVT-03", Dd, "Confirmed receipt of SHP-05 (4 cartons of BAT-04)", "shipment", "SHP-05",
            _utc(2026, 1, 10, 9), ["ORG-W01", "ORG-D01", "ORG-M01"], ["DRV-01"]),
        evt("EVT-04", W, "Confirmed receipt of BAT-01 (12 cartons)", "shipment", "SHP-03", _utc(2026, 10, 8, 6),
            ["ORG-M01", "ORG-W01"]),
        evt("EVT-05", P, "Confirmed receipt of SHP-06 (1 carton of BAT-04)", "shipment", "SHP-06", ago(days=18),
            ["ORG-D01", "ORG-P01", "ORG-M01"], ["DRV-01"]),
        evt("EVT-06", P, "Recorded 6 units dispensed (simulated identity check)", "dispensing", "DSP-04", ago(days=2),
            ["ORG-P01"]),
        evt("EVT-07", M, "Created batch BAT-02 (6 cartons, insulin glargine)", "batch", "BAT-02", ago(days=8),
            ["ORG-M01"]),
        evt("EVT-08", M, "Created batch BAT-03 (5 cartons, alprazolam)", "batch", "BAT-03", ago(days=6), ["ORG-M01"]),
        evt("EVT-09", Dd, "Requested 600 units of Tramadol 50 mg (ORD-01)", "order", "ORD-01", ago(days=2),
            ["ORG-D01", "ORG-W01"]),
        evt("EVT-10", W, "Accepted ORD-01 and reserved 6 cartons (FEFO)", "order", "ORD-01", ago(days=1, hours=20),
            ["ORG-D01", "ORG-W01"]),
        evt("EVT-11", W, "Broadcast transport request TRQ-01 for 6 cartons", "transport_request", "TRQ-01",
            ago(days=1, hours=19), ["ORG-W01", "ORG-D01"], ["DRV-01"]),
        evt("EVT-12", "Imran Shaikh (demo driver)", "Accepted 4 cartons of TRQ-01 with truck TRK-01", "allocation",
            "ALC-01", ago(days=1, hours=18), ["ORG-W01", "ORG-D01"], ["DRV-01"]),
        evt("EVT-13", M, "Dispatched batch BAT-02 (6 cartons) to Bhiwandi Storage Hub", "shipment", "SHP-02",
            ago(hours=22), ["ORG-M01", "ORG-W01"]),
        evt("EVT-14", P, "Requested 200 units of Tramadol 50 mg (ORD-03)", "order", "ORD-03", ago(hours=20),
            ["ORG-P01", "ORG-D01"]),
        evt("EVT-15", "Imran Shaikh (demo driver)", "Scanned 4 cartons and started journey JRN-01", "journey", "JRN-01",
            ago(hours=1, minutes=35), ["ORG-W01", "ORG-D01", "ORG-M01"], ["DRV-01"]),
        evt("EVT-16", "Coromandel Demo Distributors", "Requested 300 units of Tramadol 50 mg (ORD-05)", "order",
            "ORD-05", ago(hours=6), ["ORG-D02", "ORG-W01"]))

    def ntf(nid, uid, msg, route, read, when, alert=None):
        return {"id": nid, "recipientUid": uid, "message": msg, "targetRoute": route, "read": read, "createdAt": when,
                "alertId": alert}

    add("notifications",
        ntf("NTF-01", "USR-M01", "Batch BAT-03 is waiting to be dispatched.", "/manufacturer/alerts", False,
            ago(hours=8), "ALT-04"),
        ntf("NTF-02", "USR-M01", "The warehouse has not yet confirmed receipt of BAT-02.", "/manufacturer/transport",
            False, ago(hours=4)),
        ntf("NTF-03", "USR-M01", "Your GMP certificate DOC-01 is waiting for review.", "/manufacturer/documents", True,
            ago(days=12)),
        ntf("NTF-04", "USR-W01", "Incoming shipment SHP-02 (6 cartons of insulin) is on the way.", "/warehouse/incoming",
            False, ago(hours=22)),
        ntf("NTF-05", "USR-W01", "Humidity in the ambient store is above the illustrative limit.", "/warehouse/sensors",
            False, ago(minutes=40), "ALT-02"),
        ntf("NTF-06", "USR-W01", "TRQ-01 still needs a driver for 2 cartons.", "/warehouse/transport", True,
            ago(days=1, hours=18)),
        ntf("NTF-07", "USR-DRV01", "Journey JRN-01 is active. Deliver 4 cartons to Bengaluru Depot.", "/driver/journeys",
            False, ago(hours=1, minutes=35)),
        ntf("NTF-08", "USR-DRV01", "Transport request TRQ-01 still has 2 cartons open.", "/driver/requests", True,
            ago(days=1, hours=18)),
        ntf("NTF-09", "USR-D01", "Shipment SHP-01 (4 cartons) is on the way to your depot.", "/distributor/incoming",
            False, ago(hours=1, minutes=35)),
        ntf("NTF-10", "USR-D01", "New pharmacy request ORD-03 is waiting for your decision.", "/distributor/sales", False,
            ago(hours=20)),
        ntf("NTF-11", "USR-D01", "Batch BAT-04 expires within 60 days.", "/distributor/alerts", True, ago(days=1),
            "ALT-03"),
        ntf("NTF-12", "USR-P01", "Your request ORD-03 is waiting for the distributor.", "/pharmacy/orders", False,
            ago(hours=20)),
        ntf("NTF-13", "USR-P01", "A dispensing attempt was blocked: quantity exceeded the prescription.",
            "/pharmacy/alerts", False, ago(hours=3), "ALT-08"),
        ntf("NTF-14", "USR-R01", "High-severity alert ALT-08 needs human review.", "/regulator/alerts", False,
            ago(hours=3), "ALT-08"),
        ntf("NTF-15", "USR-R01", "Two documents are waiting for review.", "/regulator/documents", False, ago(days=7)),
        ntf("NTF-16", "USR-R01", "Licence DOC-06 (Gujarat Demo Formulations) expires in 20 days.",
            "/regulator/organizations", True, ago(days=2), "ALT-06"))

    for name, docs in stage7_records(anchor).items():
        add(name, *docs)
    derive_support_records(col)
    add_stage4_document_data(col)
    return col


def stage7_records(anchor: datetime = DEMO_NOW) -> dict[str, list[dict]]:
    """FICTIONAL patients, referrals and prescriptions (deterministic IDs, no real people).

    The prescriptions cover the demo cases: valid, expired, revoked, exhausted, another
    medicine, another pharmacy. RX-01 / RX-02 match the four seeded dispensing records
    (DSP-01..04: RX-01 10 + 8 units, RX-02 6 + 6 units)."""
    from app.dispensing import patient_ref

    def ago(days=0):
        return anchor - timedelta(days=days)

    def ahead(days=0):
        return anchor + timedelta(days=days)

    def pat(n, name, org="ORG-P01"):
        pid = f"PAT-{n:04d}"
        return {"id": pid, "displayName": f"{name} (demo)", "pharmacyOrgId": org, "referralIds": [f"REF-{n:04d}"],
                "status": "active", "createdAt": ago(40), "createdBy": "seed", "updatedAt": ago(40),
                "patientRef": patient_ref(pid), "synthetic": True}

    def ref(n, issuer, org="ORG-P01"):
        return {"id": f"REF-{n:04d}", "patientId": f"PAT-{n:04d}", "issuerRef": issuer, "issuedAt": ago(40),
                "status": "active", "pharmacyOrgId": org, "synthetic": True}

    def rx(rid, n, product, authorized, dispensed, valid_until, status="active", case="valid", org="ORG-P01"):
        return {"id": rid, "patientId": f"PAT-{n:04d}", "referralId": f"REF-{n:04d}",
                "prescriberRef": f"DEMO-PRESCRIBER-{n:03d}", "productId": product, "authorizedUnits": authorized,
                "dispensedUnits": dispensed, "issuedAt": ago(30), "validUntil": valid_until, "status": status,
                "dosageText": "Dosage text copied from the fictional prescription (demo only - not advice).",
                "pharmacyOrgId": org, "synthetic": True, "caseLabel": case}

    return {
        "patients": [pat(1, "Asha Demo"), pat(2, "Ravi Sample"), pat(3, "Neha Fictional"), pat(4, "Kiran Testcase"),
                     pat(5, "Meera Example"), pat(6, "Dev Placeholder", "ORG-P02")],
        "referrals": [ref(1, "Fictional Mysuru Clinic"), ref(2, "Fictional Mysuru Clinic"),
                      ref(3, "Fictional City Hospital (demo)"), ref(4, "Fictional City Hospital (demo)"),
                      ref(5, "Fictional Mysuru Clinic"), ref(6, "Fictional Delhi Clinic", "ORG-P02")],
        "prescriptions": [
            rx("RX-01", 1, "PRD-01", 30, 18, ahead(180), case="valid - partly used"),
            rx("RX-02", 2, "PRD-01", 12, 12, ahead(180), case="quantity exhausted"),
            rx("RX-03", 3, "PRD-01", 20, 0, ahead(180), case="valid"),
            rx("RX-04", 1, "PRD-01", 40, 0, ago(10), case="expired"),
            rx("RX-05", 4, "PRD-01", 40, 0, ahead(180), status="revoked", case="revoked"),
            rx("RX-06", 4, "PRD-03", 30, 0, ahead(180), case="valid - other medicine (wrong-medicine test)"),
            rx("RX-07", 5, "PRD-01", 300, 0, ahead(180), case="valid - large (lifecycle demo)"),
            rx("RX-08", 6, "PRD-01", 30, 0, ahead(180), case="valid - other pharmacy", org="ORG-P02"),
        ],
    }


# Sequence prefixes and ID widths (continue each sequence, contract §5).
SEQUENCES = {
    "batches": ("BAT", 2), "packages": ("PKG", 3), "shipments": ("SHP", 2), "orders": ("ORD", 2),
    "reservations": ("RSV", 2), "transport_requests": ("TRQ", 2), "allocations": ("ALC", 2), "alerts": ("ALT", 2),
    "audit_logs": ("EVT", 2), "notifications": ("NTF", 2), "journeys": ("JRN", 2), "documents": ("DOC", 2),
    "dispensing": ("DSP", 2),
    # Stage 7
    "patients": ("PAT", 4), "referrals": ("REF", 4), "prescriptions": ("RX", 2), "identity_confirmations": ("IDC", 4),
}


def derive_support_records(col: dict[str, list[dict]]) -> None:
    """qr_registry, shipment_items, unique_keys and counters derived from the main records."""
    from app.domain import normalize_batch_number
    from app.operations import unique_batch_key

    col["qr_registry"] = [{"id": p["qrId"], "qrId": p["qrId"], "packageId": p["id"], "batchId": p["batchId"],
                           "createdAt": None} for p in col["packages"]]
    pkg = {p["id"]: p for p in col["packages"]}
    items = []
    for s in col["shipments"]:
        received = set(s["receivedPackageIds"])
        for pid in s["packageIds"]:
            items.append({"id": f"{s['id']}_{pid}", "shipmentId": s["id"], "packageId": pid,
                          "batchId": pkg[pid]["batchId"], "units": pkg[pid]["initialUnits"],
                          "status": "received" if pid in received else "expected", "addedAt": s["dispatchedAt"],
                          "receivedAt": s["receivedAt"] if pid in received else None, "receivedBy": None})
    col["shipment_items"] = items
    col["unique_keys"] = [{"id": unique_batch_key(b["manufacturerId"], normalize_batch_number(b["batchNumber"])),
                           "kind": "batch_number", "organizationId": b["manufacturerId"],
                           "batchNumber": normalize_batch_number(b["batchNumber"]), "batchId": b["id"],
                           "createdAt": None} for b in col["batches"]]
    counters = []
    for name, (prefix, width) in SEQUENCES.items():
        nums = [int(d["id"].split("-")[-1]) for d in col.get(name, []) if d["id"].startswith(prefix + "-")
                and d["id"].split("-")[-1].isdigit()]
        counters.append({"prefix": prefix, "last": max(nums, default=0), "width": width})
    counters.append({"prefix": "SCS", "last": 0, "width": 3})
    counters.append({"prefix": "SCN", "last": 0, "width": 4})
    col["counters"] = counters
    for name in ("scan_sessions", "scan_events", "idempotency_keys"):
        col.setdefault(name, [])


def auth_accounts(col: dict[str, list[dict]]) -> list[dict]:
    """Demo logins for the Auth emulator (uid = the stable profile uid)."""
    return [{"uid": u["uid"], "email": u["email"], "password": DEMO_PASSWORD, "displayName": u["displayName"]}
            for u in col["users"] if u.get("isDemoAccount")]


def add_stage4_document_data(col: dict[str, list[dict]]) -> None:
    """Stage 4 additions (additive only): document metadata, sample files, registry, counters.

    Each seeded document gets a deterministic, watermarked sample file. The file
    bytes are uploaded by the loader; here only their checksum/size/path are set."""
    from app.documents import LABEL_TO_CODE, POLICY_ID

    from .documents import WATERMARK, registry_records, render, spec_for_seed_document

    names = {o["id"]: o["name"] for o in col["organizations"]}
    names.update({d["id"]: d["displayName"] for d in col["drivers"]})
    specs = {}
    for d in col["documents"]:
        d["typeCode"] = LABEL_TO_CODE[d["type"].lower()]
        d["ownerType"] = "driver" if d["ownerId"].startswith("DRV-") else "organization"
        spec = spec_for_seed_document(d, names[d["ownerId"]])
        specs[d["id"]] = spec
        data, mime = render(spec)
        ext = "png" if mime == "image/png" else "pdf"
        import hashlib

        d.update({"issuingAuthority": spec.authority, "issuedAt": spec.issued, "storagePath":
                  f"documents/{d['ownerId']}/seed-{d['id']}.{ext}", "fileName": f"{spec.key}.{ext}", "mimeType": mime,
                  "sizeBytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "pages": 1 if ext == "pdf" else None,
                  "uploadedAt": d["submittedAt"], "uploadedBy": "seed", "uploadedByLabel": "Synthetic seed data",
                  "reviewDecision": None, "reviewRemarks": None, "reviewedBy": None, "reviewedByLabel": None,
                  "reviewedAt": None, "reviewStartedAt": None, "version": 1, "replacesDocumentId": None,
                  "replacedByDocumentId": None, "verificationPolicy": POLICY_ID, "verified": False,
                  "sampleWatermark": WATERMARK})
    col["reference_registry"] = registry_records(specs)
    col.setdefault("account_applications", [])
    counters = {c["prefix"]: c for c in col["counters"]}
    for name, key in (("organizations", "ORG-"), ("facilities", "FAC-")):
        for letter in "MWDP":
            nums = [int(x["id"][-2:]) for x in col[name] if x["id"].startswith(f"{key}{letter}")]
            counters[f"{key}{letter}"] = {"prefix": f"{key}{letter}", "last": max(nums, default=0), "width": 2}
    for name, prefix in (("drivers", "DRV"), ("trucks", "TRK")):
        nums = [int(x["id"].split("-")[1]) for x in col[name]]
        counters[prefix] = {"prefix": prefix, "last": max(nums, default=0), "width": 2}
    counters.setdefault("APP", {"prefix": "APP", "last": 0, "width": 2})
    col["counters"] = list(counters.values())


def seed_files(col: dict[str, list[dict]]) -> list[tuple[str, bytes, str]]:
    """(storage path, bytes, MIME type) of every seeded document file."""
    from .documents import render, spec_for_seed_document

    names = {o["id"]: o["name"] for o in col["organizations"]}
    names.update({d["id"]: d["displayName"] for d in col["drivers"]})
    out = []
    for d in col["documents"]:
        if not str(d.get("uploadedBy")) == "seed" or not d.get("storagePath"):
            continue
        data, mime = render(spec_for_seed_document(d, names[d["ownerId"]]))
        out.append((d["storagePath"], data, mime))
    return out
