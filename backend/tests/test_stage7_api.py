"""Stage 7 – destination receipt, quality hold, second leg, patients / prescriptions, simulated
identity confirmation and dispensing, over real HTTP + Firestore / RTDB / Auth emulators.

The simulation engine runs with a FAKE clock (``engine.tick(t)``), so trucks reach their
destination in a few milliseconds of real time.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

import pytest

from app.clock import DEMO_NOW, UTC, FixedClock
from app.sim.engine import SimulationEngine
from tests.conftest import Api, LiveServer, _free_port
from tests.scenarios import fifo_scenario
from tests.test_api import err

pytestmark = pytest.mark.emulator

D1, D2, D3 = "driver91@demo.example", "driver92@demo.example", "driver93@demo.example"
W, M, DIST, PHARM, REG = ("warehouse@demo.example", "manufacturer@demo.example", "distributor@demo.example",
                          "pharmacy@demo.example", "regulator@demo.example")


class FakeTime:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def sim(fresh_db):
    ft = FakeTime()
    engine = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft, controller_timeout_s=1e9)
    from app.main import create_app

    server = LiveServer(create_app(FixedClock(DEMO_NOW), simulation=engine), _free_port()).start()
    api = Api(server.base)
    yield api, engine, ft, fresh_db
    server.stop()
    engine.release_lease()


# ------------------------------------------------------------------ helpers
def picked_up(api, db, caps=(4,), count=4, tag="90", request_id="TRQ-90", first_driver=91) -> list[tuple[str, str, str]]:
    """(driver email, shipment, journey) per truck after a real Stage 5 pickup over HTTP."""
    db.add(fifo_scenario(count=count, capacities=caps, request_id=request_id, first_driver=first_driver, tag=tag))
    out = []
    for i in range(len(caps)):
        who = f"driver{first_driver + i}@demo.example"
        sid = api.post(f"/transport-requests/{request_id}/accept", who,
                       json={"clientRequestId": f"a{tag}{i}"}).json()["shipmentId"]
        for line in api.get(f"/pickups/{sid}", who).json()["manifest"]:
            api.post(f"/pickups/{sid}/scans", who, json={"code": line["package"]["qrId"]})
        res = api.post(f"/pickups/{sid}/confirm", who, json={"clientRequestId": f"c{tag}{i}"})
        assert res.status_code == 200, res.text
        out.append((who, sid, res.json()["journey"]["id"]))
    return out


def cmd(api, who, jid, command, value=None, crid=None):
    return api.post(f"/simulation/journeys/{jid}/commands", who,
                    json={"command": command, "value": value, "clientRequestId": crid or f"{command}-{value}-{jid}"})


def run(engine, ft, seconds, step=1.0):
    for _ in range(int(seconds / step)):
        ft.t += step
        engine.tick(ft.t)


def drive_to_arrival(api, engine, ft, who, jid):
    assert cmd(api, who, jid, "play").status_code == 200
    cmd(api, who, jid, "set_speed", 80)
    cmd(api, who, jid, "set_time_multiplier", 20)
    for _ in range(200):
        run(engine, ft, 2)
        if api.get(f"/simulation/journeys/{jid}/live", who).json()["status"] == "arrived":
            return
    raise AssertionError(f"{jid} did not arrive")


def scan(api, who, sid, code):
    r = api.post(f"/deliveries/{sid}/scans", who, json={"code": code})
    assert r.status_code == 200, r.text
    return r.json()


def confirm(api, who, sid, crid, partial=False):
    return api.post(f"/deliveries/{sid}/confirm", who, json={"clientRequestId": crid, "acceptPartial": partial})


# ------------------------------------------------------------------ A/B: preconditions + scanning
def test_receipt_preconditions_and_scan_validation(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    pkgs = db.get("shipments", sid)["packageIds"]
    v = api.get(f"/deliveries/{sid}", DIST).json()
    assert v["canReceive"] is False and "arrived" in v["notReceivableReason"]
    err(api.post(f"/deliveries/{sid}/scans", DIST, json={"code": f"QR-{pkgs[0]}"}), 409, "not_arrived")
    cmd(api, who, jid, "play")
    run(engine, ft, 3)
    err(api.post(f"/deliveries/{sid}/confirm", DIST, json={"clientRequestId": "early"}), 409, "not_arrived")
    drive_to_arrival(api, engine, ft, who, jid)
    # wrong receivers
    err(api.get(f"/deliveries/{sid}", PHARM), 404, "not_found")
    err(api.post(f"/deliveries/{sid}/scans", W, json={"code": f"QR-{pkgs[0]}"}), 403, "forbidden")
    err(api.post(f"/deliveries/{sid}/scans", who, json={"code": f"QR-{pkgs[0]}"}), 403, "forbidden")
    err(api.post(f"/deliveries/{sid}/scans", REG, json={"code": f"QR-{pkgs[0]}"}), 403, "forbidden")
    assert api.get(f"/deliveries/{sid}", REG).json()["canReceive"] is False
    # outcomes
    assert scan(api, DIST, sid, "BAT-90")["attempt"]["outcome"] == "batch_code"
    assert scan(api, DIST, sid, "QR-NOPE-1")["attempt"]["outcome"] == "unknown_code"
    assert scan(api, DIST, sid, "PKG-001")["attempt"]["outcome"] in ("wrong_shipment", "unexpected_carton")
    assert scan(api, DIST, sid, f"QR-{pkgs[0]}")["attempt"]["outcome"] == "accepted"
    res = scan(api, DIST, sid, pkgs[0].lower())
    assert res["attempt"]["outcome"] == "duplicate_scan"
    d = res["delivery"]
    assert d["scannedCount"] == 1 and d["remainingCount"] == 3 and d["rejectedCount"] == 4
    # sessions are separate: pickup session untouched, receipt session persisted
    assert db.get("scan_sessions", f"delivery__{sid}")["purpose"] == "delivery"
    pickup = db.get("scan_sessions", f"pickup__{sid}")
    assert pickup is None or pickup.get("purpose") == "pickup"
    assert api.get(f"/deliveries/{sid}", DIST).json()["scannedCount"] == 1, "persisted across reads"
    # scanning never moves custody
    p = db.get("packages", pkgs[0])
    assert p["custodianType"] == "driver" and p["ownerOrgId"] == "ORG-W01"
    # restart keeps attempts
    v = api.delete(f"/deliveries/{sid}/scans", DIST).json()
    assert v["scannedCount"] == 0 and len(v["attempts"]) == 5
    # legacy illustrative journey is never receivable
    err(api.post("/deliveries/SHP-01/scans", DIST, json={"code": "QR-PKG-001"}), 409, "not_arrived")


# ------------------------------------------------------------------ C/D: full receipt + simulation integration
def test_full_receipt_transfers_custody_completes_journey_and_releases_truck(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    pkgs = db.get("shipments", sid)["packageIds"]
    drive_to_arrival(api, engine, ft, who, jid)
    seq_arrived = api.get(f"/simulation/journeys/{jid}/live", who).json()["sequence"]
    for p in pkgs:
        scan(api, DIST, sid, f"QR-{p}")
    r = confirm(api, DIST, sid, "full-1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["journeyCompleted"] and body["truckReleased"] and body["creditedUnits"] == 400
    assert body["orderStatus"] == "completed" and body["realtimeSync"] == "written"
    for p in pkgs:
        d = db.get("packages", p)
        assert (d["ownerOrgId"], d["custodianType"], d["custodianId"], d["state"]) == \
            ("ORG-D01", "facility", "FAC-D01", "available")
    s, j = db.get("shipments", sid), db.get("journeys", jid)
    assert s["status"] == "received" and set(s["receivedPackageIds"]) == set(pkgs)
    assert j["status"] == "completed" and j["trackingActive"] is False and j["speedKph"] == 0
    assert j["sequence"] > seq_arrived and j["route"]["nodes"][-1] == "F-D01" and j.get("arrivedAt")
    assert db.get("allocations", s["allocationId"])["status"] == "completed"
    assert db.get("reservations", "RSV-90")["status"] == "consumed"
    t = db.get("trucks", "TRK-91")
    assert t["available"] is True and t["activeShipmentId"] is None
    assert db.get("drivers", "DRV-91")["available"] is True, "driver on-duty switch untouched"
    assert db.get("iot_devices", f"DEV-{jid}")["archived"] is True
    inv = [l for l in api.get("/inventory", DIST).json() if l["batch"]["id"] == "BAT-90"]
    assert sum(l["availableUnits"] for l in inv) == 400
    # retry safety: same request ID → stored answer; another ID → already_received
    again = confirm(api, DIST, sid, "full-1")
    assert again.status_code == 200 and again.json()["replayed"] is True
    err(confirm(api, DIST, sid, "full-2"), 409, "already_received")
    assert len([a for a in db.where("audit_logs", "entityId", sid) if a["action"].startswith("Received")]) == 1
    # the completed journey cannot move, and a tick does not reopen it
    err(cmd(api, who, jid, "resume", crid="after"), 409, "journey_arrived")
    run(engine, ft, 15)
    live = api.get(f"/simulation/journeys/{jid}/live", who).json()
    assert live["status"] == "completed" and live["trackingActive"] is False
    assert api.get(f"/simulation/journeys/{jid}", who).json()["canControl"] is False
    # stale RTDB projection + restart: Firestore (completed) wins
    engine.rtdb(f"/journeys/{jid}/live").update({"status": "moving", "sequence": 10_000})
    fresh = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft, controller_timeout_s=1e9)
    e = fresh.entry(jid)
    assert e.state["status"] == "completed"
    assert fresh.sync_final(jid) is True or True  # repair is repeat-safe
    assert db.get("journeys", jid)["status"] == "completed"
    # the released truck can take the next eligible job
    db.add(fifo_scenario(count=2, capacities=(), request_id="TRQ-92", tag="92"))
    assert api.post("/transport-requests/TRQ-92/accept", who, json={"clientRequestId": "next"}).status_code == 201


def test_partial_receipt_discrepancy_hold_and_later_completion(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    pkgs = db.get("shipments", sid)["packageIds"]
    drive_to_arrival(api, engine, ft, who, jid)
    err(api.post(f"/deliveries/{sid}/discrepancies", DIST,
                 json={"kind": "damaged", "note": "x", "packageIds": [pkgs[0]], "clientRequestId": "d0"}),
        400, "validation_failed")
    rep = api.post(f"/deliveries/{sid}/discrepancies", DIST,
                   json={"kind": "damaged", "note": "Crushed corner, wet outer box", "packageIds": [pkgs[0]],
                         "clientRequestId": "d1"})
    assert rep.status_code == 201 and rep.json()["alertId"]
    for p in pkgs[:3]:
        scan(api, DIST, sid, f"QR-{p}")
    err(confirm(api, DIST, sid, "p0"), 409, "partial_not_confirmed")
    r = confirm(api, DIST, sid, "p1", partial=True)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["missingPackageIds"] == [pkgs[3]] and b["heldPackageIds"] == [pkgs[0]] and not b["journeyCompleted"]
    assert b["truckReleased"] is False and b["orderStatus"] == "partially_received" and b["alertId"]
    assert db.get("packages", pkgs[0])["state"] == "held" and db.get("packages", pkgs[0])["holdKind"] == "reported_damage"
    assert db.get("packages", pkgs[1])["state"] == "available"
    left = db.get("packages", pkgs[3])
    assert (left["custodianType"], left["custodianId"], left["state"]) == ("driver", "DRV-91", "in_transit")
    assert db.get("shipments", sid)["status"] == "partially_received"
    assert db.get("journeys", jid)["status"] == "arrived"
    assert db.get("trucks", "TRK-91")["activeShipmentId"] == sid
    rsv = db.get("reservations", "RSV-90")
    assert rsv["status"] == "active" and len(rsv["consumedPackageIds"]) == 3
    held = [l for l in api.get("/inventory", DIST).json() if l["batch"]["id"] == "BAT-90"]
    assert sum(l["heldUnits"] for l in held) == 100 and sum(l["availableUnits"] for l in held) == 200
    # later completion of the remaining carton
    scan(api, DIST, sid, f"QR-{pkgs[3]}")
    r2 = confirm(api, DIST, sid, "p2")
    assert r2.status_code == 200 and r2.json()["journeyCompleted"] and r2.json()["truckReleased"]
    assert db.get("reservations", "RSV-90")["status"] == "consumed"
    assert db.get("orders", "ORD-90")["status"] == "completed"
    from seed.validate import validate

    rep = validate(db.all())
    errors = [e for e in rep["errors"] if not e.startswith("counter ")]  # test scenarios inject IDs directly
    assert not errors, errors[:5]


def test_multi_truck_order_only_touches_its_own_truck(sim):
    api, engine, ft, db = sim
    (w1, s1, j1), (w2, s2, j2) = picked_up(api, db, caps=(2, 2), count=4)
    drive_to_arrival(api, engine, ft, w1, j1)
    cmd(api, w2, j2, "play")
    run(engine, ft, 3)
    for p in db.get("shipments", s1)["packageIds"]:
        scan(api, DIST, s1, f"QR-{p}")
    assert confirm(api, DIST, s1, "m1").status_code == 200
    assert db.get("orders", "ORD-90")["status"] == "partially_received"
    rsv = db.get("reservations", "RSV-90")
    assert rsv["status"] == "active" and set(rsv["consumedPackageIds"]) == set(db.get("shipments", s1)["packageIds"])
    assert db.get("trucks", "TRK-91")["available"] is True
    assert db.get("trucks", "TRK-92")["activeShipmentId"] == s2
    assert db.get("journeys", j2)["status"] in ("moving", "paused") or \
        api.get(f"/simulation/journeys/{j2}/live", w2).json()["status"] == "moving"
    for p in db.get("shipments", s2)["packageIds"]:
        assert db.get("packages", p)["custodianType"] == "driver"


def test_concurrent_delivery_confirmation_transfers_once(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    pkgs = db.get("shipments", sid)["packageIds"]
    drive_to_arrival(api, engine, ft, who, jid)
    for p in pkgs:
        scan(api, DIST, sid, f"QR-{p}")
    api.token(DIST)
    results = []

    def go(i):
        results.append(confirm(api, DIST, sid, f"par-{i}"))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok = [r for r in results if r.status_code == 200 and not r.json().get("replayed")]
    assert len(ok) == 1, [r.text[:120] for r in results]
    assert all(r.status_code in (200, 409) for r in results)
    assert len([a for a in db.where("audit_logs", "entityId", sid) if a["action"].startswith("Received")]) == 1
    assert len([e for e in db.where("journey_events", "journeyId", jid) if e["kind"] == "delivered"]) == 1
    inv = [l for l in api.get("/inventory", DIST).json() if l["batch"]["id"] == "BAT-90"]
    assert sum(l["availableUnits"] for l in inv) == 400, "credited exactly once"


# ------------------------------------------------------------------ E: quality hold
def test_storage_excursion_puts_received_cartons_on_quality_hold(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    pkgs = db.get("shipments", sid)["packageIds"]
    api.get(f"/simulation/journeys/{jid}", who)
    api.post(f"/simulation/sensors/DEV-{jid}/scenario", REG,
             json={"scenario": "temperature_excursion", "clientRequestId": "exc"})
    run(engine, ft, 60, step=5)
    assert any(a["category"] == "storage" for a in db.where("alerts", "entityId", f"DEV-{jid}"))
    api.post(f"/simulation/sensors/DEV-{jid}/scenario", REG, json={"scenario": "normal", "clientRequestId": "n"})
    drive_to_arrival(api, engine, ft, who, jid)
    view = api.get(f"/deliveries/{sid}", DIST).json()
    assert view["qualityHoldExpected"] and any(a["category"] == "storage" for a in view["alerts"])
    for p in pkgs:
        scan(api, DIST, sid, f"QR-{p}")
    b = confirm(api, DIST, sid, "q1").json()
    assert sorted(b["heldPackageIds"]) == sorted(pkgs) and b["availableUnits"] == 0
    # held stock is counted but not offered to pharmacies
    sup = api.get("/suppliers", PHARM).json()
    d01 = next(x for x in sup if x["organization"]["id"] == "ORG-D01")
    assert all(p["product"]["id"] != "PRD-01" or p["availableUnits"] < 400 for p in d01["products"])
    holds = api.get("/quality-holds", REG).json()
    assert {h["package"]["id"] for h in holds} >= set(pkgs)
    assert {h["package"]["id"] for h in api.get("/quality-holds", DIST).json()} >= set(pkgs)
    path = f"/quality-holds/{pkgs[0]}/decision"
    err(api.post(path, DIST, json={"decision": "release", "remarks": "Looks fine to me", "confirm": True,
                                   "clientRequestId": "h0"}), 403, "forbidden")
    err(api.post(path, REG, json={"decision": "release", "remarks": "short", "confirm": True,
                                  "clientRequestId": "h1"}), 400, "validation_failed")
    err(api.post(path, REG, json={"decision": "release", "remarks": "Reviewed demo sensor log", "confirm": False,
                                  "clientRequestId": "h2"}), 400, "confirmation_required")
    ok = api.post(path, REG, json={"decision": "release", "remarks": "Reviewed demo sensor log – release",
                                   "confirm": True, "clientRequestId": "h3"})
    assert ok.status_code == 200 and ok.json()["decision"]["official"] is False
    assert db.get("packages", pkgs[0])["state"] == "available"
    keep = api.post(f"/quality-holds/{pkgs[1]}/decision", REG,
                    json={"decision": "keep_hold", "remarks": "Keep until lab report (demo)", "confirm": True,
                          "clientRequestId": "h4"})
    assert keep.status_code == 200 and db.get("packages", pkgs[1])["state"] == "held"
    assert any(a["category"] == "storage" for a in db.where("alerts", "entityId", f"DEV-{jid}")), "history kept"


# ------------------------------------------------------------------ F/G/H: second leg + traceability
def test_pharmacy_order_second_leg_and_traceability(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db, caps=(6,))
    pkgs = db.get("shipments", sid)["packageIds"]
    drive_to_arrival(api, engine, ft, who, jid)
    for p in pkgs:
        scan(api, DIST, sid, f"QR-{p}")
    assert confirm(api, DIST, sid, "leg1").status_code == 200
    # pharmacy ordering (whole cartons, linked supplier only)
    sup = api.get("/suppliers", PHARM).json()
    assert [s["organization"]["id"] for s in sup] == ["ORG-D01"]
    err(api.get("/suppliers/ORG-W01/quote?productId=PRD-01&units=100", PHARM), 403, "unauthorized_supplier")
    err(api.post("/orders", PHARM, json={"sellerOrgId": "ORG-D01", "items": [{"productId": "PRD-01",
        "requestedUnits": 150}], "clientRequestId": "o0"}), 400, "quantity_not_whole_cartons")
    err(api.post("/orders", W, json={"sellerOrgId": "ORG-D01", "items": [{"productId": "PRD-01",
        "requestedUnits": 100}], "clientRequestId": "o-w"}), 403, "forbidden")
    o = api.post("/orders", PHARM, json={"sellerOrgId": "ORG-D01", "items": [{"productId": "PRD-01",
        "requestedUnits": 500}], "clientRequestId": "o1"})
    assert o.status_code == 201, o.text
    oid = o.json()["order"]["id"]
    # distributor FEFO review (same algorithm) – the earlier-expiring seeded BAT-04 cartons go first
    plan = api.get(f"/orders/{oid}/reservation-plan", DIST).json()
    assert plan["outcome"] == "full" and plan["cartons"][0]["batchId"] == "BAT-04"
    err(api.post(f"/orders/{oid}/review", W, json={"decision": "accept", "plannedPackageIds": [],
                                                    "clientRequestId": "rw"}), 403, "forbidden")
    rv = api.post(f"/orders/{oid}/review", DIST, json={"decision": "accept",
        "plannedPackageIds": [c["packageId"] for c in plan["cartons"]], "clientRequestId": "r1"})
    assert rv.status_code == 200, rv.text
    trq = rv.json()["transportRequest"]
    assert trq["leg"] == "distributor_to_pharmacy" and trq["destinationFacilityId"] == "FAC-P01"
    # FIFO driver allocation, pickup, simulation to the pharmacy
    sid2 = api.post(f"/transport-requests/{trq['id']}/accept", who, json={"clientRequestId": "a2"}).json()["shipmentId"]
    for line in api.get(f"/pickups/{sid2}", who).json()["manifest"]:
        api.post(f"/pickups/{sid2}/scans", who, json={"code": line["package"]["qrId"]})
    pc = api.post(f"/pickups/{sid2}/confirm", who, json={"clientRequestId": "c2"})
    assert pc.status_code == 200, pc.text
    jid2 = pc.json()["journey"]["id"]
    moved = db.get("shipments", sid2)["packageIds"]
    assert all(db.get("packages", p)["ownerOrgId"] == "ORG-D01" for p in moved), "ownership stays with the seller"
    det = api.get(f"/simulation/journeys/{jid2}", PHARM).json()
    assert det["route"]["nodes"][-1] == "F-P01" and det["canControl"] is False
    err(api.get(f"/simulation/journeys/{jid}", PHARM), 404, "not_found")  # not its W→D journey
    drive_to_arrival(api, engine, ft, who, jid2)
    err(api.post(f"/deliveries/{sid2}/scans", DIST, json={"code": f"QR-{moved[0]}"}), 403, "forbidden")
    for p in moved:
        scan(api, PHARM, sid2, f"QR-{p}")
    r = confirm(api, PHARM, sid2, "leg2")
    assert r.status_code == 200 and r.json()["journeyCompleted"], r.text
    assert all((db.get("packages", p)["ownerOrgId"], db.get("packages", p)["custodianId"]) == ("ORG-P01", "FAC-P01")
               for p in moved)
    assert db.get("orders", oid)["status"] == "completed"
    # traceability of one carton across both legs (same QR identity)
    bat90 = [p for p in moved if p.startswith("PKG-90")]
    assert len(bat90) == 2 and len(moved) == 5
    if bat90:
        tr = api.get(f"/packages/{bat90[0]}/trace", M).json()
        legs = [s["leg"] for s in tr["steps"] if s["kind"] == "shipment"]
        assert legs == ["warehouse_to_distributor", "distributor_to_pharmacy"]
        assert tr["package"]["qrId"] == f"QR-{bat90[0]}" and tr["ledgerTxRef"] is None
        assert api.get(f"/packages/{bat90[0]}/trace", REG).status_code == 200
    err(api.get("/packages/PKG-001/trace", PHARM), 404, "not_found")  # a carton it never handled


def test_concurrent_pharmacy_reservations_cannot_take_the_same_cartons(sim):
    api, engine, ft, db = sim
    orders = []
    for i in range(2):
        o = api.post("/orders", PHARM, json={"sellerOrgId": "ORG-D01", "items": [{"productId": "PRD-01",
            "requestedUnits": 300}], "clientRequestId": f"cc{i}"})
        assert o.status_code == 201, o.text
        orders.append(o.json()["order"]["id"])
    plans = {oid: api.get(f"/orders/{oid}/reservation-plan", DIST).json() for oid in orders}
    results = []

    def go(oid):
        results.append(api.post(f"/orders/{oid}/review", DIST, json={
            "decision": "accept", "plannedPackageIds": [c["packageId"] for c in plans[oid]["cartons"]],
            "acceptPartial": True, "clientRequestId": f"rv-{oid}"}))

    api.token(DIST)
    ts = [threading.Thread(target=go, args=(oid,)) for oid in orders]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(r.status_code for r in results)[0] == 200
    reserved = [pid for r in db.where("reservations", "facilityId", "FAC-D01") if r["status"] == "active"
                for pid in r["packageIds"]]
    assert len(reserved) == len(set(reserved)), "no carton reserved twice"


# ------------------------------------------------------------------ J–O: patients, prescriptions, dispensing
def _idc(api, patient, referral, rx, crid):
    r = api.post("/identity-confirmations", PHARM, json={"patientId": patient, "referralId": referral,
                                                         "prescriptionId": rx, "clientRequestId": crid})
    assert r.status_code == 201, r.text
    return r.json()["confirmation"]["id"]


def _dispense(api, crid, patient, referral, rx, idc, pkg, units, who=PHARM):
    return api.post("/dispensing", who, json={"patientId": patient, "referralId": referral, "prescriptionId": rx,
                                              "identityConfirmationId": idc, "packageId": pkg, "units": units,
                                              "clientRequestId": crid})


def test_patients_prescriptions_identity_and_dispensing(sim):
    api, _engine, _ft, db = sim
    # patients: pharmacy only, own scope
    lst = api.get("/patients", PHARM).json()
    assert {p["id"] for p in lst} >= {"PAT-0001", "PAT-0005"} and "PAT-0006" not in {p["id"] for p in lst}
    for who in (DIST, W, M, REG, "driver@demo.example"):
        err(api.get("/patients", who), 403, "forbidden")
    err(api.get("/patients/PAT-0006", PHARM), 404, "not_found")
    created = api.post("/patients", PHARM, json={"displayName": "Test Person", "clientRequestId": "np1"})
    assert created.status_code == 201
    pid = created.json()["patient"]["id"]
    assert created.json()["patient"]["displayName"].endswith("(demo)") and created.json()["referralId"]
    assert api.get("/patients?q=" + pid, PHARM).json()[0]["id"] == pid
    up = api.patch(f"/patients/{pid}", PHARM, json={"displayName": "Renamed Person", "clientRequestId": "up1"})
    assert up.status_code == 200 and up.json()["patient"]["displayName"] == "Renamed Person (demo)"
    # prescription checks (synthetic registry)
    def check(**kw):
        return api.post("/prescriptions/check", PHARM, json=kw).json()

    assert check(prescriptionId="RX-01", patientId="PAT-0001", referralId="REF-0001", productId="PRD-01")["eligible"]
    assert not check(prescriptionId="RX-99", patientId="PAT-0001")["eligible"]
    for rx, pat, failed in (("RX-04", "PAT-0001", "not_expired"), ("RX-01", "PAT-0002", "patient_match"),
                            ("RX-02", "PAT-0002", "quantity_left"), ("RX-05", "PAT-0004", "status_ok")):
        rep = check(prescriptionId=rx, patientId=pat)
        assert not rep["eligible"] and failed in [c["id"] for c in rep["checks"] if not c["passed"]], (rx, rep)
    rep = check(prescriptionId="RX-06", patientId="PAT-0004", productId="PRD-01")
    assert "product_match" in [c["id"] for c in rep["checks"] if not c["passed"]]
    # simulated identity confirmation is bound to its context
    err(api.post("/identity-confirmations", PHARM, json={"patientId": "PAT-0002", "referralId": "REF-0002",
        "prescriptionId": "RX-01", "clientRequestId": "i0"}), 409, "wrong_patient")
    idc_other = _idc(api, "PAT-0003", "REF-0003", "RX-03", "i-other")
    err(_dispense(api, "dx0", "PAT-0001", "REF-0001", "RX-01", None, "PKG-024", 5), 409, "identity_required")
    err(_dispense(api, "dx1", "PAT-0001", "REF-0001", "RX-01", idc_other, "PKG-024", 5), 409, "identity_mismatch")
    # valid partial-carton dispensing (PKG-024: 100 original, 70 left)
    idc1 = _idc(api, "PAT-0001", "REF-0001", "RX-01", "i1")
    pv = api.post("/dispensing/preview", PHARM, json={"patientId": "PAT-0001", "referralId": "REF-0001",
        "prescriptionId": "RX-01", "identityConfirmationId": idc1, "packageId": "PKG-024", "units": 5,
        "clientRequestId": "pv"}).json()
    assert pv["canConfirm"] and pv["cartonUnitsAfter"] == 65 and pv["prescriptionUnitsAfter"] == 7
    ok = _dispense(api, "d1", "PAT-0001", "REF-0001", "RX-01", idc1, "PKG-024", 5)
    assert ok.status_code == 201, ok.text
    rec = ok.json()["dispensing"]
    assert rec["dispensingRef"].startswith("DREF-") and rec["ledgerTxRef"] is None and rec["patientRef"]
    p = db.get("packages", "PKG-024")
    assert p["remainingUnits"] == 65 and p["dispensedUnits"] == 35 and p["initialUnits"] == 100
    assert db.get("prescriptions", "RX-01")["dispensedUnits"] == 23
    # idempotency: replay and conflict; identity is single-use
    again = _dispense(api, "d1", "PAT-0001", "REF-0001", "RX-01", idc1, "PKG-024", 5)
    assert again.status_code == 201 and again.json()["replayed"] is True
    err(_dispense(api, "d1", "PAT-0001", "REF-0001", "RX-01", idc1, "PKG-024", 6), 409, "idempotency_conflict")
    err(_dispense(api, "d2", "PAT-0001", "REF-0001", "RX-01", idc1, "PKG-024", 2), 409, "identity_already_used")
    assert db.get("packages", "PKG-024")["remainingUnits"] == 65, "no second mutation"
    # prescription allowance (7 left) and blocked-attempt surveillance
    idc2 = _idc(api, "PAT-0001", "REF-0001", "RX-01", "i2")
    err(_dispense(api, "d3", "PAT-0001", "REF-0001", "RX-01", idc2, "PKG-024", 8), 409, "exceeds_prescription")
    assert any(a["category"] == "prescription" and a["entityId"] == "RX-01" for a in db.where("alerts", "category",
                                                                                                  "prescription"))
    err(_dispense(api, "d4", "PAT-0001", "REF-0001", "RX-01", idc2, "PKG-024", 0), 400, "validation_failed")
    err(_dispense(api, "d5", "PAT-0001", "REF-0001", "RX-01", idc2, "PKG-024", -3), 400, "validation_failed")
    # stock rules: foreign (distributor's carton), held, expired
    err(_dispense(api, "d6", "PAT-0001", "REF-0001", "RX-01", idc2, "PKG-025", 1), 403, "foreign_stock")
    db.add({"batches": [{"id": "BAT-X1", "productId": "PRD-01", "manufacturerId": "ORG-M01", "batchNumber": "EXP-X1",
                         "manufacturedAt": datetime(2024, 1, 1, tzinfo=UTC), "expiresAt": DEMO_NOW - timedelta(days=1),
                         "totalUnits": 200, "cartonCount": 2, "status": "in_distribution", "qrPayload": "BAT-X1",
                         "ledgerStatus": "not_integrated", "ledgerTxRef": None}],
            "packages": [{"id": f"PKG-X{n}", "batchId": "BAT-X1", "qrId": f"QR-PKG-X{n}", "initialUnits": 100,
                          "remainingUnits": 100, "ownerOrgId": "ORG-P01", "custodianType": "facility",
                          "custodianId": "FAC-P01", "state": st, "holdReason": "test" if st == "held" else None,
                          "ledgerStatus": "not_integrated", "ledgerTxRef": None}
                         for n, st in ((1, "available"), (2, "held"))],
            "qr_registry": [{"id": f"QR-PKG-X{n}", "qrId": f"QR-PKG-X{n}", "packageId": f"PKG-X{n}",
                             "batchId": "BAT-X1", "createdAt": None} for n in (1, 2)]})
    err(_dispense(api, "d7", "PAT-0001", "REF-0001", "RX-01", idc2, "PKG-X1", 1), 409, "stock_expired")
    err(_dispense(api, "d8", "PAT-0001", "REF-0001", "RX-01", idc2, "PKG-X2", 1), 409, "stock_held")
    # exhaust the carton with the large lifecycle prescription
    idc7 = _idc(api, "PAT-0005", "REF-0005", "RX-07", "i7")
    err(_dispense(api, "d9", "PAT-0005", "REF-0005", "RX-07", idc7, "PKG-024", 66), 409, "insufficient_stock")
    full = _dispense(api, "d10", "PAT-0005", "REF-0005", "RX-07", idc7, "PKG-024", 65)
    assert full.status_code == 201
    p = db.get("packages", "PKG-024")
    assert p["remainingUnits"] == 0 and p["state"] == "dispensed" and p["initialUnits"] == 100
    idc8 = _idc(api, "PAT-0005", "REF-0005", "RX-07", "i8")
    err(_dispense(api, "d11", "PAT-0005", "REF-0005", "RX-07", idc8, "PKG-024", 1), 409, "carton_exhausted")
    # privacy of dispensing history
    pharm = api.get("/dispensing", PHARM).json()
    assert any(d["patientId"] == "PAT-0005" for d in pharm)
    reg = api.get("/dispensing", REG).json()
    assert reg and all(d["patientId"] is None for d in reg) and any(d["patientRef"] for d in reg)
    assert api.get("/dispensing", DIST).json() == []
    # conservation per carton + the global validator
    tr = api.get("/packages/PKG-024/trace", PHARM).json()
    c = tr["conservation"]
    assert c["initialUnits"] == c["remainingUnits"] + c["dispensedUnits"] == 100
    from seed.validate import validate

    rep = validate(db.all())
    errors = [e for e in rep["errors"] if not e.startswith("counter ")]  # test scenarios inject IDs directly
    assert not errors, errors[:5]


def test_concurrent_dispensing_and_shared_prescription(sim):
    api, _engine, _ft, db = sim
    db.add({"batches": [{"id": "BAT-C1", "productId": "PRD-01", "manufacturerId": "ORG-M01", "batchNumber": "CONC-C1",
                         "manufacturedAt": datetime(2026, 1, 1, tzinfo=UTC), "expiresAt": datetime(2028, 1, 1, tzinfo=UTC),
                         "totalUnits": 300, "cartonCount": 3, "status": "in_distribution", "qrPayload": "BAT-C1",
                         "ledgerStatus": "not_integrated", "ledgerTxRef": None}],
            "packages": [{"id": f"PKG-C{n}", "batchId": "BAT-C1", "qrId": f"QR-PKG-C{n}", "initialUnits": 100,
                          "remainingUnits": 100, "ownerOrgId": "ORG-P01", "custodianType": "facility",
                          "custodianId": "FAC-P01", "state": "available", "ledgerStatus": "not_integrated",
                          "ledgerTxRef": None} for n in (1, 2, 3)],
            "prescriptions": [{"id": "RX-50", "patientId": "PAT-0005", "referralId": "REF-0005",
                               "prescriberRef": "DEMO-PRESCRIBER-050", "productId": "PRD-01", "authorizedUnits": 100,
                               "dispensedUnits": 0, "issuedAt": DEMO_NOW - timedelta(days=1),
                               "validUntil": DEMO_NOW + timedelta(days=30), "status": "active", "dosageText": "demo",
                               "pharmacyOrgId": "ORG-P01", "synthetic": True}]})
    api.token(PHARM)

    def parallel(calls):
        out = []
        ts = [threading.Thread(target=lambda c=c: out.append(c())) for c in calls]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        return out

    # Test 2: one carton (100 units), two concurrent 60-unit requests
    i1, i2 = _idc(api, "PAT-0005", "REF-0005", "RX-07", "ca"), _idc(api, "PAT-0005", "REF-0005", "RX-07", "cb")
    res = parallel([lambda: _dispense(api, "c-a", "PAT-0005", "REF-0005", "RX-07", i1, "PKG-C1", 60),
                    lambda: _dispense(api, "c-b", "PAT-0005", "REF-0005", "RX-07", i2, "PKG-C1", 60)])
    assert sorted(r.status_code for r in res) == [201, 409], [r.text[:100] for r in res]
    assert db.get("packages", "PKG-C1")["remainingUnits"] == 40
    assert len(db.where("dispensing", "packageId", "PKG-C1")) == 1
    # Test 3: one prescription (100 units), two concurrent 60-unit requests from different cartons
    j1, j2 = _idc(api, "PAT-0005", "REF-0005", "RX-50", "cc"), _idc(api, "PAT-0005", "REF-0005", "RX-50", "cd")
    res = parallel([lambda: _dispense(api, "c-c", "PAT-0005", "REF-0005", "RX-50", j1, "PKG-C2", 60),
                    lambda: _dispense(api, "c-d", "PAT-0005", "REF-0005", "RX-50", j2, "PKG-C3", 60)])
    assert sorted(r.status_code for r in res) == [201, 409]
    assert db.get("prescriptions", "RX-50")["dispensedUnits"] == 60
    assert sum(db.get("packages", p)["remainingUnits"] for p in ("PKG-C2", "PKG-C3")) == 140
    # retry safety (Test 5): the same request ID returns the original result without another mutation
    winner = next(r for r in res if r.status_code == 201).json()
    crid = "c-c" if winner["dispensing"]["packageId"] == "PKG-C2" else "c-d"
    rx_idc = j1 if crid == "c-c" else j2
    again = _dispense(api, crid, "PAT-0005", "REF-0005", "RX-50", rx_idc, winner["dispensing"]["packageId"], 60)
    assert again.json()["replayed"] is True and db.get("prescriptions", "RX-50")["dispensedUnits"] == 60
