"""Stage 2 business rules (Modules A–F) on in-memory data – ported scenarios.

These run the SAME operation code that the API runs inside Firestore
transactions; Mem.run() rolls back on failure like a transaction would.
"""

from datetime import datetime, timedelta

import pytest

from app import operations as ops
from app import reads
from app.clock import DEMO_NOW, UTC
from tests.conftest import Mem
from tests.scenarios import fifo_scenario

M, W, D, P, R = "USR-M01", "USR-W01", "USR-D01", "USR-P01", "USR-R01"


def batch_req(**kw):
    base = {"clientRequestId": "b-1", "productId": "PRD-01", "batchNumber": "TRM-2611-D",
            "manufacturedOn": "2026-11-28", "expiresOn": "2028-11-27", "totalUnits": 1000,
            "cartonUnits": [100] * 10}
    return {**base, **kw}


# ------------------------------------------------------------------ A. batches


def test_batch_eligibility_is_demo_policy_never_verified(mem):
    rep = ops.batch_eligibility(mem.ctx(M), mem.actor(M))
    assert rep["policyId"] == "demo_policy_v1" and rep["eligible"]
    gmp = next(c for c in rep["checks"] if c["id"] == "gmp_on_file")
    assert "Not verified" in gmp["detail"]


def test_create_batch_generates_ids_qr_audit_and_notification(mem):
    res = mem.run(M, ops.create_batch, batch_req())
    b, pk = res["batch"], res["packages"]
    assert b["id"] == "BAT-05" and b["status"] == "created" and b["batchNumber"] == "TRM-2611-D"
    assert b["ledgerStatus"] == "not_integrated" and b["ledgerTxRef"] is None
    assert [p["id"] for p in pk] == [f"PKG-{n:03d}" for n in range(28, 38)]
    assert all(p["qrId"] == "QR-" + p["id"] and p["custodianId"] == "FAC-M01" and p["ownerOrgId"] == "ORG-M01"
               for p in pk)
    assert mem.get("qr_registry", "QR-PKG-030")["packageId"] == "PKG-030"
    assert res["auditEventId"] == "EVT-17" and mem.get("audit_logs", "EVT-17")["entityId"] == "BAT-05"
    assert mem.get("notifications", "NTF-17")["recipientUid"] == M


@pytest.mark.parametrize("change,code", [
    ({"cartonUnits": [100] * 9}, "quantity_mismatch"),
    ({"batchNumber": "trm-2610-a"}, "duplicate_batch_number"),  # case-insensitive duplicate of BAT-01
    ({"productId": "PRD-99"}, "product_not_found"),
    ({"manufacturedOn": "2026-12-01"}, "validation_failed"),
    ({"expiresOn": "2030-01-01"}, "validation_failed"),
    ({"totalUnits": 0, "cartonUnits": []}, "validation_failed"),
    ({"cartonUnits": [10] * 61, "totalUnits": 610}, "validation_failed"),
])
def test_create_batch_validation(mem, change, code):
    before = len(mem.all("batches"))
    mem.fails(code, M, ops.create_batch, batch_req(**change))
    assert len(mem.all("batches")) == before  # nothing written


def test_create_batch_product_of_other_manufacturer_forbidden():
    m = Mem({"products": [{"id": "PRD-77", "manufacturerId": "ORG-M02", "name": "Other", "category": "x",
                           "strength": "1", "form": "Tablet", "shelfLifeDays": 700, "prescriptionRequired": True,
                           "storageProfileId": "SP-AMB"}]})
    m.fails("forbidden", M, ops.create_batch, batch_req(productId="PRD-77"))


def test_only_manufacturers_create_batches(mem):
    mem.fails("forbidden", W, ops.create_batch, batch_req())


def test_idempotency_replay_and_conflict(mem):
    first = mem.run(M, ops.create_batch, batch_req())
    again = mem.run(M, ops.create_batch, batch_req())
    assert again == first and len(mem.all("batches")) == 5
    mem.fails("idempotency_conflict", M, ops.create_batch, batch_req(totalUnits=1000, cartonUnits=[500, 500]))
    # A different user may use the same clientRequestId independently (key = operation:uid:id).
    assert len(mem.all("idempotency_keys")) == 1


# ------------------------------------------------------------------ B. dispatch


def dispatch_req(**kw):
    return {"clientRequestId": "d-1", "batchId": "BAT-03", "destinationFacilityId": "FAC-W01",
            "packageIds": [f"PKG-{n:03d}" for n in range(19, 24)], **kw}


def test_dispatch_moves_custody_not_ownership(mem):
    res = mem.run(M, ops.dispatch, dispatch_req())
    s = res["shipment"]
    assert s["id"] == "SHP-07" and s["status"] == "in_transit" and s["driverId"] is None
    assert res["batchStatus"] == "dispatched"
    p = mem.get("packages", "PKG-019")
    assert (p["custodianType"], p["custodianId"], p["ownerOrgId"], p["state"]) == ("shipment", "SHP-07", "ORG-M01",
                                                                                    "in_transit")
    assert not mem.all("allocations")[3:], "the manufacturer → warehouse leg never creates allocations"
    notes = [n for n in mem.all("notifications") if n["recipientUid"] == W]
    assert notes[-1]["targetRoute"] == "/warehouse/incoming/SHP-07/receive"


def test_duplicate_dispatch_is_prevented(mem):
    mem.run(M, ops.dispatch, dispatch_req())
    mem.fails("already_dispatched", M, ops.dispatch, dispatch_req(clientRequestId="d-2"))


@pytest.mark.parametrize("change,code", [
    ({"destinationFacilityId": "FAC-D01"}, "unauthorized_destination"),
    ({"packageIds": ["PKG-019", "PKG-019"]}, "duplicate_carton"),
    ({"packageIds": ["PKG-001"]}, "unexpected_carton"),
    ({"packageIds": []}, "validation_failed"),
    ({"batchId": "BAT-99"}, "not_found"),
    ({"batchId": "BAT-01", "packageIds": ["PKG-007"]}, "already_dispatched"),
])
def test_dispatch_validation(mem, change, code):
    mem.fails(code, M, ops.dispatch, dispatch_req(**change))


# ------------------------------------------------------------------ C. receipt


def scan(mem, code, sid="SHP-02"):
    return mem.run(W, ops.record_scan, {"shipmentId": sid, "code": code})["attempt"]["outcome"]


def test_scan_outcomes(mem):
    assert scan(mem, "qr-pkg-013") == "accepted"
    assert scan(mem, "PKG-013") == "duplicate_scan"
    assert scan(mem, "PKG-001") == "unexpected_carton"
    assert scan(mem, "NOPE-1") == "unknown_code"
    with pytest.raises(Exception):
        mem.run(W, ops.record_scan, {"shipmentId": "SHP-02", "code": "  "})
    view = ops.receipt_view(mem.ctx(W), "SHP-02")
    assert view["session"]["scannedPackageIds"] == ["PKG-013"]
    assert [a["outcome"] for a in view["session"]["attempts"]] == ["accepted", "duplicate_scan",
                                                                   "unexpected_carton", "unknown_code"]


def test_partial_then_full_receipt_credits_stock_once(mem):
    for code in ["PKG-013", "PKG-014"]:
        scan(mem, code)
    mem.fails("partial_not_confirmed", W, ops.confirm_receipt, {"clientRequestId": "r-1", "shipmentId": "SHP-02"})
    res = mem.run(W, ops.confirm_receipt, {"clientRequestId": "r-2", "shipmentId": "SHP-02", "acceptPartial": True})
    assert res["shipment"]["status"] == "partially_received" and res["creditedUnits"] == 200
    assert res["missingPackageIds"] == [f"PKG-{n:03d}" for n in range(15, 19)]
    alert = mem.get("alerts", res["alertId"])
    assert alert["category"] == "scan_mismatch" and alert["dedupeKey"] == "scan_mismatch:SHP-02:2"
    assert any(n["recipientUid"] == R and "Scan mismatch" in n["message"] for n in mem.all("notifications"))
    p13, p15 = mem.get("packages", "PKG-013"), mem.get("packages", "PKG-015")
    assert (p13["ownerOrgId"], p13["custodianId"], p13["state"]) == ("ORG-W01", "FAC-W01", "available")
    assert (p15["custodianType"], p15["state"]) == ("shipment", "in_transit")
    assert scan(mem, "PKG-013") == "already_received"
    for n in range(15, 19):
        scan(mem, f"PKG-{n:03d}")
    done = mem.run(W, ops.confirm_receipt, {"clientRequestId": "r-3", "shipmentId": "SHP-02"})
    assert done["shipment"]["status"] == "received" and done["creditedUnits"] == 400
    mem.fails("already_received", W, ops.confirm_receipt, {"clientRequestId": "r-4", "shipmentId": "SHP-02"})
    inv = [l for l in reads.inventory(mem.ctx(W)) if l["batch"]["id"] == "BAT-02"][0]
    assert inv["availableUnits"] == 600 and inv["cartons"] == 6  # counted exactly once
    assert mem.get("batches", "BAT-02")["status"] == "at_warehouse"


def test_receipt_needs_scans_and_the_right_warehouse(mem):
    mem.fails("nothing_scanned", W, ops.confirm_receipt, {"clientRequestId": "r-1", "shipmentId": "SHP-02"})
    mem.fails("forbidden", D, ops.confirm_receipt, {"clientRequestId": "r-1", "shipmentId": "SHP-02"})
    mem.fails("already_received", W, ops.record_scan, {"shipmentId": "SHP-03", "code": "PKG-001"})
    mem.fails("forbidden", W, ops.record_scan, {"shipmentId": "SHP-01", "code": "PKG-001"})  # not addressed to W01


# ------------------------------------------------------------------ D. purchase requests


def order_req(units, seller="ORG-W01", **kw):
    return {"clientRequestId": f"o-{units}", "sellerOrgId": seller,
            "items": [{"productId": "PRD-01", "requestedUnits": units}], **kw}


def test_quote_and_whole_carton_rule(mem):
    q = ops.quote(mem.ctx(D), "ORG-W01", "PRD-01", 250)
    assert (q["availableUnits"], q["lowerUnits"], q["higherUnits"], q["exact"]) == (600, 200, 300, False)
    err = mem.fails("quantity_not_whole_cartons", D, ops.create_purchase_request, order_req(250))
    assert "200 units (2 cartons) or 300 units (3 cartons)" in err.message
    mem.fails("insufficient_stock", D, ops.create_purchase_request, order_req(700))
    mem.fails("unauthorized_supplier", D, ops.create_purchase_request, order_req(100, seller="ORG-M01"))
    # Stage 7: pharmacies now place requests too – but only with their linked DISTRIBUTOR, never a warehouse.
    mem.fails("unauthorized_supplier", P, ops.create_purchase_request, order_req(100))
    mem.fails("forbidden", W, ops.create_purchase_request, order_req(100))
    res = mem.run(D, ops.create_purchase_request, order_req(600))
    o = res["order"]
    assert o["id"] == "ORD-06" and o["status"] == "pending" and o["items"][0]["requestedUnits"] == 600
    assert o["destinationFacilityId"] == "FAC-D01" and o["requestedBy"] == D
    assert mem.get("order_items", "ORD-06-1")["approvedUnits"] == 0


def test_supplier_options(mem):
    opts = ops.supplier_options(mem.ctx(D))
    assert [o["organization"]["id"] for o in opts] == ["ORG-W01"]
    tram = opts[0]["products"][0]
    assert (tram["product"]["id"], tram["availableUnits"], tram["availableCartons"], tram["cartonSizes"]) == \
        ("PRD-01", 600, 6, [100])


# ------------------------------------------------------------------ E. FEFO review


def fefo_mem():
    """Two batches at the warehouse: BAT-81 expires before BAT-01 (Dart fefoScenario)."""
    def b(bid, exp):
        return {"id": bid, "productId": "PRD-01", "manufacturerId": "ORG-M01", "batchNumber": f"FEFO-{bid}",
                "manufacturedAt": datetime(2026, 6, 1, tzinfo=UTC), "expiresAt": exp, "totalUnits": 0,
                "cartonCount": 0, "status": "at_warehouse", "qrPayload": bid, "ledgerStatus": "not_integrated",
                "ledgerTxRef": None}

    def p(pid, bid, state="available", rem=100):
        return {"id": pid, "batchId": bid, "qrId": "QR-" + pid, "initialUnits": 100, "remainingUnits": rem,
                "ownerOrgId": "ORG-W01", "custodianType": "facility", "custodianId": "FAC-W01", "state": state}

    return Mem({"batches": [b("BAT-81", datetime(2027, 3, 1, tzinfo=UTC)),
                            b("BAT-82", DEMO_NOW - timedelta(days=1))],
                "packages": [p("PKG-811", "BAT-81"), p("PKG-812", "BAT-81"), p("PKG-813", "BAT-81", "held"),
                             p("PKG-814", "BAT-81", rem=40), p("PKG-821", "BAT-82")]})


def test_reservation_plan_is_strict_fefo_with_reasons():
    m = fefo_mem()
    m.run(D, ops.create_purchase_request, order_req(400))
    plan = ops.reservation_plan(m.ctx(W), "ORD-06")
    assert [c["packageId"] for c in plan["cartons"]] == ["PKG-811", "PKG-812", "PKG-007", "PKG-008"]
    assert plan["outcome"] == "full" and plan["plannedUnits"] == 400
    reasons = {e["packageId"]: e["reason"] for e in plan["excluded"]}
    assert reasons == {"PKG-813": "held", "PKG-814": "opened", "PKG-821": "expired", "PKG-005": "reserved",
                       "PKG-006": "reserved"}


def accept_req(m, order_id, **kw):
    plan = ops.reservation_plan(m.ctx(W), order_id)
    return {"clientRequestId": f"rv-{order_id}", "orderId": order_id, "decision": "accept",
            "plannedPackageIds": [c["packageId"] for c in plan["cartons"]], **kw}


def test_accept_reserves_then_opens_transport_request(mem):
    mem.run(D, ops.create_purchase_request, order_req(300))
    res = mem.run(W, ops.review_order, accept_req(mem, "ORD-06"))
    assert res["order"]["status"] == "accepted" and res["reservationId"] == "RSV-04"
    t = res["transportRequest"]
    assert t["id"] == "TRQ-04" and t["status"] == "open" and t["packageIds"] == ["PKG-007", "PKG-008", "PKG-009"]
    assert t["remainingCartons"] == 3 and not t["requiresColdChain"]
    assert all(mem.get("packages", p)["state"] == "reserved" for p in t["packageIds"])
    assert mem.get("order_items", "ORD-06-1")["approvedUnits"] == 300
    notified = {n["recipientUid"] for n in mem.all("notifications") if "TRQ-04" in n["targetRoute"]}
    assert notified == {"USR-DRV02", "USR-DRV03", "USR-DRV04", "USR-DRV05"}  # DRV-01 busy, DRV-06 off duty
    mem.fails("already_reviewed", W, ops.review_order, {**accept_req(mem, "ORD-06"), "clientRequestId": "x"})


def test_stale_plan_partial_and_reject_rules(mem):
    mem.run(D, ops.create_purchase_request, order_req(300))
    stale = accept_req(mem, "ORD-06")
    mem.run(W, ops.review_order, accept_req(mem, "ORD-05"))  # ORD-05 (300 u) takes PKG-007…009 first
    mem.fails("plan_changed", W, ops.review_order, stale)
    mem.fails("validation_failed", W, ops.review_order,
              {"clientRequestId": "rj", "orderId": "ORD-06", "decision": "reject", "reason": "no"})
    res = mem.run(W, ops.review_order,
                  {"clientRequestId": "rj2", "orderId": "ORD-06", "decision": "reject", "reason": "Stock is low"})
    assert res["order"]["status"] == "rejected" and res["order"]["decisionNote"] == "Stock is low"


def test_partial_acceptance_needs_confirmation():
    m = fefo_mem()
    m.run(D, ops.create_purchase_request, order_req(800))
    m.run(W, ops.review_order, accept_req(m, "ORD-05"))  # 300 units of FEFO stock reserved for ORD-05
    plan = ops.reservation_plan(m.ctx(W), "ORD-06")
    assert plan["outcome"] == "partial" and plan["plannedUnits"] == 500
    m.fails("partial_not_confirmed", W, ops.review_order, accept_req(m, "ORD-06"))
    res = m.run(W, ops.review_order, accept_req(m, "ORD-06", acceptPartial=True))
    assert "Partially accepted: 500 of 800" in res["order"]["decisionNote"]


def test_cold_chain_request_flag():
    m = Mem()
    for n in range(13, 19):
        m.run(W, ops.record_scan, {"shipmentId": "SHP-02", "code": f"PKG-{n:03d}"})
    m.run(W, ops.confirm_receipt, {"clientRequestId": "r", "shipmentId": "SHP-02"})
    res = m.run(D, ops.create_purchase_request,
                {"clientRequestId": "c", "sellerOrgId": "ORG-W01", "items": [{"productId": "PRD-02",
                                                                              "requestedUnits": 200}]})
    rv = m.run(W, ops.review_order, accept_req(m, res["order"]["id"]))
    assert rv["transportRequest"]["requiresColdChain"] is True
    # Ambient truck (DRV-02 / TRK-02) is refused; refrigerated TRK-03 is accepted.
    rid = rv["transportRequestId"]
    m.fails("incompatible_truck", "USR-DRV02", ops.accept_transport_request,
            {"clientRequestId": "a", "requestId": rid})
    ok = m.run("USR-DRV03", ops.accept_transport_request, {"clientRequestId": "a", "requestId": rid})
    assert ok["allocatedCartons"] == 2


# ------------------------------------------------------------------ F. FIFO allocation


def accept(m, uid, rid="TRQ-90", key=None):
    return m.run(uid, ops.accept_transport_request, {"clientRequestId": key or f"acc-{uid}", "requestId": rid})


def test_fifo_100_cartons_six_20_carton_trucks():
    m = Mem(fifo_scenario())
    got = [accept(m, f"USR-DRV{91 + i}")["allocatedCartons"] for i in range(5)]
    assert got == [20] * 5
    m.fails("request_closed", "USR-DRV96", ops.accept_transport_request,
            {"clientRequestId": "late", "requestId": "TRQ-90"})
    allocs = [a for a in m.all("allocations") if a["requestId"] == "TRQ-90"]
    cartons = [p for a in allocs for p in a["packageIds"]]
    assert len(cartons) == 100 and len(set(cartons)) == 100
    assert cartons == m.get("transport_requests", "TRQ-90")["packageIds"]  # FIFO keeps the FEFO pool order
    r = m.get("transport_requests", "TRQ-90")
    assert (r["remainingCartons"], r["status"]) == (0, "filled")
    assert m.get("orders", "ORD-90")["status"] == "allocated"
    assert all(m.get("packages", p)["state"] == "reserved" for p in cartons)  # acceptance is not pickup
    assert m.get("trucks", "TRK-96")["available"] is True


def test_fifo_mixed_capacities_and_partial_status():
    m = Mem(fifo_scenario(count=30, capacities=(6, 4, 2, 20)))
    assert [accept(m, f"USR-DRV{91 + i}")["allocatedCartons"] for i in range(4)] == [6, 4, 2, 18]
    m2 = Mem(fifo_scenario(count=30, capacities=(4, 2)))
    accept(m2, "USR-DRV91")
    res = accept(m2, "USR-DRV92")
    assert (res["remainingCartons"], res["requestStatus"]) == (24, "partially_allocated")
    assert m2.get("orders", "ORD-90")["status"] == "partially_allocated"


def test_driver_rules():
    m = Mem(fifo_scenario(count=10, capacities=(4,)))
    m.fails("active_allocation_exists", "USR-DRV01", ops.accept_transport_request,
            {"clientRequestId": "x", "requestId": "TRQ-90"})
    m.fails("driver_unavailable", "USR-DRV06", ops.accept_transport_request,
            {"clientRequestId": "x", "requestId": "TRQ-90"})
    first = accept(m, "USR-DRV91", key="same")
    assert accept(m, "USR-DRV91", key="same") == first  # idempotent replay, no second allocation
    m.fails("already_accepted", "USR-DRV91", ops.accept_transport_request,
            {"clientRequestId": "new-key", "requestId": "TRQ-90"})
    m.fails("active_allocation_exists", "USR-DRV91", ops.set_driver_availability, False)
    m.fails("forbidden", W, ops.accept_transport_request, {"clientRequestId": "x", "requestId": "TRQ-90"})
    assert m.run("USR-DRV02", ops.set_driver_availability, False)["available"] is False
    assert ops.visible_requests_for(m.ctx("USR-DRV02"), m.actor("USR-DRV02")) == []


def test_closed_request_hidden_from_other_drivers():
    m = Mem(fifo_scenario(count=4, capacities=(4, 4)))
    accept(m, "USR-DRV91")
    assert ops.transport_request_detail(m.ctx("USR-DRV92"), "TRQ-90") is None
    assert ops.transport_request_detail(m.ctx("USR-DRV91"), "TRQ-90")["allocations"][0]["driverName"]
    board = ops.transport_board(m.ctx(W))
    assert board[0]["request"]["id"] == "TRQ-90" and len(board[0]["allocations"]) == 1


def test_driver_work_manifest_after_acceptance():
    m = Mem(fifo_scenario(count=6, capacities=(4,)))
    accept(m, "USR-DRV91")
    work = reads.driver_work(m.ctx("USR-DRV91"))
    assert work["active"]["shipment"]["status"] == "assigned"
    assert [l["package"]["id"] for l in work["manifest"]] == ["PKG-90001", "PKG-90002", "PKG-90003", "PKG-90004"]
    assert not work["eligibility"]["eligible"]


# ------------------------------------------------------------------ portal reads / oversight


def test_dashboards_match_stage2_numbers(mem):
    kp = {k["id"]: k["value"] for k in reads.dashboard(mem.ctx(M))["kpis"]}
    assert kp["batches"] == "4" and kp["pending_dispatch"] == "1" and kp["awaiting_receipt"] == "1"
    kw = {k["id"]: k["value"] for k in reads.dashboard(mem.ctx(W))["kpis"]}
    assert kw["available"] == "600" and kw["reserved"] == "200" and kw["requests"] == "1"
    kr = {k["id"]: k["value"] for k in reads.dashboard(mem.ctx(R))["kpis"]}
    # Stage 11: the KPI shows the real number of organisations with a compliance score (none in this fixture);
    # until Stage 10 it was a static "Not computed" although scoring existed since Stage 9.
    assert kr["organizations"] == "7" and kr["compliance"] == "0"
    for uid in [D, P, "USR-DRV01"]:
        assert reads.dashboard(mem.ctx(uid))["kpis"]


def test_scoping(mem):
    assert {a["id"] for a in reads.alerts(mem.ctx("USR-DRV01"))} == {"ALT-01", "ALT-07"}
    assert reads.batches(mem.ctx(W)) == [] and len(reads.batches(mem.ctx(R))) == 4
    assert reads.batch_trace(mem.ctx(D), "BAT-01") is None
    assert reads.dispensing(mem.ctx(W)) == [] and len(reads.dispensing(mem.ctx(P))) == 4
    with pytest.raises(Exception):
        reads.state_activity(mem.ctx(M))
    assert [o["id"] for o in reads.organizations(mem.ctx(D))] == ["ORG-D01"]
    assert ops.order_view(mem.ctx(P), "ORD-01") is None


def test_alert_transitions_are_validated(mem):
    mem.fails("forbidden", W, ops.update_alert_status, "ALT-01", "acknowledged")
    assert mem.run(R, ops.update_alert_status, "ALT-01", "acknowledged")["status"] == "acknowledged"
    mem.fails("conflict", R, ops.update_alert_status, "ALT-01", "open")


def test_notifications_read_only_own(mem):
    mem.run(M, ops.mark_notification_read, "NTF-04")  # someone else's: ignored
    assert mem.get("notifications", "NTF-04")["read"] is False
    assert mem.run(M, ops.mark_all_notifications_read) == 2
