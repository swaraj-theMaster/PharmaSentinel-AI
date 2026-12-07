"""Stage 6 – virtual IoT sensors (software-generated, clearly simulated).

Readings drift GRADUALLY towards a target (exponential smoothing plus a small
deterministic wobble from a hash of device ID and sample number), so the same
scenario always produces the same numbers – no unrelated random values.

Scenarios (synthetic test controls):
* ``normal`` – targets in the middle of the storage limits;
* ``temperature_excursion`` – temperature target 4 °C above the maximum;
* ``humidity_excursion`` – humidity target 12 % above the maximum;
* ``disconnect`` – the device stops reporting (staleness).

Alert policy (prototype engineering settings, NOT regulatory requirements):
* excursion: ``EXCURSION_SAMPLES`` consecutive samples outside the limits;
* recovery: ``RECOVERY_SAMPLES`` consecutive samples inside again (recorded,
  the alert is NOT dismissed);
* stale: no sample for ``STALE_AFTER_S`` real seconds.
"""

from __future__ import annotations

import hashlib

SAMPLE_EVERY_S = 5.0
# Stage 13 quota fix: the live reading goes to the Realtime Database every sample; the Firestore device document
# (summary / heartbeat) is written at most once per FIRESTORE_EVERY_S, and immediately whenever an event happens.
# Before: 3 stationary sensors = 36 Firestore writes per minute (~52,000/day) even with nothing else running.
FIRESTORE_EVERY_S = 60.0
HISTORY_SAMPLES = 120          # bounded window: 120 × 5 s = 10 minutes per device
EXCURSION_SAMPLES = 3
RECOVERY_SAMPLES = 3
STALE_AFTER_S = 30.0
SCENARIOS = ("normal", "temperature_excursion", "humidity_excursion", "disconnect")


def limits_for(profiles: list[dict]) -> dict:
    """Strictest combination of several storage profiles (shipment with several products):
    the highest minimum and the lowest maximum of each measure."""
    return {"minTempC": max(p["minTempC"] for p in profiles), "maxTempC": min(p["maxTempC"] for p in profiles),
            "minHumidityPct": max(p["minHumidityPct"] for p in profiles),
            "maxHumidityPct": min(p["maxHumidityPct"] for p in profiles)}


def _wobble(device_id: str, n: int, salt: str) -> float:
    h = hashlib.sha256(f"{device_id}:{n}:{salt}".encode()).digest()
    return (h[0] / 255.0 - 0.5) * 0.3  # ±0.15


def targets(lim: dict, scenario: str) -> tuple[float, float]:
    mid_t = (lim["minTempC"] + lim["maxTempC"]) / 2
    mid_h = (lim["minHumidityPct"] + lim["maxHumidityPct"]) / 2
    if scenario == "temperature_excursion":
        return lim["maxTempC"] + 4.0, mid_h
    if scenario == "humidity_excursion":
        return mid_t, lim["maxHumidityPct"] + 12.0
    return mid_t, mid_h


def next_sample(dev: dict) -> dict | None:
    """Next reading of a device state dict (mutated). None while disconnected."""
    if dev["scenario"] == "disconnect":
        return None
    t_target, h_target = targets(dev["limits"], dev["scenario"])
    n = dev["samples"] + 1
    t = dev["temperatureC"] + (t_target - dev["temperatureC"]) * 0.35 + _wobble(dev["deviceId"], n, "t")
    h = dev["humidityPct"] + (h_target - dev["humidityPct"]) * 0.35 + _wobble(dev["deviceId"], n, "h")
    dev.update({"temperatureC": round(t, 2), "humidityPct": round(h, 1), "samples": n})
    return {"seq": n, "temperatureC": dev["temperatureC"], "humidityPct": dev["humidityPct"]}


def evaluate(dev: dict) -> list[dict]:
    """Updates the excursion counters after a sample; returns started/ended events."""
    lim = dev["limits"]
    events = []
    for kind, value, lo, hi in (("temperature", dev["temperatureC"], lim["minTempC"], lim["maxTempC"]),
                                ("humidity", dev["humidityPct"], lim["minHumidityPct"], lim["maxHumidityPct"])):
        c = dev["counters"].setdefault(kind, {"out": 0, "in": 0, "active": False, "episode": 0})
        outside = value < lo or value > hi
        c["out"], c["in"] = (c["out"] + 1, 0) if outside else (0, c["in"] + 1)
        if outside and not c["active"] and c["out"] >= EXCURSION_SAMPLES:
            c["active"] = True
            c["episode"] += 1
            events.append({"type": "excursion_started", "kind": kind, "value": value, "min": lo, "max": hi,
                           "episode": c["episode"]})
        elif not outside and c["active"] and c["in"] >= RECOVERY_SAMPLES:
            c["active"] = False
            events.append({"type": "excursion_ended", "kind": kind, "value": value, "episode": c["episode"]})
    return events


def new_device(device_id: str, label: str, lim: dict, *, facility_id=None, shipment_id=None, journey_id=None,
               profile_id=None, scenario="normal") -> dict:
    t, h = targets(lim, "normal")
    return {"deviceId": device_id, "label": label, "limits": lim, "facilityId": facility_id,
            "shipmentId": shipment_id, "journeyId": journey_id, "storageProfileId": profile_id,
            "scenario": scenario, "temperatureC": round(t, 2), "humidityPct": round(h, 1), "samples": 0,
            "counters": {}, "history": [], "lastSampleAt": None, "stale": False, "staleEpisode": 0}
