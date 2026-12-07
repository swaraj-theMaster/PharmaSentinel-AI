"""Stage 5 pickup rules on MemoryData: manifest, scans, discrepancies, full-pickup
confirmation, custody/ownership, journey initialisation, multi-truck isolation."""

from __future__ import annotations

from datetime import datetime

import pytest

from app import operations as ops
from app import pickup as P
from app.clock import UTC
from seed.validate import validate
from tests.conftest import Mem
from tests.scenarios import fifo_scenario

D1, D2, D3 = "USR-DRV91", "USR-DRV92", "USR-DRV93"
W, M, DIST, REG = "USR-W01", "USR-M01", "USR-D01", "USR-R01"


def setup(count=10, caps=(4, 4, 2)) -> tuple[Mem, list[str]]:
    """ORD-90: 10 reserved cartons; three trucks accept 4 + 4 + 2 (multi-truck order)."""
    m = Mem(fifo_scenario(count=count, capacities=caps))
    shipments = []
    for i in range(len(caps)):
        res = m.run(f"USR-DRV{91 + i}", ops.accept_transport_request, {"clientRequestId": f"acc-{i}",
                                                                        "requestId": "TRQ-90"})
        shipments.append(res["shipmentId"])
    return m, shipments


def scan(m, uid, sid, code):
    return m.run(uid, P.record_pickup_scan, {"shipmentId": sid, "code": code})["attempt"]["outcome"]


def confirm(m, uid, sid, crid="cf-1"):
    return m.run(uid, P.confirm_pickup, {"shipmentId": sid, "clientRequestId": crid})


def scan_all(m, uid, sid):
    for pid in m.get("shipments", sid)["packageIds"]:
        assert scan(m, uid, sid, f"QR-{pid}") == "accepted"


def test_manifest_comes_from_allocation_and_shipment():
    m, (s1, _, _) = setup()
    v = P.pickup_view(m.ctx(D1), s1)
    s = m.get("shipments", s1)
    assert v["allocation"]["id"] == s["allocationId"] and v["request"]["id"] == "TRQ-90"
    assert [x["package"]["id"] for x in v["manifest"]] == s["packageIds"] == ["PKG-90001", "PKG-90002", "PKG-90003",
                                                                               "PKG-90004"]
    assert v["totalCartons"] == 4 and v["totalUnits"] == 400 and v["truck"]["id"] == "TRK-91"
    assert v["source"]["id"] == "FAC-W01" and v["destination"]["id"] == "FAC-D01"
    assert v["pickupStatus"] == "not_started" and v["canScan"] and not v["canConfirm"]
    assert v["manifest"][0]["package"]["qrId"] == "QR-PKG-90001" and v["manifest"][0]["batch"]["id"] == "BAT-90"
    assert v["products"][0]["cartons"] == 4 and v["storageRequirements"]


def test_access_rules():
    m, (s1, s2, _) = setup()
    assert P.pickup_view(m.ctx(D2), s1) is None, "another driver cannot read my job"
    m.fails("not_found", D2, P.record_pickup_scan, {"shipmentId": s1, "code": "QR-PKG-90001"})
    m.fails("forbidden", W, P.record_pickup_scan, {"shipmentId": s1, "code": "QR-PKG-90001"})
    assert P.pickup_view(m.ctx(W), s1)["canScan"] is False, "source warehouse: read-only"
    assert P.pickup_view(m.ctx(DIST), s1) is not None and P.pickup_view(m.ctx(REG), s1) is not None
    assert P.pickup_view(m.ctx("USR-P01"), s1) is None, "unrelated pharmacy sees nothing"


def test_scan_outcomes_and_session_persistence():
    m, (s1, s2, _) = setup()
    assert scan(m, D1, s1, "qr-pkg-90001") == "accepted"
    assert m.get("shipments", s1)["status"] == "pickup_pending"
    assert scan(m, D1, s1, "PKG-90001") == "duplicate_scan"
    assert scan(m, D1, s1, "QR-NOPE-1") == "unknown_code"
    assert scan(m, D1, s1, "BAT-90") == "batch_code"
    assert scan(m, D1, s1, "QR-PKG-90005") == "wrong_shipment"  # belongs to the second truck
    assert scan(m, D1, s1, "QR-PKG-007") == "unexpected_carton"  # a real carton in no active job
    # A fresh context (= page refresh) sees the saved scans and the rejected history.
    v = P.pickup_view(m.ctx(D1), s1)
    assert v["scannedCount"] == 1 and v["remainingCount"] == 3 and v["rejectedCount"] == 5
    assert [a["outcome"] for a in v["attempts"]][:2] == ["accepted", "duplicate_scan"]
    # No custody change from scanning.
    p = m.get("packages", "PKG-90001")
    assert (p["custodianType"], p["custodianId"], p["state"]) == ("facility", "FAC-W01", "reserved")
    # Sessions are isolated per shipment and from warehouse receipt sessions.
    assert P.pickup_view(m.ctx(D2), s2)["scannedCount"] == 0
    assert m.get("scan_sessions", s1) is None and m.get("scan_sessions", f"pickup__{s1}")["purpose"] == "pickup"
    events = [e for e in m.all("scan_events") if e.get("shipmentId") == s1]
    assert len(events) == 6 and all(e["purpose"] == "pickup" for e in events)
    starts = [e for e in m.all("audit_logs") if e["action"].startswith("Pickup started")]
    assert len(starts) == 1, "pickup started is recorded once"


def test_expired_or_held_carton_and_ineligible_driver():
    m, (s1, _, _) = setup()
    m.data.put("packages", "PKG-90002", {**m.get("packages", "PKG-90002"), "state": "held"})
    assert scan(m, D1, s1, "QR-PKG-90002") == "carton_unavailable"
    m.data.put("batches", "BAT-90", {**m.get("batches", "BAT-90"), "expiresAt": datetime(2026, 1, 1, tzinfo=UTC)})
    assert scan(m, D1, s1, "QR-PKG-90001") == "carton_unavailable"
    m2, (t1, _, _) = setup()
    m2.data.put("drivers", "DRV-91", {**m2.get("drivers", "DRV-91"), "verificationStatus": "rejected"})
    m2.fails("driver_not_eligible", D1, P.record_pickup_scan, {"shipmentId": t1, "code": "QR-PKG-90001"})
    m2.data.put("users", D1, {**m2.get("users", D1), "status": "suspended"})
    m2.fails("driver_not_eligible", D1, P.confirm_pickup, {"shipmentId": t1, "clientRequestId": "x"})


def test_incomplete_pickup_is_blocked_and_discrepancy_changes_nothing():
    m, (s1, _, _) = setup()
    for pid in ("PKG-90001", "PKG-90002", "PKG-90003"):
        scan(m, D1, s1, pid)
    e = m.fails("pickup_incomplete", D1, P.confirm_pickup, {"shipmentId": s1, "clientRequestId": "c1"})
    assert "PKG-90004" in e.message
    before = {p["id"]: dict(p) for p in m.all("packages") if p["batchId"] == "BAT-90"}
    res = m.run(D1, P.report_discrepancy, {"shipmentId": s1, "kind": "missing", "packageIds": ["PKG-90004"],
                                           "note": "Carton PKG-90004 is not on the shelf.", "clientRequestId": "d1"})
    alert = m.get("alerts", res["alertId"])
    assert alert["category"] == "scan_mismatch" and "FAC-W01" not in alert["organizationIds"]
    assert set(alert["organizationIds"]) >= {"ORG-W01", "ORG-D01"}
    assert {n["recipientUid"] for n in m.all("notifications") if "Pickup problem" in n["message"]} >= {W, DIST, REG}
    assert {p["id"]: p for p in m.all("packages") if p["batchId"] == "BAT-90"} == before, "nothing released/moved"
    assert m.get("shipments", s1)["status"] == "pickup_pending" and m.get("reservations", "RSV-90")["status"] == "active"
    assert m.run(D1, P.report_discrepancy, {"shipmentId": s1, "kind": "missing", "packageIds": ["PKG-90004"],
                                            "note": "Carton PKG-90004 is not on the shelf.",
                                            "clientRequestId": "d1"}) == res, "idempotent replay"
    m.fails("validation_failed", D1, P.report_discrepancy, {"shipmentId": s1, "kind": "missing", "note": "x",
                                                             "clientRequestId": "d2"})
    assert P.pickup_view(m.ctx(D1), s1)["discrepancies"][0]["kind"] == "missing"


def test_full_pickup_moves_custody_once_and_initialises_one_journey():
    m, (s1, s2, s3) = setup()
    scan_all(m, D1, s1)
    units_before = sum(p["remainingUnits"] for p in m.all("packages") if p["batchId"] == "BAT-90")
    res = confirm(m, D1, s1)
    j = res["journey"]
    assert (j["status"], j["progressPct"], j["speedKph"], j["clockMultiplier"], j["trackingActive"], j["offRoute"],
            j["sequence"]) == ("ready", 0.0, 0.0, 1.0, True, False, 0)
    assert j["shipmentId"] == s1 and j["driverId"] == "DRV-91" and j["truckId"] == "TRK-91" and j["simulated"] is True
    assert j["routeId"] is None and j["startedAt"] is None
    s = m.get("shipments", s1)
    assert s["status"] == "in_transit" and s["dispatchedAt"] == s["pickedUpAt"] and s["journeyId"] == j["id"]
    assert m.get("allocations", s["allocationId"])["status"] == "active"
    for pid in s["packageIds"]:
        p = m.get("packages", pid)
        assert (p["custodianType"], p["custodianId"], p["state"], p["ownerOrgId"]) == ("driver", "DRV-91", "in_transit",
                                                                                        "ORG-W01")
    # Other trucks' cartons stay reserved at the warehouse.
    for sid in (s2, s3):
        for pid in m.get("shipments", sid)["packageIds"]:
            p = m.get("packages", pid)
            assert (p["custodianType"], p["custodianId"], p["state"]) == ("facility", "FAC-W01", "reserved")
        assert m.get("shipments", sid)["status"] == "assigned"
    # Quantity conservation and derived inventory.
    assert sum(p["remainingUnits"] for p in m.all("packages") if p["batchId"] == "BAT-90") == units_before
    from app import reads
    inv = [l for l in reads.inventory(m.ctx(W)) if l["batch"]["id"] == "BAT-90"]
    assert inv[0]["reservedUnits"] == 600 and inv[0]["cartons"] == 6
    assert m.get("orders", "ORD-90")["status"] == "allocated", "order not in transit until every truck picked up"
    assert m.get("trucks", "TRK-91")["activeShipmentId"] == s1 and m.get("trucks", "TRK-91")["available"] is False
    # Exactly one journey; repeated confirmation cannot move anything twice.
    assert confirm(m, D1, s1) == res, "same request ID → stored answer"
    m.fails("already_picked_up", D1, P.confirm_pickup, {"shipmentId": s1, "clientRequestId": "cf-2"})
    m.fails("already_picked_up", D1, P.record_pickup_scan, {"shipmentId": s1, "code": "QR-PKG-90001"})
    assert len([x for x in m.all("journeys") if x["shipmentId"] == s1]) == 1
    assert len([e for e in m.all("audit_logs") if e["action"].startswith("Confirmed pickup")]) == 1
    notes = [n for n in m.all("notifications") if s1 in n["message"] and "collected" in n["message"]]
    assert len(notes) == 1 and notes[0]["recipientUid"] == W
    # Last two trucks → order in transit; ledger untouched; the validator accepts the new states.
    scan_all(m, D2, s2)
    confirm(m, D2, s2, "x2")
    scan_all(m, D3, s3)
    confirm(m, D3, s3, "x3")
    assert m.get("orders", "ORD-90")["status"] == "in_transit"
    assert all(x.get("ledgerTxRef") is None for x in m.all("shipments") + m.all("allocations"))
    report = validate(m.data.dump())
    # The isolated fixture uses IDs like BAT-90 without advancing the seed counters; everything else must pass.
    assert [e for e in report["errors"] if not e.startswith("counter ")] == []


def test_confirm_revalidates_cartons():
    m, (s1, _, _) = setup()
    scan_all(m, D1, s1)
    # The carton was moved after it was scanned → nothing changes.
    m.data.put("packages", "PKG-90003", {**m.get("packages", "PKG-90003"), "custodianId": "FAC-D01"})
    m.fails("carton_unavailable", D1, P.confirm_pickup, {"shipmentId": s1, "clientRequestId": "c"})
    assert m.get("packages", "PKG-90001")["state"] == "reserved" and not m.all("journeys")[3:]


def test_journey_view_scoping():
    m, (s1, _, _) = setup()
    scan_all(m, D1, s1)
    jid = confirm(m, D1, s1)["journey"]["id"]
    for uid in (D1, W, DIST, REG, M):
        assert P.journey_view(m.ctx(uid), jid) is not None, uid
    assert P.journey_view(m.ctx(D2), jid) is None and P.journey_view(m.ctx("USR-P01"), jid) is None
    assert "Stage 6" in P.journey_view(m.ctx(D1), jid)["note"]


def test_restart_session_keeps_history():
    m, (s1, _, _) = setup()
    scan(m, D1, s1, "PKG-90001")
    scan(m, D1, s1, "NOPE")
    v = m.run(D1, P.clear_pickup_scans, s1)
    assert v["scannedCount"] == 0 and v["rejectedCount"] == 1 and len(v["attempts"]) == 2


@pytest.mark.parametrize("code", ["", " "])
def test_empty_code(code):
    m, (s1, _, _) = setup()
    m.fails("validation_failed", D1, P.record_pickup_scan, {"shipmentId": s1, "code": code})
