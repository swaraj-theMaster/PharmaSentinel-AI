"""Stage 6 pure rules: road network, movement, commands, progress, sensors (no emulator)."""

from __future__ import annotations

import math

import pytest

from app.sim import motion as Mo
from app.sim import network as N
from app.sim import sensors as Se


def start(src="FAC-W01", dst="FAC-D01"):
    r = Mo.plan_route(src, dst)
    return r, Mo.initial_state(r)


def test_network_is_connected_and_deterministic():
    net = N.network()
    assert net["version"] == "fictional-net-v1"
    junctions = [n for n, v in net["nodes"].items() if v["kind"] == "junction"]
    for a in junctions:
        assert N.shortest_path(a, "F-D01"), a
    assert N.public_network() == N.public_network()
    multi = [n for n in junctions if len(N.neighbours(n)) >= 3]
    assert len(multi) >= 10, "real junctions with alternate branches"
    assert Mo.plan_route("FAC-W01", "FAC-D01") == Mo.plan_route("FAC-W01", "FAC-D01")
    assert Mo.plan_route("FAC-D01", "FAC-P01")["nodes"][-1] == "F-P01", "reusable for Stage 7 legs"


def test_state_transitions_and_validation():
    r, s = start()
    for bad in ("pause", "resume"):
        with pytest.raises(Mo.CommandError) as e:
            Mo.apply_command(s, r, bad)
        assert e.value.code == "invalid_transition"
    Mo.apply_command(s, r, "play")
    assert s["status"] == "moving" and s["speedKph"] == 40
    with pytest.raises(Mo.CommandError):
        Mo.apply_command(s, r, "play")
    Mo.apply_command(s, r, "pause")
    assert (s["status"], s["speedKph"], s["trackingActive"]) == ("paused", 0, True)
    pos = (s["x"], s["y"], s["distanceKm"])
    Mo.advance(s, r, 600)
    assert (s["x"], s["y"], s["distanceKm"]) == pos, "pause stops movement"
    Mo.apply_command(s, r, "resume")
    assert s["speedKph"] == 40


def test_speed_limits_and_multiplier_independence():
    r, s = start()
    Mo.apply_command(s, r, "play")
    for _ in range(4):
        Mo.apply_command(s, r, "speed_up")
    assert s["speedKph"] == 80
    with pytest.raises(Mo.CommandError) as e:
        Mo.apply_command(s, r, "speed_up")
    assert e.value.code == "speed_out_of_range"
    with pytest.raises(Mo.CommandError):
        Mo.apply_command(s, r, "set_speed", 5)
    Mo.apply_command(s, r, "set_speed", 40)
    Mo.apply_command(s, r, "set_time_multiplier", 5)
    assert s["speedKph"] == 40, "time multiplier never changes the vehicle speed"
    with pytest.raises(Mo.CommandError):
        Mo.apply_command(s, r, "set_time_multiplier", 3)


def test_continuous_movement_without_teleport_and_progress():
    r, s = start()
    Mo.apply_command(s, r, "play")
    prev = (s["x"], s["y"], s["progressPct"])
    for _ in range(60):
        Mo.advance(s, r, 10)  # 10 simulated seconds at 40 km/h = 0.111 km
        step = math.dist(prev[:2], (s["x"], s["y"]))
        assert step <= 40 / 3600 * 10 + 1e-4, "no teleportation (positions are stored to 5 decimals)"
        assert s["progressPct"] >= prev[2]
        assert 0 <= s["progressPct"] < 100
        prev = (s["x"], s["y"], s["progressPct"])
    assert s["routeIndex"] > 0


def test_turns_follow_the_road_graph():
    r, s = start()
    assert Mo.junction_options(s, r) == {"left": "J-C1", "right": "J-A1", "straight": "J-B2"}
    Mo.apply_command(s, r, "play")
    Mo.apply_command(s, r, "turn_right")
    ev = Mo.advance(s, r, 200)
    assert s["segmentFrom"] == "J-B1" and s["segmentTo"] == "J-A1" and s["offRoute"]
    assert [e["type"] for e in ev] == ["deviation_started"]
    # J-B2 coming from J-B1 has no left road? (J-B2 → J-C2 exists: left). J-B3 from J-B2 has no left.
    r2, s2 = start()
    Mo.apply_command(s2, r2, "play")
    Mo.advance(s2, r2, 2.0 * 3600 / 40)  # well past J-B2
    while s2["segmentTo"] != "J-B3":
        Mo.advance(s2, r2, 5)
    with pytest.raises(Mo.CommandError) as e:
        Mo.apply_command(s2, r2, "turn_left")
    assert e.value.code == "turn_unavailable" and "possible" in e.value.message


def test_alternate_branch_never_fakes_progress_and_arrival_is_exactly_once():
    r, s = start()
    Mo.apply_command(s, r, "play")
    Mo.apply_command(s, r, "turn_left")
    Mo.advance(s, r, 120)
    frozen = s["progressPct"]
    events = []
    for _ in range(400):
        before_off = s["offRoute"]
        events += Mo.advance(s, r, 20)
        if before_off and s["offRoute"]:
            assert s["progressPct"] == frozen
        if s["status"] == "arrived":
            break
    assert s["status"] == "arrived" and s["progressPct"] == 100 and s["speedKph"] == 0
    assert [e["type"] for e in events].count("arrived") == 1
    assert Mo.advance(s, r, 100) == [], "no movement after arrival"
    with pytest.raises(Mo.CommandError) as e:
        Mo.apply_command(s, r, "resume")
    assert e.value.code == "journey_arrived"
    assert s["distanceKm"] > r["totalKm"], "the detour was longer than the plan"


def test_negative_time_is_refused():
    r, s = start()
    with pytest.raises(ValueError):
        Mo.advance(s, r, -1)


def test_sensor_limits_gradual_readings_and_episodes():
    amb = {"minTempC": 15.0, "maxTempC": 25.0, "minHumidityPct": 30.0, "maxHumidityPct": 60.0}
    cold = {"minTempC": 2.0, "maxTempC": 8.0, "minHumidityPct": 30.0, "maxHumidityPct": 65.0}
    assert Se.limits_for([amb, cold]) == {"minTempC": 15.0, "maxTempC": 8.0, "minHumidityPct": 30.0,
                                          "maxHumidityPct": 60.0}, "strictest bound of each measure"
    dev = Se.new_device("DEV-X", "x", cold)
    vals = []
    for _ in range(20):
        Se.next_sample(dev)
        assert not Se.evaluate(dev)
        vals.append(dev["temperatureC"])
    assert all(2 <= v <= 8 for v in vals)
    dev2 = Se.new_device("DEV-X", "x", cold)
    assert [Se.next_sample(dev2)["temperatureC"] for _ in range(20)] == vals, "deterministic"
    dev["scenario"] = "temperature_excursion"
    events = []
    for _ in range(15):
        Se.next_sample(dev)
        events += Se.evaluate(dev)
    assert [e["type"] for e in events] == ["excursion_started"], "one event per episode"
    dev["scenario"] = "normal"
    for _ in range(15):
        Se.next_sample(dev)
        events += Se.evaluate(dev)
    assert [e["type"] for e in events] == ["excursion_started", "excursion_ended"]
    dev["scenario"] = "disconnect"
    assert Se.next_sample(dev) is None
