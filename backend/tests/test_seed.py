"""The Python generator reproduces the Stage 2 Dart seed exactly (golden JSON)."""

import json
from collections import Counter
from pathlib import Path

from app.clock import DEMO_NOW
from app.operations import Ctx
from app.records import project, to_wire
from app.store import MemoryData
from seed.baseline import SEED_VERSION, auth_accounts, build_baseline
from seed.large import build_large
from seed.validate import validate

GOLDEN = Path(__file__).parent / "golden" / "stage2_seed.json"


def _python_as_wire(col):
    """Python baseline → the same JSON shape the Dart exporter writes."""
    mem = MemoryData(col)
    ctx = Ctx(mem, None)
    out = {}
    for name in json.loads(GOLDEN.read_text(encoding="utf-8")):
        if name == "orders":
            out[name] = [to_wire(ctx.order_json(o)) for o in sorted(col["orders"], key=lambda d: d["seq"])]
        else:
            out[name] = [to_wire(project(name, d)) for d in sorted(col[name], key=lambda d: d["seq"])]
    return out


def test_python_baseline_equals_dart_seed_golden():
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    mine = _python_as_wire(build_baseline())
    for name, records in golden.items():
        assert len(mine[name]) == len(records), name
        for g, p in zip(records, mine[name]):
            # Every field of the Dart record exists in Python with the same value and in the
            # same order. Python may add documented fields (ledger fields on more records).
            for key, value in g.items():
                assert key in p, f"{name}: missing {key}"
                assert p[key] == value, f"{name}/{g.get('id', g.get('uid'))}.{key}: {p[key]!r} != {value!r}"


def test_baseline_is_deterministic_and_counts_match_stage2():
    a, b = build_baseline(), build_baseline()
    assert to_wire(a) == to_wire(b)
    assert len(a["users"]) == 11 and len(auth_accounts(a)) == 11
    assert len(a["batches"]) == 4 and len(a["packages"]) == 27
    assert Counter(p["batchId"] for p in a["packages"]) == {"BAT-01": 12, "BAT-02": 6, "BAT-03": 5, "BAT-04": 4}
    assert len(a["supply_links"]) == 6 and len(a["reservations"]) == 3 and len(a["allocations"]) == 3
    assert len(a["shipments"]) == 6 and len(a["orders"]) == 5 and len(a["transport_requests"]) == 3
    assert {u["uid"] for u in a["users"] if u["role"] == "regulator"} == {"USR-R01"}
    assert all("password" not in u for u in a["users"]), "passwords are never stored in Firestore"


def test_anchor_shifts_relative_times_only():
    later = build_baseline(DEMO_NOW.replace(day=29))
    base = build_baseline()
    assert later["orders"][0]["requestedAt"] - base["orders"][0]["requestedAt"] == DEMO_NOW.replace(day=29) - DEMO_NOW
    assert later["orders"][3]["requestedAt"] == base["orders"][3]["requestedAt"]  # absolute date (ORD-04)


def test_baseline_validates():
    report = validate(build_baseline())
    assert report["ok"], report["errors"]
    assert report["summary"]["cartons"] == 27
    assert report["summary"]["cartonsByCustodian"] == {"driver": 4, "facility": 17, "shipment": 6}
    assert report["summary"]["unitsByFacility"]["FAC-W01"] == {"reserved": 200, "available": 600}


def test_large_mode_is_deterministic_and_valid():
    a, b = build_large(scale=3), build_large(scale=3)
    assert to_wire(a) == to_wire(b)
    report = validate(a)
    assert report["ok"], report["errors"]
    assert len(a["packages"]) > 27 and len(a["drivers"]) == 12
    assert all(d.get("synthetic") for d in a["batches"][4:])


def test_validator_catches_broken_data():
    col = build_baseline()
    col["packages"][0]["custodianId"] = "SHP-99"
    col["packages"][1]["custodianType"] = "shipment"
    col["allocations"][0]["packageIds"] = col["allocations"][0]["packageIds"] + ["PKG-005"] * 3
    col["batches"][0]["totalUnits"] = 999
    col["transport_requests"][0]["remainingCartons"] = 5
    col["batches"][1]["ledgerTxRef"] = "0xabc"
    report = validate(col)
    text = "\n".join(report["errors"])
    assert not report["ok"]
    for expected in ["custodian", "exceed truck capacity", "≠ batch total", "allocated", "ledgerTxRef"]:
        assert expected in text, expected


def test_seed_version():
    assert SEED_VERSION == "stage3-baseline-v1"
