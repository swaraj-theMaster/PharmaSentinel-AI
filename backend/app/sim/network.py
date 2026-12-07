"""Stage 6 – the fictional road network (local, deterministic, synthetic).

The "PharmaSentinel demo region" is an invented grid of junctions with a few
diagonal roads and missing links. Coordinates are kilometres on a flat plane
(x to the east, y to the north). It is NOT real geography: facility names are
attached to invented nodes only so the demo has somewhere to drive.

Version string ``NETWORK_VERSION`` is stored on every planned route, so a route
keeps meaning the same roads after a refresh or restart.
"""

from __future__ import annotations

import heapq
import math
from functools import lru_cache

NETWORK_VERSION = "fictional-net-v1"
ROWS = "ABCD"   # south → north
COLS = 6        # west → east
SPACING_KM = 1.6

# Facility → (node id, x, y, attached junction). Facilities that are not listed
# (e.g. created by onboarding) are attached to a junction chosen from their ID.
FACILITY_NODES = {
    "FAC-W01": ("F-W01", -1.3, 1.6, "J-B1"),
    "FAC-D01": ("F-D01", 9.3, 3.2, "J-C6"),
    "FAC-D02": ("F-D02", 9.3, 0.0, "J-A6"),
    "FAC-P01": ("F-P01", 6.4, 6.1, "J-D5"),
    "FAC-P02": ("F-P02", 3.2, 6.1, "J-D3"),
    "FAC-M01": ("F-M01", 1.6, -1.3, "J-A2"),
    "FAC-M02": ("F-M02", -1.3, 4.8, "J-D1"),
}
# Missing grid links make some routes bend; diagonals give real alternatives.
REMOVED = {("J-B3", "J-C3"), ("J-C4", "J-C5"), ("J-A4", "J-A5")}
DIAGONALS = [("J-B2", "J-C3"), ("J-C4", "J-D5"), ("J-A3", "J-B4")]


def _junction(r: int, c: int) -> str:
    return f"J-{ROWS[r]}{c + 1}"


@lru_cache(maxsize=1)
def network() -> dict:
    nodes: dict[str, dict] = {}
    for r in range(len(ROWS)):
        for c in range(COLS):
            nodes[_junction(r, c)] = {"id": _junction(r, c), "x": c * SPACING_KM, "y": r * SPACING_KM,
                                      "kind": "junction", "label": _junction(r, c)}
    edges: set[tuple[str, str]] = set()
    for r in range(len(ROWS)):
        for c in range(COLS):
            if c + 1 < COLS:
                edges.add((_junction(r, c), _junction(r, c + 1)))
            if r + 1 < len(ROWS):
                edges.add((_junction(r, c), _junction(r + 1, c)))
    edges -= REMOVED
    edges |= set(DIAGONALS)
    for fac, (nid, x, y, junction) in FACILITY_NODES.items():
        nodes[nid] = {"id": nid, "x": x, "y": y, "kind": "facility", "label": fac, "facilityId": fac}
        edges.add((nid, junction))
    adjacency: dict[str, list[str]] = {n: [] for n in nodes}
    segments = []
    for a, b in sorted(edges):
        length = round(math.dist((nodes[a]["x"], nodes[a]["y"]), (nodes[b]["x"], nodes[b]["y"])), 3)
        segments.append({"from": a, "to": b, "lengthKm": length})
        adjacency[a].append(b)
        adjacency[b].append(a)
    for k in adjacency:
        adjacency[k].sort()
    return {"version": NETWORK_VERSION, "name": "PharmaSentinel demo region (fictional)", "nodes": nodes,
            "segments": segments, "adjacency": adjacency}


def node(nid: str) -> dict:
    return network()["nodes"][nid]


def length(a: str, b: str) -> float:
    na, nb = node(a), node(b)
    return math.dist((na["x"], na["y"]), (nb["x"], nb["y"]))


def neighbours(nid: str) -> list[str]:
    return network()["adjacency"][nid]


def facility_node(facility_id: str) -> str:
    if facility_id in FACILITY_NODES:
        return FACILITY_NODES[facility_id][0]
    # Deterministic fallback: a junction chosen from the facility ID.
    junctions = sorted(n for n, v in network()["nodes"].items() if v["kind"] == "junction")
    return junctions[sum(ord(ch) for ch in facility_id) % len(junctions)]


def heading(a: str, b: str) -> float:
    """Compass-style heading in degrees (0 = east, 90 = north)."""
    na, nb = node(a), node(b)
    return math.degrees(math.atan2(nb["y"] - na["y"], nb["x"] - na["x"])) % 360


def shortest_path(start: str, goal: str, avoid_first: str | None = None) -> list[str] | None:
    """Dijkstra with deterministic tie-breaking. ``avoid_first`` forbids an immediate U-turn."""
    dist = {start: 0.0}
    prev: dict[str, str] = {}
    heap = [(0.0, start)]
    done = set()
    while heap:
        d, n = heapq.heappop(heap)
        if n in done:
            continue
        done.add(n)
        if n == goal:
            break
        for m in neighbours(n):
            if n == start and m == avoid_first:
                continue
            nd = d + length(n, m)
            if nd < dist.get(m, math.inf) - 1e-9:
                dist[m] = nd
                prev[m] = n
                heapq.heappush(heap, (nd, m))
    if goal not in dist:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(prev[path[-1]])
    return list(reversed(path))


def path_length(path: list[str]) -> float:
    return sum(length(a, b) for a, b in zip(path, path[1:]))


def turn_options(came_from: str, at: str) -> dict[str, str]:
    """{"left"/"straight"/"right": next node} at junction ``at`` when arriving from ``came_from``.

    Angles are measured from the current heading: left = turning anticlockwise by
    more than 25°, right = clockwise by more than 25°, straight = within 25°. The
    road back (U-turn) is never offered. With several left (or right) roads the
    sharpest one is "left"/"right"."""
    h = heading(came_from, at)
    out: dict[str, tuple[float, str]] = {}
    for m in neighbours(at):
        if m == came_from:
            continue
        delta = (heading(at, m) - h + 540) % 360 - 180  # -180..180, positive = anticlockwise
        kind = "straight" if abs(delta) <= 25 else ("left" if delta > 0 else "right")
        score = abs(delta)
        if kind == "straight":
            if "straight" not in out or score < out["straight"][0]:
                out["straight"] = (score, m)
        elif kind not in out or score > out[kind][0]:
            out[kind] = (score, m)
    return {k: v[1] for k, v in sorted(out.items())}


def public_network() -> dict:
    """JSON for the map (no internal adjacency)."""
    n = network()
    return {"version": n["version"], "name": n["name"],
            "nodes": [dict(v) for v in sorted(n["nodes"].values(), key=lambda x: x["id"])],
            "segments": [dict(s) for s in n["segments"]]}
