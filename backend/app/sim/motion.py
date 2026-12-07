"""Stage 6 – deterministic truck movement on the fictional road network.

Pure functions on plain dicts (no I/O, no clock): the engine calls them, the
tests call them directly. All distances are km, speeds km/h, times seconds.

Two kinds of speed are kept apart on purpose:
* ``speedKph`` / ``targetSpeedKph`` – the simulated vehicle speed (10–80 km/h);
* ``clockMultiplier`` – how fast SIMULATION time runs (1×, 2×, 5×, 10×, 20×).
A truck at 40 km/h with 5× simulation time still shows 40 km/h; it just covers
the distance of 5 simulated seconds per real second. Rules about the vehicle
(e.g. delay) use simulated time, never the multiplier.
"""

from __future__ import annotations

from . import network as N

SIMULATOR_VERSION = "sim-v1"
SPEED_MIN, SPEED_MAX, SPEED_STEP, DEFAULT_SPEED = 10, 80, 10, 40
MULTIPLIERS = (1, 2, 5, 10, 20)
ARRIVED_STATES = ("arrived", "completed")


class CommandError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ===================================================================== route


def plan_route(source_facility: str, destination_facility: str) -> dict:
    start, dest = N.facility_node(source_facility), N.facility_node(destination_facility)
    nodes = N.shortest_path(start, dest)
    if not nodes or len(nodes) < 2:
        raise CommandError("no_route", "No road connects the source and the destination in the demo network.")
    cum = [0.0]
    for a, b in zip(nodes, nodes[1:]):
        cum.append(round(cum[-1] + N.length(a, b), 6))
    return {"version": N.NETWORK_VERSION, "nodes": nodes, "cumulativeKm": cum, "totalKm": round(cum[-1], 3),
            "startNode": start, "destinationNode": dest}


def initial_state(route: dict) -> dict:
    a, b = route["nodes"][0], route["nodes"][1]
    na = N.node(a)
    return {"status": "ready", "segmentFrom": a, "segmentTo": b, "segmentPosKm": 0.0, "x": na["x"], "y": na["y"],
            "headingDeg": round(N.heading(a, b), 2), "distanceKm": 0.0, "plannedDistanceKm": route["totalKm"],
            "progressPct": 0.0, "speedKph": 0.0, "targetSpeedKph": DEFAULT_SPEED, "clockMultiplier": 1,
            "simElapsedSec": 0.0, "offRoute": False, "routeIndex": 0, "pendingTurn": None,
            "travelledNodes": [a], "deviationEpisode": 0, "trackingActive": True}


def _planned_index(route: dict, a: str, b: str) -> int | None:
    nodes = route["nodes"]
    for i in range(len(nodes) - 1):
        if nodes[i] == a and nodes[i + 1] == b:
            return i
    return None


def _place(s: dict) -> None:
    a, b = N.node(s["segmentFrom"]), N.node(s["segmentTo"])
    seg = N.length(s["segmentFrom"], s["segmentTo"])
    f = 0.0 if seg == 0 else min(1.0, max(0.0, s["segmentPosKm"] / seg))
    s["x"] = round(a["x"] + (b["x"] - a["x"]) * f, 5)
    s["y"] = round(a["y"] + (b["y"] - a["y"]) * f, 5)
    s["headingDeg"] = round(N.heading(s["segmentFrom"], s["segmentTo"]), 2)


def _progress(s: dict, route: dict) -> None:
    if s["status"] in ARRIVED_STATES:
        s["progressPct"] = 100.0
        return
    if not s["offRoute"]:
        k = s["routeIndex"]
        done = route["cumulativeKm"][k] + s["segmentPosKm"]
        # 100 % only on confirmed arrival.
        s["progressPct"] = round(min(99.9, 100.0 * done / route["totalKm"]), 2)
    # Off the planned route: progress is frozen at its last on-route value.


def junction_options(s: dict, route: dict) -> dict:
    """What the driver can choose at the NEXT junction (the end of the current road)."""
    at = s["segmentTo"]
    if at == route["destinationNode"] or s["status"] in ARRIVED_STATES:
        return {}
    return N.turn_options(s["segmentFrom"], at)


def _next_node(s: dict, route: dict, at: str) -> str:
    if s.get("pendingTurn") and s["pendingTurn"]["at"] == at:
        nxt = s["pendingTurn"]["to"]
        s["pendingTurn"] = None
        return nxt
    s["pendingTurn"] = None
    if not s["offRoute"]:
        k = s["routeIndex"] + 1
        if k + 1 < len(route["nodes"]):
            return route["nodes"][k + 1]
    path = N.shortest_path(at, route["destinationNode"], avoid_first=s["segmentFrom"]) or \
        N.shortest_path(at, route["destinationNode"])
    return path[1]


def advance(s: dict, route: dict, sim_seconds: float) -> list[dict]:
    """Moves a MOVING truck for ``sim_seconds`` of simulation time. Returns events:
    ``deviation_started`` / ``deviation_ended`` / ``arrived`` (with node ids)."""
    events: list[dict] = []
    if sim_seconds < 0:
        raise ValueError("negative time")
    if s["status"] in ("moving", "paused"):
        s["simElapsedSec"] = round(s["simElapsedSec"] + sim_seconds, 3)
    if s["status"] != "moving" or sim_seconds == 0:
        return events
    remaining = s["speedKph"] / 3600.0 * sim_seconds
    while remaining > 1e-12:
        seg = N.length(s["segmentFrom"], s["segmentTo"])
        left = seg - s["segmentPosKm"]
        if remaining < left:
            s["segmentPosKm"] += remaining
            s["distanceKm"] += remaining
            remaining = 0.0
            break
        s["distanceKm"] += left
        remaining -= left
        at = s["segmentTo"]
        if s["travelledNodes"][-1] != at:
            s["travelledNodes"].append(at)
        if at == route["destinationNode"]:
            s.update({"segmentPosKm": seg, "status": "arrived", "speedKph": 0.0, "pendingTurn": None})
            _place(s)
            n = N.node(at)
            s["x"], s["y"] = n["x"], n["y"]
            events.append({"type": "arrived", "at": at})
            break
        nxt = _next_node(s, route, at)
        was_off = s["offRoute"]
        s["segmentFrom"], s["segmentTo"], s["segmentPosKm"] = at, nxt, 0.0
        k = _planned_index(route, at, nxt)
        if k is None:
            s["offRoute"] = True
            if not was_off:
                s["deviationEpisode"] += 1
                events.append({"type": "deviation_started", "at": at, "to": nxt, "episode": s["deviationEpisode"]})
        else:
            s["routeIndex"] = k
            s["offRoute"] = False
            if was_off:
                events.append({"type": "deviation_ended", "at": at, "episode": s["deviationEpisode"]})
    s["distanceKm"] = round(s["distanceKm"], 6)
    s["segmentPosKm"] = round(s["segmentPosKm"], 6)
    _place(s)
    _progress(s, route)
    return events


def apply_command(s: dict, route: dict, command: str, value=None) -> str:
    """Validates and applies one driver command. Returns a short description."""
    st = s["status"]
    if st in ARRIVED_STATES:
        raise CommandError("journey_arrived", "The truck has arrived. It cannot be driven any more.")
    if command == "play":
        if st != "ready":
            raise CommandError("invalid_transition", 'Play starts a journey that is "ready". Use Resume after a pause.')
        s["status"], s["speedKph"] = "moving", float(s["targetSpeedKph"] or DEFAULT_SPEED)
        return f"Started at {s['speedKph']:.0f} km/h"
    if command == "pause":
        if st != "moving":
            raise CommandError("invalid_transition", "Only a moving truck can be paused.")
        s["status"], s["speedKph"] = "paused", 0.0
        return "Paused (tracking stays on)"
    if command == "resume":
        if st != "paused":
            raise CommandError("invalid_transition", "Only a paused truck can be resumed.")
        s["status"], s["speedKph"] = "moving", float(s["targetSpeedKph"])
        return f"Resumed at {s['speedKph']:.0f} km/h"
    if command in ("speed_up", "slow_down", "set_speed"):
        if command == "set_speed":
            try:
                target = int(value)
            except (TypeError, ValueError):
                raise CommandError("validation_failed", "Choose a speed.")
        else:
            target = int(s["targetSpeedKph"]) + (SPEED_STEP if command == "speed_up" else -SPEED_STEP)
        if not SPEED_MIN <= target <= SPEED_MAX:
            raise CommandError("speed_out_of_range", f"Speed must stay between {SPEED_MIN} and {SPEED_MAX} km/h.")
        s["targetSpeedKph"] = target
        if st == "moving":
            s["speedKph"] = float(target)
        return f"Speed set to {target} km/h"
    if command == "set_time_multiplier":
        try:
            m = int(value)
        except (TypeError, ValueError):
            raise CommandError("validation_failed", "Choose a time speed.")
        if m not in MULTIPLIERS:
            raise CommandError("validation_failed", f"Simulation time can run at {', '.join(f'{x}x' for x in MULTIPLIERS)}.")
        s["clockMultiplier"] = m
        return f"Simulation time {m}x (vehicle speed unchanged)"
    if command in ("turn_left", "turn_right", "go_straight"):
        options = junction_options(s, route)
        want = {"turn_left": "left", "turn_right": "right", "go_straight": "straight"}[command]
        if not options:
            raise CommandError("no_junction", "There is no junction ahead – the next stop is the destination.")
        if want not in options:
            avail = ", ".join(options) or "none"
            raise CommandError("turn_unavailable", f"No {want} turn at the next junction {s['segmentTo']} "
                                                   f"(possible: {avail}).")
        s["pendingTurn"] = {"at": s["segmentTo"], "to": options[want], "direction": want}
        return f"Will go {want} at {s['segmentTo']} towards {options[want]}"
    raise CommandError("validation_failed", f"Unknown command {command!r}.")
