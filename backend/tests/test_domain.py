"""Pure rules ported from frontend/lib/domain (FEFO, FIFO, batch validation)."""

from datetime import datetime, timedelta

from app import domain as D
from app.clock import DEMO_NOW, UTC


def utc(*a):
    return datetime(*a, tzinfo=UTC)


def cand(pid, bid, expires, units=100, initial=100, state="available"):
    return D.Candidate({"id": pid, "batchId": bid, "remainingUnits": units, "initialUnits": initial, "state": state},
                       {"id": bid, "expiresAt": expires})


def test_allocation_size_is_min_of_capacity_and_remaining():
    assert D.allocation_size(20, 100) == 20
    assert D.allocation_size(6, 4) == 4
    assert D.allocation_size(4, 0) == 0
    assert D.allocation_size(0, 5) == 0


def test_simulate_fifo_worked_examples():
    assert D.simulate_fifo(100, [20] * 6) == [20, 20, 20, 20, 20, 0]
    assert D.simulate_fifo(30, [6, 4, 2, 20]) == [6, 4, 2, 18]
    out = D.simulate_fifo(30, [4, 2])
    assert out == [4, 2] and 30 - sum(out) == 24


def test_next_cartons_keeps_pool_order_and_skips_allocated():
    pool = [f"P{i}" for i in range(10)]
    assert D.next_cartons(pool, {"P0", "P2"}, 3) == ["P1", "P3", "P4"]
    assert D.next_cartons(pool, set(pool), 3) == []


def test_fefo_orders_by_expiry_batch_then_carton():
    c = [cand("PKG-3", "B2", utc(2028, 1, 1)), cand("PKG-1", "B1", utc(2027, 1, 1)),
         cand("PKG-2", "B1", utc(2027, 1, 1)), cand("PKG-0", "B3", utc(2027, 1, 1))]
    sel = D.select_fefo(c, 300, DEMO_NOW, set())
    assert [x.package["id"] for x in sel.selected] == ["PKG-1", "PKG-2", "PKG-0"]


def test_fefo_strict_stop_never_skips_to_a_smaller_later_carton():
    c = [cand("A", "B1", utc(2027, 1, 1), units=100, initial=100),
         cand("B", "B2", utc(2027, 2, 1), units=200, initial=200),
         cand("C", "B3", utc(2027, 3, 1), units=100, initial=100)]
    sel = D.select_fefo(c, 200, DEMO_NOW, set())
    assert [x.package["id"] for x in sel.selected] == ["A"]  # B does not fit, C must not jump the queue
    assert sel.selected_units == 100


def test_fefo_exclusions():
    expired = cand("E", "BX", DEMO_NOW - timedelta(days=1))
    held = cand("H", "B1", utc(2028, 1, 1), state="held")
    reserved = cand("R", "B1", utc(2028, 1, 1), state="reserved")
    allocated = cand("L", "B1", utc(2028, 1, 1))
    opened = cand("O", "B1", utc(2028, 1, 1), units=70, initial=100)
    transit = cand("T", "B1", utc(2028, 1, 1), state="in_transit")
    sel = D.select_fefo([expired, held, reserved, allocated, opened, transit], 1000, DEMO_NOW, {"L"})
    reasons = {c.package["id"]: r for c, r in sel.excluded}
    assert reasons == {"E": "expired", "H": "held", "R": "reserved", "L": "allocated", "O": "opened",
                       "T": "not_available"}
    assert sel.selected == []


def test_whole_carton_options_never_round_silently():
    c = [cand(f"P{i}", "B1", utc(2028, 1, 1)) for i in range(6)]
    assert D.whole_carton_options(c, 250) == {"lowerUnits": 200, "lowerCartons": 2, "higherUnits": 300,
                                              "higherCartons": 3}
    assert D.whole_carton_options(c, 600)["higherUnits"] is None
    assert D.whole_carton_options(c, 750) == {"lowerUnits": 600, "lowerCartons": 6, "higherUnits": None,
                                              "higherCartons": None}


def test_batch_rules():
    product = {"shelfLifeDays": 730}
    ok = dict(product=product, batch_number="trm-2611-d", manufactured_on=utc(2026, 11, 28),
              expires_on=utc(2028, 11, 27), total_units=1000, carton_units=[100] * 10, today=DEMO_NOW)
    assert D.validate_batch_fields(**ok) == {}
    assert D.normalize_batch_number(" trm-2611-d ") == "TRM-2611-D"
    assert "cartonUnits" in D.validate_batch_fields(**{**ok, "carton_units": [100] * 9})
    assert "must match" in D.validate_batch_fields(**{**ok, "carton_units": [100] * 9})["cartonUnits"]
    assert "manufacturedOn" in D.validate_batch_fields(**{**ok, "manufactured_on": utc(2026, 11, 29)})
    assert "expiresOn" in D.validate_batch_fields(**{**ok, "expires_on": utc(2029, 1, 1)})  # > shelf life
    assert "expiresOn" in D.validate_batch_fields(**{**ok, "manufactured_on": utc(2024, 1, 1),
                                                       "expires_on": utc(2025, 1, 1)})  # already expired
    assert "batchNumber" in D.validate_batch_fields(**{**ok, "batch_number": "a b"})
    assert "cartonUnits" in D.validate_batch_fields(**{**ok, "carton_units": [1] * 61, "total_units": 61})
    assert "totalUnits" in D.validate_batch_fields(**{**ok, "total_units": 100_001, "carton_units": [100_001]})
    assert D.split_evenly(1001, 10) == [101] + [100] * 9 and sum(D.split_evenly(1001, 10)) == 1001


def test_formatting_matches_dart():
    assert D.format_count(1234567) == "1,234,567"
    assert D.plural(1, "carton") == "1 carton" and D.plural(2, "carton") == "2 cartons"
    assert D.format_date(utc(2027, 1, 19, 20)) == "20 Jan 2027"  # IST is UTC+5:30
