"""REAL parallel requests against FastAPI (uvicorn threads) + the Firestore emulator.

Each test fires its requests from separate threads released by one barrier, so
they hit the server at the same moment. Correctness comes only from Firestore
transactions (there is no Python lock anywhere in the backend).
"""

import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from tests.conftest import Api
from tests.scenarios import fifo_scenario

pytestmark = pytest.mark.emulator

EVIDENCE: dict = {}


def parallel(api: Api, calls):
    """calls: list of (method, path, email, json). Returns responses in the same order."""
    tokens = [api.token(email) for _, _, email, _ in calls]  # sign in first, outside the timed part
    barrier = threading.Barrier(len(calls))

    def go(i):
        method, path, _, body = calls[i]
        with httpx.Client(timeout=120) as c:
            barrier.wait()
            t0 = time.perf_counter()
            r = c.request(method, api.base + path, json=body, headers={"Authorization": f"Bearer {tokens[i]}"})
            return r, time.perf_counter() - t0

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        results = list(pool.map(go, range(len(calls))))
    return [r for r, _ in results], [t for _, t in results]


def test_100_cartons_six_20_carton_trucks_in_parallel(api: Api, fresh_db):
    fresh_db.add(fifo_scenario(count=100, capacities=(20,) * 6))
    calls = [("POST", "/transport-requests/TRQ-90/accept", f"driver{91 + i}@demo.example",
              {"clientRequestId": f"par-{i}"}) for i in range(6)]
    responses, durations = parallel(api, calls)
    statuses = Counter(r.status_code for r in responses)
    assert statuses == {201: 5, 409: 1}, [r.text for r in responses]
    winners = [r.json() for r in responses if r.status_code == 201]
    loser = next(r.json() for r in responses if r.status_code == 409)
    assert loser["code"] == "request_closed"
    assert sorted(w["allocatedCartons"] for w in winners) == [20] * 5

    allocs = [a for a in fresh_db.where("allocations", "requestId", "TRQ-90")]
    cartons = [p for a in allocs for p in a["packageIds"]]
    assert len(allocs) == 5 and len(cartons) == 100 and len(set(cartons)) == 100  # no overlap
    assert sorted(cartons) == sorted(fresh_db.get("transport_requests", "TRQ-90")["packageIds"])
    req = fresh_db.get("transport_requests", "TRQ-90")
    assert (req["remainingCartons"], req["status"]) == (0, "filled")
    assert fresh_db.get("orders", "ORD-90")["status"] == "allocated"
    busy = [t for t in (fresh_db.get("trucks", f"TRK-{91 + i}") for i in range(6)) if not t["available"]]
    assert len(busy) == 5 and all(t["activeShipmentId"] for t in busy)
    loser_truck = fresh_db.get("trucks", f"TRK-{91 + responses.index(next(r for r in responses if r.status_code == 409))}")
    assert loser_truck["available"] and loser_truck["activeShipmentId"] is None
    # Exactly one audit record and one driver notification per successful acceptance – no duplicates
    # from transaction retries.
    events = [e for e in fresh_db.where("audit_logs", "entityId", "TRQ-90")]
    assert len(events) == 5
    driver_notes = [n for i in range(6) for n in fresh_db.where("notifications", "recipientUid", f"USR-DRV{91 + i}")]
    assert len(driver_notes) == 5
    warehouse_notes = [n for n in fresh_db.where("notifications", "recipientUid", "USR-W01") if "TRQ-90" in n["message"]]
    assert len(warehouse_notes) == 5
    assert len(fresh_db.where("shipments", "orderId", "ORD-90")) == 5
    EVIDENCE["fifo"] = {"statuses": dict(statuses), "allocated": [w["allocatedCartons"] for w in winners],
                        "loser": loser["code"], "distinctCartons": len(set(cartons)),
                        "maxRequestSeconds": round(max(durations), 2)}
    print("\nFIFO parallel evidence:", EVIDENCE["fifo"])


def test_one_driver_two_requests_at_once(api: Api, fresh_db):
    fresh_db.add(fifo_scenario(count=10, capacities=(20,), request_id="TRQ-91", tag="91", first_driver=97))
    extra = fifo_scenario(count=10, capacities=(), request_id="TRQ-92", tag="92")
    fresh_db.add(extra)
    calls = [("POST", f"/transport-requests/{rid}/accept", "driver97@demo.example", {"clientRequestId": f"two-{rid}"})
             for rid in ("TRQ-91", "TRQ-92")]
    responses, _ = parallel(api, calls)
    assert sorted(r.status_code for r in responses) == [201, 409], [r.text for r in responses]
    assert next(r for r in responses if r.status_code == 409).json()["code"] == "active_allocation_exists"
    open_allocs = [a for a in fresh_db.where("allocations", "driverId", "DRV-97") if a["status"] == "assigned"]
    assert len(open_allocs) == 1
    EVIDENCE["one_driver"] = [r.status_code for r in responses]


def test_concurrent_duplicate_batch_numbers(api: Api, fresh_db):
    body = {"productId": "PRD-01", "batchNumber": "RACE-001", "manufacturedOn": "2026-11-28",
            "expiresOn": "2028-01-01", "totalUnits": 200, "cartonUnits": [100, 100]}
    calls = [("POST", "/batches", "manufacturer@demo.example", {**body, "clientRequestId": f"race-{i}"})
             for i in range(4)]
    responses, _ = parallel(api, calls)
    assert Counter(r.status_code for r in responses) == {201: 1, 409: 3}, [r.text for r in responses]
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"duplicate_batch_number"}
    race = [b for b in fresh_db.where("batches", "batchNumber", "RACE-001")]
    assert len(race) == 1
    pkgs = fresh_db.where("packages", "batchId", race[0]["id"])
    assert len(pkgs) == 2 and len({p["id"] for p in pkgs}) == 2


def test_concurrent_unique_ids(api: Api, fresh_db):
    calls = [("POST", "/batches", "manufacturer@demo.example",
              {"clientRequestId": f"ids-{i}", "productId": "PRD-01", "batchNumber": f"IDS-{i:03d}",
               "manufacturedOn": "2026-11-28", "expiresOn": "2028-01-01", "totalUnits": 300,
               "cartonUnits": [100, 100, 100]}) for i in range(5)]
    responses, _ = parallel(api, calls)
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
    batch_ids = [r.json()["batch"]["id"] for r in responses]
    pkg_ids = [p["id"] for r in responses for p in r.json()["packages"]]
    assert len(set(batch_ids)) == 5 and len(set(pkg_ids)) == 15
    assert sorted(batch_ids) == [f"BAT-{n:02d}" for n in range(5, 10)]


def test_concurrent_stock_reservation(api: Api, fresh_db):
    """Two pending orders compete for the same 600 units: only one may reserve them."""
    o1 = api.post("/orders", "distributor@demo.example",
                  json={"clientRequestId": "c1", "sellerOrgId": "ORG-W01",
                        "items": [{"productId": "PRD-01", "requestedUnits": 600}]}).json()["order"]["id"]
    plans = {oid: [c["packageId"] for c in api.get(f"/orders/{oid}/reservation-plan",
                                                   "warehouse@demo.example").json()["cartons"]]
             for oid in (o1, "ORD-05")}
    calls = [("POST", f"/orders/{oid}/review", "warehouse@demo.example",
              {"clientRequestId": f"rv-{oid}", "decision": "accept", "plannedPackageIds": plans[oid]})
             for oid in (o1, "ORD-05")]
    responses, _ = parallel(api, calls)
    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    # The loser's plan is recomputed inside its (retried) transaction: if the 600-unit order won, nothing is
    # left (insufficient_stock, contract §7.6 order); if ORD-05 won, the plan shrank (plan_changed).
    assert next(r for r in responses if r.status_code == 409).json()["code"] in (
        "insufficient_stock", "plan_changed", "already_reserved")
    reserved = [p for p in fresh_db.all()["packages"] if p["state"] == "reserved"]
    active = [r for r in fresh_db.all()["reservations"] if r["status"] == "active"]
    ids = [p for r in active for p in r["packageIds"]]
    assert len(ids) == len(set(ids)), "a carton is never in two active reservations"
    assert len(reserved) == 2 + len(next(r for r in responses if r.status_code == 200).json()["reservation"]["packageIds"])


def test_parallel_retries_with_same_key_create_one_order(api: Api, fresh_db):
    body = {"clientRequestId": "same-key", "sellerOrgId": "ORG-W01",
            "items": [{"productId": "PRD-01", "requestedUnits": 200}]}
    responses, _ = parallel(api, [("POST", "/orders", "distributor@demo.example", body)] * 4)
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
    assert len({r.json()["order"]["id"] for r in responses}) == 1
    assert len([o for o in fresh_db.all()["orders"] if o["requestedBy"] == "USR-D01" and o["status"] == "pending"]) == 1
    assert len(fresh_db.where("idempotency_keys", "clientRequestId", "same-key")) == 1
