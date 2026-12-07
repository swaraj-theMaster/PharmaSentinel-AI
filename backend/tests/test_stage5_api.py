"""Stage 5 over real HTTP + Auth / Firestore / Realtime Database emulators (test ports only)."""

from __future__ import annotations

import threading
from collections import Counter

import httpx
import pytest

from tests.conftest import Api
from tests.scenarios import fifo_scenario
from tests.test_api import bearer, err
from tests.test_stage4_unit import decode_png

pytestmark = pytest.mark.emulator

D1, D2 = "driver91@demo.example", "driver92@demo.example"
W, M, DIST, PHARM, REG = ("warehouse@demo.example", "manufacturer@demo.example", "distributor@demo.example",
                          "pharmacy@demo.example", "regulator@demo.example")


def prepare(api: Api, fresh_db, count=6, caps=(4, 2)) -> list[str]:
    """ORD-90 with `count` reserved cartons; trucks of `caps` accept through the API (multi-truck order)."""
    fresh_db.add(fifo_scenario(count=count, capacities=caps))
    out = []
    for i in range(len(caps)):
        r = api.post("/transport-requests/TRQ-90/accept", f"driver{91 + i}@demo.example",
                     json={"clientRequestId": f"acc-{i}"})
        assert r.status_code == 201, r.text
        out.append(r.json()["shipmentId"])
    return out


def scan(api, who, sid, code):
    r = api.post(f"/pickups/{sid}/scans", who, json={"code": code})
    assert r.status_code == 200, r.text
    return r.json()["attempt"]["outcome"]


def test_pickup_end_to_end_with_real_qr_and_multi_truck(api: Api, fresh_db):
    s1, s2 = prepare(api, fresh_db)
    view = api.get(f"/pickups/{s1}", D1).json()
    assert view["totalCartons"] == 4 and view["canScan"] and not view["canConfirm"] and view["pickupStatus"] == "not_started"
    err(api.get(f"/pickups/{s1}", D2), 404, "not_found")
    err(api.get(f"/pickups/{s1}", PHARM), 404, "not_found")
    assert api.get(f"/pickups/{s1}", W).json()["canScan"] is False  # source warehouse: read-only
    err(api.post(f"/pickups/{s1}/scans", W, json={"code": "QR-PKG-90001"}), 403, "forbidden")
    err(api.post(f"/pickups/{s1}/scans", D2, json={"code": "QR-PKG-90001"}), 404, "not_found")
    # Real QR: the Stage 4 carton QR image decodes to the code the server accepts.
    decoded = decode_png(api.get("/packages/PKG-90001/qr.png", M).content)
    assert decoded == ["QR-PKG-90001"]
    assert scan(api, D1, s1, decoded[0]) == "accepted"
    assert [scan(api, D1, s1, c) for c in ("pkg-90001", "QR-XYZ-1", "BAT-90", "QR-PKG-90005")] == \
        ["duplicate_scan", "unknown_code", "batch_code", "wrong_shipment"]
    for c in ("QR-PKG-90002", "QR-PKG-90003"):
        assert scan(api, D1, s1, c) == "accepted"
    # Browser refresh = a new GET: the session is still there.
    v = api.get(f"/pickups/{s1}", D1).json()
    assert (v["scannedCount"], v["remainingCount"], v["rejectedCount"]) == (3, 1, 4)
    assert fresh_db.get("packages", "PKG-90001")["custodianType"] == "facility", "scanning never moves custody"
    # Incomplete pickup is blocked; a discrepancy releases nothing.
    err(api.post(f"/pickups/{s1}/confirm", D1, json={"clientRequestId": "c0"}), 409, "pickup_incomplete")
    d = api.post(f"/pickups/{s1}/discrepancies", D1, json={"kind": "damaged", "packageIds": ["PKG-90004"],
                                                            "note": "Box corner crushed, contents look fine.",
                                                            "clientRequestId": "d1"})
    assert d.status_code == 201
    assert any(a["id"] == d.json()["alertId"] for a in api.get("/alerts", W).json())
    assert fresh_db.get("reservations", "RSV-90")["status"] == "active"
    assert scan(api, D1, s1, "QR-PKG-90004") == "accepted"
    ok = api.post(f"/pickups/{s1}/confirm", D1, json={"clientRequestId": "c1"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["shipment"]["status"] == "in_transit" and body["journey"]["status"] == "ready"
    assert body["transferredUnits"] == 400 and body["realtimeSnapshot"] == "written"
    jid = body["journey"]["id"]
    for pid in ("PKG-90001", "PKG-90002", "PKG-90003", "PKG-90004"):
        p = fresh_db.get("packages", pid)
        assert (p["custodianType"], p["custodianId"], p["state"], p["ownerOrgId"]) == ("driver", "DRV-91", "in_transit",
                                                                                        "ORG-W01")
    for pid in ("PKG-90005", "PKG-90006"):  # the second truck's cartons did not move
        p = fresh_db.get("packages", pid)
        assert (p["custodianType"], p["custodianId"], p["state"]) == ("facility", "FAC-W01", "reserved")
    assert fresh_db.get("shipments", s2)["status"] == "assigned"
    # Realtime Database snapshot for Stage 6 (written after the Firestore commit).
    from firebase_admin import db as rtdb

    from app.firebase import admin_app
    live = rtdb.reference(f"/journeys/{jid}/live", app=admin_app()).get()
    assert live["status"] == "ready" and live["simulated"] is True and live["progressPct"] == 0
    # Cross-role views.
    j = api.get(f"/journeys/{jid}", DIST).json()
    assert j["journey"]["status"] == "ready" and "Stage 6" in j["note"]
    err(api.get(f"/journeys/{jid}", D2), 404, "not_found")
    incoming = {x["shipment"]["id"]: x for x in api.get("/shipments?scope=incoming", DIST).json()}
    assert incoming[s1]["shipment"]["status"] == "in_transit" and incoming[s1]["journey"]["id"] == jid
    assert api.get("/shipments?scope=ownProducts", M).json()  # manufacturer sees shipments of its products
    work = api.get("/drivers/me/work", D1).json()
    assert work["active"]["shipment"]["status"] == "in_transit" and work["active"]["journey"]["status"] == "ready"
    inv = [l for l in api.get("/inventory", W).json() if l["batch"]["id"] == "BAT-90"]
    assert inv[0]["cartons"] == 2 and inv[0]["reservedUnits"] == 200
    assert any(e["entityId"] == s1 and e["action"].startswith("Confirmed pickup") for e in api.get("/audit", REG).json())
    from seed import loader
    from seed.validate import validate

    report = validate(loader.read_all())
    assert [e for e in report["errors"] if not e.startswith("counter ")] == []


def test_parallel_pickup_confirmations_move_custody_exactly_once(api: Api, fresh_db):
    s1, _ = prepare(api, fresh_db)
    for n in range(1, 5):
        assert scan(api, D1, s1, f"QR-PKG-9000{n}") == "accepted"
    tok = api.token(D1)
    results = []

    def go(i):
        with httpx.Client(timeout=120) as c:
            r = c.post(f"{api.base}/pickups/{s1}/confirm", headers=bearer(tok),
                       json={"clientRequestId": f"par-{i % 4}"})  # some identical, some different request IDs
            results.append((r.status_code, r.json().get("code"), r.json().get("journey", {}).get("id")))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    ok = [r for r in results if r[0] == 200]
    print("\nPARALLEL CONFIRM RESULTS:", sorted(results, key=str))
    assert ok and {r[0] for r in results} <= {200, 409}, results
    assert {r[1] for r in results if r[0] == 409} <= {"already_picked_up"}
    assert len({r[2] for r in ok}) == 1, "every success reports the same single journey"
    all_docs = fresh_db.all()
    assert len([j for j in all_docs["journeys"] if j["shipmentId"] == s1]) == 1
    assert len([e for e in all_docs["audit_logs"] if e["entityId"] == s1 and e["action"].startswith("Confirmed")]) == 1
    notes = Counter(n["recipientUid"] for n in all_docs["notifications"] if s1 in n["message"]
                    and ("collected" in n["message"] or "on the way" in n["message"] or "confirmed" in n["message"]))
    assert notes and max(notes.values()) == 1, notes
    for n in range(1, 5):
        p = fresh_db.get("packages", f"PKG-9000{n}")
        assert (p["custodianType"], p["state"]) == ("driver", "in_transit")
    assert fresh_db.get("packages", "PKG-90005")["custodianType"] == "facility"
