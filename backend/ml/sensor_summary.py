"""Compact, incremental journey-level sensor summaries (Stage 9, Module F).

The live simulator keeps only a bounded RTDB history (120 readings). For anomaly detection we keep,
per device, a small running summary that is updated with every reading and stored in the SAME
Firestore write the simulator already makes for each reading (no extra writes, Spark friendly).

Time: readings are taken every ``sample_every_s`` seconds of SERVER (wall-clock) time; the
simulation's time multiplier does NOT apply to sensors, so durations here are server seconds
(``readings × sample interval``) – never "simulated minutes".
"""

from __future__ import annotations

import math

SUMMARY_VERSION = "sensor-summary-1"


def empty(limits: dict, sample_every_s: float) -> dict:
    return {"version": SUMMARY_VERSION, "sampleEverySec": float(sample_every_s), "limits": dict(limits),
            "readings": 0, "tempMin": None, "tempMax": None, "tempSum": 0.0, "humMin": None, "humMax": None,
            "humSum": 0.0, "tempOut": 0, "humOut": 0, "tempRun": 0, "humRun": 0, "tempMaxRun": 0, "humMaxRun": 0,
            "tempEpisodes": 0, "humEpisodes": 0, "offlineEpisodes": 0, "offlineSec": 0.0,
            "firstAt": None, "lastAt": None}


def add_reading(s: dict, temp: float, hum: float, at: str | None = None, excursion_samples: int = 3) -> dict:
    """Adds one reading (pure update of the dict). An 'episode' starts when a run of out-of-range readings
    reaches ``excursion_samples`` (the same rule as the live alert: 3 consecutive readings)."""
    lim = s["limits"]
    s["readings"] += 1
    s["tempMin"] = temp if s["tempMin"] is None else min(s["tempMin"], temp)
    s["tempMax"] = temp if s["tempMax"] is None else max(s["tempMax"], temp)
    s["humMin"] = hum if s["humMin"] is None else min(s["humMin"], hum)
    s["humMax"] = hum if s["humMax"] is None else max(s["humMax"], hum)
    s["tempSum"] += temp
    s["humSum"] += hum
    for key, value, lo, hi in (("temp", temp, lim["minTempC"], lim["maxTempC"]),
                               ("hum", hum, lim["minHumidityPct"], lim["maxHumidityPct"])):
        if value < lo or value > hi:
            s[f"{key}Out"] += 1
            s[f"{key}Run"] += 1
            if s[f"{key}Run"] == excursion_samples:
                s[f"{key}Episodes"] += 1
            s[f"{key}MaxRun"] = max(s[f"{key}MaxRun"], s[f"{key}Run"])
        else:
            s[f"{key}Run"] = 0
    if at is not None:
        s["firstAt"] = s["firstAt"] or at
        s["lastAt"] = at
    return s


def add_offline(s: dict, seconds: float) -> dict:
    s["offlineEpisodes"] += 1
    s["offlineSec"] += float(seconds)
    return s


def derived(s: dict | None, expected_sec: float | None = None) -> dict:
    """Interpretable values for features / display. Missing summary -> every value None (never 0)."""
    keys = ("readings", "tempMean", "tempMin", "tempMax", "humMean", "humMin", "humMax", "tempOutFraction",
            "humOutFraction", "tempExcursionSec", "humExcursionSec", "tempEpisodes", "humEpisodes",
            "offlineSec", "observedSec", "completeness")
    if not s or not s.get("readings"):
        return {k: None for k in keys}
    n = s["readings"]
    every = s.get("sampleEverySec") or 5.0
    observed = n * every
    completeness = None
    if expected_sec and expected_sec > 0:
        completeness = min(1.0, observed / expected_sec)
    return {"readings": n, "tempMean": round(s["tempSum"] / n, 2), "tempMin": s["tempMin"], "tempMax": s["tempMax"],
            "humMean": round(s["humSum"] / n, 2), "humMin": s["humMin"], "humMax": s["humMax"],
            "tempOutFraction": s["tempOut"] / n, "humOutFraction": s["humOut"] / n,
            "tempExcursionSec": s["tempOut"] * every, "humExcursionSec": s["humOut"] * every,
            "tempEpisodes": s["tempEpisodes"], "humEpisodes": s["humEpisodes"], "offlineSec": s["offlineSec"],
            "observedSec": observed, "completeness": completeness}


def finite(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))
