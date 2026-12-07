"""Stage 6 – live simulation over real HTTP + Firestore / RTDB / Auth emulators.

The engine runs with a FAKE monotonic clock: each test advances time and calls
``engine.tick(t)`` explicitly, so nothing depends on real-time waits.
"""

from __future__ import annotations

import threading

import httpx
import pytest

from app.clock import DEMO_NOW, FixedClock
from app.sim.engine import SimulationEngine
from tests.conftest import Api, LiveServer, _free_port
from tests.scenarios import fifo_scenario
from tests.test_api import bearer, err

pytestmark = pytest.mark.emulator

D1, D2 = "driver91@demo.example", "driver92@demo.example"
W, M, DIST, PHARM, REG = ("warehouse@demo.example", "manufacturer@demo.example", "distributor@demo.example",
                          "pharmacy@demo.example", "regulator@demo.example")


class FakeTime:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def sim(fresh_db):
    """A dedicated app + engine (fake clock) on top of a fresh test database."""
    ft = FakeTime()
    engine = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft, controller_timeout_s=1e9)
    from app.main import create_app

    server = LiveServer(create_app(FixedClock(DEMO_NOW), simulation=engine), _free_port()).start()
    api = Api(server.base)
    yield api, engine, ft, fresh_db
    server.stop()
    engine.release_lease()


def ready_journeys(api: Api, fresh_db, caps=(4,), count=4) -> list[str]:
    """Picked-up journeys (Stage 5 flow over HTTP), one per truck in ``caps``."""
    fresh_db.add(fifo_scenario(count=count, capacities=caps))
    out = []
    for i in range(len(caps)):
        who = f"driver{91 + i}@demo.example"
        sid = api.post("/transport-requests/TRQ-90/accept", who, json={"clientRequestId": f"a{i}"}).json()["shipmentId"]
        for line in api.get(f"/pickups/{sid}", who).json()["manifest"]:
            api.post(f"/pickups/{sid}/scans", who, json={"code": line["package"]["qrId"]})
        res = api.post(f"/pickups/{sid}/confirm", who, json={"clientRequestId": f"c{i}"})
        assert res.status_code == 200, res.text
        out.append(res.json()["journey"]["id"])
    return out


def cmd(api, who, jid, command, value=None, crid=None):
    return api.post(f"/simulation/journeys/{jid}/commands", who,
                    json={"command": command, "value": value, "clientRequestId": crid or f"{command}-{value}-{who}"})


def run(engine, ft, seconds, step=1.0):
    n = int(seconds / step)
    for _ in range(n):
        ft.t += step
        engine.tick(ft.t)


def live(api, who, jid):
    r = api.get(f"/simulation/journeys/{jid}/live", who)
    assert r.status_code == 200, r.text
    return r.json()


def test_controls_movement_authorisation_and_idempotency(sim):
    api, engine, ft, db = sim
    (jid,) = ready_journeys(api, db, caps=(4, 2), count=6)[:1]
    d = api.get(f"/simulation/journeys/{jid}", D1).json()
    assert d["canControl"] and d["route"]["nodes"][0] == "F-W01" and d["route"]["nodes"][-1] == "F-D01"
    assert d["live"]["status"] == "ready" and d["live"]["progressPct"] == 0
    assert any(e["kind"] == "route_assigned" for e in d["events"])
    assert api.get(f"/simulation/journeys/{jid}", D1).json()["route"] == d["route"], "same route after refresh"
    for who in (DIST, W, M, REG):
        assert api.get(f"/simulation/journeys/{jid}", who).json()["canControl"] is False
        err(cmd(api, who, jid, "play"), 403, "forbidden")
    err(cmd(api, D2, jid, "play"), 404, "not_found")  # another driver cannot even see this truck
    err(api.get(f"/simulation/journeys/{jid}", PHARM), 404, "not_found")
    err(cmd(api, D1, jid, "resume"), 409, "invalid_transition")
    r = cmd(api, D1, jid, "play", crid="p1")
    assert r.status_code == 200 and r.json()["live"]["status"] == "moving"
    assert cmd(api, D1, jid, "play", crid="p1").json()["replayed"] is True, "same request ID → stored answer"
    err(cmd(api, D1, jid, "pause", crid="p1"), 409, "idempotency_conflict")
    # continuous movement without further presses
    positions = []
    for _ in range(5):
        run(engine, ft, 2)
        positions.append(live(api, D1, jid)["distanceKm"])
    assert all(b > a for a, b in zip(positions, positions[1:]))
    seq_before = live(api, D1, jid)["sequence"]
    # pause stops movement, resume continues from the SAME place
    cmd(api, D1, jid, "pause")
    paused = live(api, D1, jid)
    run(engine, ft, 10)
    again = live(api, D1, jid)
    assert again["distanceKm"] == paused["distanceKm"] and again["speedKph"] == 0 and again["trackingActive"]
    assert again["sequence"] > seq_before
    cmd(api, D1, jid, "resume")
    run(engine, ft, 3)
    assert live(api, D1, jid)["distanceKm"] > paused["distanceKm"]
    # speed limits and time multiplier (vehicle speed unchanged)
    err(cmd(api, D1, jid, "set_speed", 90), 409, "speed_out_of_range")
    assert cmd(api, D1, jid, "set_speed", 60).json()["live"]["speedKph"] == 60
    a = live(api, D1, jid)["distanceKm"]
    run(engine, ft, 10)
    one_x = live(api, D1, jid)["distanceKm"] - a
    cmd(api, D1, jid, "set_time_multiplier", 5)
    b = live(api, D1, jid)["distanceKm"]
    run(engine, ft, 10)
    five_x = live(api, D1, jid)["distanceKm"] - b
    lv = live(api, D1, jid)
    assert lv["speedKph"] == 60 and lv["clockMultiplier"] == 5
    assert abs(five_x / one_x - 5) < 0.2, (one_x, five_x)
    err(cmd(api, D1, jid, "set_time_multiplier", 7), 400, "validation_failed")
    # the Realtime Database projection carries the same, increasing sequence
    from firebase_admin import db as rtdb

    from app.firebase import admin_app
    snap = rtdb.reference(f"/journeys/{jid}/live", app=admin_app()).get()
    assert snap["sequence"] == live(api, D1, jid)["sequence"]


def test_deviation_alert_recovery_and_arrival_boundary(sim):
    api, engine, ft, db = sim
    (jid,) = ready_journeys(api, db)
    d = api.get(f"/simulation/journeys/{jid}", D1).json()
    sid = d["journey"]["shipmentId"]
    assert d["live"]["junctionOptions"] == {"left": "J-C1", "right": "J-A1", "straight": "J-B2"}
    cmd(api, D1, jid, "play")
    r = cmd(api, D1, jid, "turn_left")
    assert r.status_code == 200 and r.json()["live"]["pendingTurn"]["to"] == "J-C1"
    cmd(api, D1, jid, "set_time_multiplier", 20)
    run(engine, ft, 15)
    lv = live(api, D1, jid)
    assert lv["offRoute"] is True
    frozen = lv["progressPct"]
    run(engine, ft, 3)
    assert live(api, D1, jid)["progressPct"] == frozen if live(api, D1, jid)["offRoute"] else True
    alerts = [a for a in api.get("/alerts", REG).json() if a["category"] == "route_deviation" and a["entityId"] == jid]
    assert len(alerts) == 1 and "rule-based" in alerts[0]["title"]
    assert any(a["entityId"] == jid for a in api.get("/alerts", DIST).json() if a["category"] == "route_deviation")
    run(engine, ft, 200)  # drive on: back on the planned route, then to the destination
    lv = live(api, D1, jid)
    assert lv["status"] == "arrived" and lv["progressPct"] == 100 and lv["speedKph"] == 0
    alerts = [a for a in api.get("/alerts", REG).json() if a["category"] == "route_deviation" and a["entityId"] == jid]
    assert len(alerts) == 1, "one alert per deviation episode, not per tick"
    assert alerts[0]["conditionEndedAt"] and alerts[0]["status"] == "open", "recovery recorded, review not dismissed"
    # Stage 7 boundary: nothing is received at arrival
    s = db.get("shipments", sid)
    assert s["status"] == "awaiting_receipt"
    for pid in s["packageIds"]:
        p = db.get("packages", pid)
        assert (p["custodianType"], p["custodianId"], p["state"], p["ownerOrgId"]) == ("driver", "DRV-91",
                                                                                        "in_transit", "ORG-W01")
    assert db.get("allocations", s["allocationId"])["status"] == "active"
    assert db.get("trucks", "TRK-91")["activeShipmentId"] == sid
    assert not [l for l in api.get("/inventory", DIST).json() if l["batch"]["id"] == "BAT-90"]
    err(cmd(api, D1, jid, "resume", crid="late"), 409, "journey_arrived")
    run(engine, ft, 20)
    events = [e for e in db.all()["journey_events"] if e["journeyId"] == jid]
    assert len([e for e in events if e["kind"] == "arrived"]) == 1
    assert {e["kind"] for e in events} >= {"route_assigned", "command_play", "deviation_started",
                                           "deviation_ended", "arrived"}
    audits = [a for a in db.all()["audit_logs"] if a["entityId"] == jid and a["action"].startswith("Truck arrived")]
    assert len(audits) == 1


def test_concurrent_commands_and_independent_trucks(sim):
    api, engine, ft, db = sim
    j1, j2 = ready_journeys(api, db, caps=(4, 2), count=6)
    cmd(api, D1, j1, "play")
    cmd(api, D2, j2, "play")
    tok = api.token(D1)
    results = []

    def tab(i):  # several browser tabs of the same driver, conflicting commands
        with httpx.Client(timeout=60) as c:
            for k in range(3):
                command = ("pause", "resume", "speed_up", "slow_down")[(i + k) % 4]
                r = c.post(f"{api.base}/simulation/journeys/{j1}/commands", headers=bearer(tok),
                           json={"command": command, "clientRequestId": f"tab{i}-{k}"})
                results.append(r.status_code)

    def ticker():
        for _ in range(20):
            ft.t += 0.5
            engine.tick(ft.t)

    threads = [threading.Thread(target=tab, args=(i,)) for i in range(4)] + [threading.Thread(target=ticker)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(results) <= {200, 409}, results  # valid or a clear "invalid transition" – never a crash
    seqs = []
    for _ in range(3):
        seqs.append(live(api, D1, j1)["sequence"])
        run(engine, ft, 1)
    assert seqs == sorted(seqs)
    # independent trucks: pausing one does not pause the other
    st = live(api, D1, j1)["status"]
    if st != "paused":
        cmd(api, D1, j1, "pause", crid="final-pause")
    d2 = live(api, D2, j2)["distanceKm"]
    d1 = live(api, D1, j1)["distanceKm"]
    run(engine, ft, 5)
    assert live(api, D1, j1)["distanceKm"] == d1 and live(api, D2, j2)["distanceKm"] > d2
    # only one engine owner: a second engine cannot take the lease while the first holds it
    other = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft)
    assert other.acquire_lease() is False
    before = live(api, D2, j2)["distanceKm"]
    other.entries = {}
    other.tick(ft.t + 100)
    assert live(api, D2, j2)["distanceKm"] == before, "a non-owner engine moves nothing"


def test_restart_recovery_and_snapshot_repair(sim):
    api, engine, ft, db = sim
    (jid,) = ready_journeys(api, db)
    cmd(api, D1, jid, "play")
    run(engine, ft, 6)
    last = live(api, D1, jid)
    assert last["status"] == "moving"
    # backend restart: the old engine stops (lease released), a new one takes over
    engine.release_lease()
    fresh = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft, controller_timeout_s=1e9)
    assert fresh.recover() == 1
    e = fresh.entries[jid]
    assert e.state["status"] == "paused", "recovered conservatively in pause"
    assert abs(e.state["distanceKm"] - last["distanceKm"]) < 1e-6, "no jump through downtime"
    assert e.state["sequence"] > last["sequence"], "no sequence rollback"
    ft.t += 3600
    fresh.tick(ft.t)
    assert abs(fresh.entries[jid].state["distanceKm"] - last["distanceKm"]) < 1e-6
    assert any(x["kind"] == "recovered_after_restart" for x in db.all()["journey_events"] if x["journeyId"] == jid)
    # missing / older live snapshot repair never replaces a newer one
    from firebase_admin import db as rtdb

    from app.firebase import admin_app
    from app.stage5_api import sync_journey_snapshot
    ref = rtdb.reference(f"/journeys/{jid}/live", app=admin_app())
    newest = ref.get()["sequence"]
    stale_doc = {**db.get("journeys", jid), "sequence": 1}
    sync_journey_snapshot(stale_doc)
    assert ref.get()["sequence"] == newest, "stale repair ignored"
    ref.delete()
    sync_journey_snapshot(db.get("journeys", jid))
    assert ref.get() is not None, "missing snapshot repaired from Firestore"
    # controller timeout: a moving truck pauses when the driver's screen is gone
    fresh.controller_timeout_s = 30
    fresh.command(fresh_actor(db), jid, "resume", None, "after-restart")
    ft.t += 31
    fresh.tick(ft.t)
    assert fresh.entries[jid].state["status"] == "paused"
    fresh.release_lease()


def fresh_actor(db):
    from app.auth import actor_from_profile

    return actor_from_profile(db.get("users", "USR-DRV91"))


def test_virtual_sensors_scenarios_and_alerts(sim):
    api, engine, ft, db = sim
    (jid,) = ready_journeys(api, db)
    api.get(f"/simulation/journeys/{jid}", D1)  # loads the journey and its virtual truck sensor
    dev = f"DEV-{jid}"
    for _ in range(4):
        run(engine, ft, 5)
    sens = {s["deviceId"]: s for s in api.get("/simulation/sensors?history=true", D1).json()}
    truck = sens[dev]
    assert truck["simulated"] and truck["health"] == "normal" and truck["limits"]["maxTempC"] == 25.0  # PRD-01 → SP-AMB
    assert 15 <= truck["temperatureC"] <= 25 and len(truck["history"]) >= 3
    temps = [h["temperatureC"] for h in truck["history"]]
    assert max(abs(a - b) for a, b in zip(temps, temps[1:])) < 1.0, "gradual, not random jumps"
    assert "DEV-W01-COLD" not in sens, "driver does not see warehouse sensors"
    # the journey screen offers the synthetic test panel to the same people the sensor API allows
    detail_dev = {who: api.get(f"/simulation/journeys/{jid}", who).json()["devices"][0] for who in (D1, DIST, REG)}
    assert detail_dev[D1]["canSetScenario"] is True and detail_dev[REG]["canSetScenario"] is True
    assert detail_dev[DIST]["canSetScenario"] is False
    wsens = {s["deviceId"]: s for s in api.get("/simulation/sensors", W).json()}
    assert wsens["DEV-W01-COLD"]["limits"]["maxTempC"] == 8.0, "product-specific limits (cold room)"
    err(api.post(f"/simulation/sensors/{dev}/scenario", DIST,
                 json={"scenario": "temperature_excursion", "clientRequestId": "x"}), 403, "forbidden")
    ok = api.post(f"/simulation/sensors/{dev}/scenario", D1,
                  json={"scenario": "temperature_excursion", "clientRequestId": "s1"})
    assert ok.status_code == 200 and "Synthetic" in ok.json()["note"]
    for _ in range(12):
        run(engine, ft, 5)
    storage = [a for a in api.get("/alerts", REG).json() if a["entityId"] == dev and a["category"] == "storage"]
    assert len(storage) == 1 and "Temperature excursion" in storage[0]["title"]
    assert any(a["entityId"] == dev for a in api.get("/alerts", DIST).json()), "stakeholders see it"
    api.post(f"/simulation/sensors/{dev}/scenario", REG, json={"scenario": "normal", "clientRequestId": "s2"})
    for _ in range(15):
        run(engine, ft, 5)
    storage = [a for a in api.get("/alerts", REG).json() if a["entityId"] == dev and a["category"] == "storage"]
    assert len(storage) == 1 and storage[0]["conditionEndedAt"], "recovery recorded, no duplicate"
    # humidity on the warehouse cold room (warehouse may steer its own device)
    api.post("/simulation/sensors/DEV-W01-COLD/scenario", W, json={"scenario": "humidity_excursion",
                                                                   "clientRequestId": "h1"})
    for _ in range(8):
        run(engine, ft, 5)
    assert any(a["entityId"] == "DEV-W01-COLD" and "Humidity" in a["title"] for a in api.get("/alerts", W).json())
    # disconnect → stale → device alert
    api.post(f"/simulation/sensors/{dev}/scenario", D1, json={"scenario": "disconnect", "clientRequestId": "s3"})
    for _ in range(8):
        run(engine, ft, 5)
    assert any(a["entityId"] == dev and a["category"] == "device" for a in api.get("/alerts", REG).json())
    assert api.get("/simulation/sensors", D1).json()[0]["health"] == "stale"
    # bounded history
    api.post(f"/simulation/sensors/{dev}/scenario", D1, json={"scenario": "normal", "clientRequestId": "s4"})
    for _ in range(130):
        run(engine, ft, 5)
    truck = {s["deviceId"]: s for s in api.get("/simulation/sensors?history=true", D1).json()}[dev]
    assert len(truck["history"]) == 120


def test_firebase_stays_closed_to_browsers(sim):
    import os

    api, engine, ft, db = sim
    host = os.environ["FIREBASE_DATABASE_EMULATOR_HOST"]
    r = httpx.get(f"http://{host}/journeys.json", params={"ns": "demo-pharmasentinel-ai-default-rtdb"})
    assert r.status_code in (401, 403)
    r = httpx.get(f"http://{host}/telemetry.json", params={"ns": "demo-pharmasentinel-ai-default-rtdb"})
    assert r.status_code in (401, 403)


def test_legacy_seed_journeys_are_not_reinterpreted(sim):
    api, engine, ft, db = sim
    d = api.get("/simulation/journeys/JRN-01", "driver@demo.example").json()
    assert d["legacy"] is True and d["live"] is None and d["canControl"] is False
    assert "snapshot" in d["note"]
    err(api.get("/simulation/journeys/JRN-01/live", "driver@demo.example"), 409, "not_simulated")
    err(cmd(api, "driver@demo.example", "JRN-01", "play"), 404, "not_found")
    run(engine, ft, 30)
    assert db.get("journeys", "JRN-01")["progressPct"] == 42.0, "static snapshot untouched"
