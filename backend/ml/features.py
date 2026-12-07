"""Feature engineering (Stage 9, Module E) – ONE implementation for research datasets and live inference.

Every feature is computed from a small canonical input dict (built either by ``generator.py`` from the
synthetic tables or by ``operational.py`` from Firestore). Rules:

* only information available at assessment time (history strictly before the observation);
* no identifiers (organisation / carton / patient IDs) as features; no personal data at all;
* missing information stays ``None`` (NaN) – never silently 0. The model imputes training medians
  and the result reports evidence coverage; below ``MIN_EVIDENCE_COVERAGE`` no score is given.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from statistics import median

from . import sensor_summary as SS

NaN = float("nan")


def _num(x) -> float:
    return NaN if x is None else float(x)


def _ratio(a, b) -> float:
    if a is None or b is None or b == 0:
        return NaN
    return float(a) / float(b)


# ============================================================================ definitions (documentation)
# name: (definition, unit, source, missing policy, interpretation)
DOCS: dict[str, dict[str, tuple[str, str, str, str, str]]] = {
    "shipment": {
        "delay_ratio": ("actual simulated travel time ÷ planned time at the default speed", "ratio",
                        "journey.sim.simElapsedSec, plannedDistanceKm", "missing if no journey timing",
                        "1.0 = on plan; the existing delay rule fires above ≈1.5"),
        "route_deviation_episodes": ("number of separate off-route episodes", "count", "journey.sim.deviationEpisode",
                                     "missing if the journey has no simulation state", "0–1 is common"),
        "temp_out_fraction": ("share of truck sensor readings outside the product temperature range", "fraction",
                              "sensor summary", "missing if no sensor summary", "0 = always in range"),
        "temp_max_run": ("longest run of consecutive out-of-range temperature readings", "readings",
                         "sensor summary", "missing if no sensor summary", "≥3 = the existing excursion rule"),
        "temp_peak_excess": ("largest distance outside the temperature range ÷ range width", "fraction of range",
                             "sensor summary + storage profile", "missing if no sensor summary",
                             "how far, not only how long"),
        "hum_out_fraction": ("share of readings outside the humidity range", "fraction", "sensor summary",
                             "missing if no sensor summary", ""),
        "hum_max_run": ("longest run of consecutive out-of-range humidity readings", "readings", "sensor summary",
                        "missing if no sensor summary", "≥3 = excursion rule"),
        "sensor_offline_fraction": ("offline seconds ÷ (observed + offline seconds)", "fraction", "sensor summary",
                                    "missing if no sensor summary", "data completeness of the trip"),
        "rejected_scan_ratio": ("rejected scan attempts ÷ all scan attempts (pickup + delivery)", "fraction",
                                "scan_events", "missing if no scan records", "wrong / foreign codes scanned"),
        "missing_carton_ratio": ("cartons not received at the first receipt ÷ cartons shipped", "fraction",
                                 "shipment.receivedPackageIds", "always available after a receipt", ""),
        "cold_chain": ("1 if any carton needs the cold-chain profile", "0/1", "product.storageProfileId",
                       "missing if the product is unknown", "separates ambient and cold-chain patterns"),
        "log_cartons": ("log(1 + cartons in the shipment)", "log count", "shipment.packageIds", "always available",
                        "size of the delivery"),
    },
    "order": {
        "log_units": ("log(1 + units requested)", "log units", "order_items", "always available", "size"),
        "relative_units": ("units ÷ median units of the same buyer's orders in the previous 90 days", "ratio",
                           "orders (history before this order)", "missing if fewer than 3 earlier orders",
                           "compares a buyer with its own normal volume"),
        "orders_30d": ("number of the buyer's orders in the previous 30 days", "count", "orders", "0 is a real value",
                       "frequency"),
        "days_since_prev": ("days since the buyer's previous order", "days", "orders",
                            "missing for the first order", "very small values = bursts"),
        "items": ("number of product lines", "count", "order_items", "always available", ""),
        "units_vs_outflow": ("units ÷ units the buyer passed on (sold / dispensed) in the previous 30 days",
                             "ratio", "dispensing / onward shipments", "missing if no outflow is recorded",
                             "buying far more than one passes on"),
        "buyer_is_pharmacy": ("1 for a pharmacy buyer, 0 for a distributor", "0/1", "organization.type",
                              "always available", "role context, not an identity"),
        # ---- features-1.1 (Stage 10): short-window purchase activity. "previous" = strictly earlier orders of the
        # same buyer (the current order is NOT included unless the definition says so).
        "orders_1h": ("previous orders of the buyer in the hour before this order (current order excluded)", "count",
                      "orders", "0 is a real value", "several orders within an hour"),
        "orders_24h": ("previous orders of the buyer in the 24 hours before (current order excluded)", "count",
                       "orders", "0 is a real value", "short-window burst"),
        "orders_7d": ("previous orders of the buyer in the 7 days before (current order excluded)", "count", "orders",
                      "0 is a real value", ""),
        "units_24h_rel": ("(units of this order + units of the buyer's previous orders in the last 24 h) ÷ the buyer's "
                          "median order units of the previous 90 days (current order INCLUDED in the numerator)",
                          "ratio", "orders", "missing if fewer than 3 earlier orders in 90 days",
                          "volume requested within one day vs. the buyer's normal single order"),
        "min_gap_hours": ("smallest gap in hours between consecutive orders among this order and the buyer's 3 "
                          "previous orders (current order INCLUDED)", "hours", "orders",
                          "missing for the first order", "very small = rapid repeats"),
        "recent_vs_normal": ("(previous orders in the last 7 days + 1 for this order) ÷ the buyer's mean weekly orders "
                             "in days 8–90 before (current order INCLUDED)", "ratio", "orders",
                             "missing if fewer than 3 orders in days 8–90", "recent activity vs. the buyer's own normal"),
        "normal_weekly_orders": ("the buyer's mean weekly orders in days 8–90 before this order", "orders / week",
                                 "orders", "0 is a real value (no earlier activity)",
                                 "context: legitimately busy buyers order often"),
    },
    "pharmacy_week": {
        "log_units_7d": ("log(1 + units dispensed in the last 7 days)", "log units", "dispensing",
                         "0 is a real value", "volume"),
        "tx_7d": ("dispensing transactions in the last 7 days", "count", "dispensing", "0 is a real value", ""),
        "mean_units_tx": ("mean units per transaction in the last 7 days", "units", "dispensing",
                          "missing if no transaction", ""),
        "max_units_tx": ("largest single transaction in the last 7 days", "units", "dispensing",
                         "missing if no transaction", ""),
        "relative_week": ("units in the last 7 days ÷ mean weekly units of the 4 weeks before", "ratio",
                          "dispensing", "missing without earlier activity", "compares a pharmacy with itself"),
        "dispensed_vs_received_28d": ("units dispensed ÷ units received in the last 28 days (capped at 10)",
                                      "ratio", "dispensing + receipts", "missing if nothing was received or dispensed",
                                      "dispensing more than was delivered"),
        "blocked_attempts_7d": ("dispensing attempts refused by the prescription rules in the last 7 days", "count",
                                "alerts (category prescription)", "missing if not recorded", ""),
        "stock_discrepancy_ratio": ("cartons whose original ≠ remaining + dispensed ÷ cartons held", "fraction",
                                    "packages", "missing if no cartons held", "quantity conservation"),
        "holds_28d": ("cartons put on quality hold in the last 28 days", "count", "packages", "0 is a real value",
                      ""),
    },
}
from . import config as _C  # noqa: E402

_V11_ORDER = ["orders_1h", "orders_24h", "orders_7d", "units_24h_rel", "min_gap_hours", "recent_vs_normal",
              "normal_weekly_orders"]
FEATURE_SETS = {
    "features-1.0": {k: [f for f in v if not (k == "order" and f in _V11_ORDER)] for k, v in DOCS.items()},
    "features-1.1": {k: list(v) for k, v in DOCS.items()},
}
FEATURES = FEATURE_SETS[_C.FEATURE_VERSION]           # current version (new training runs)
CORE = {
    "shipment": ["delay_ratio", "route_deviation_episodes", "temp_out_fraction", "hum_out_fraction",
                 "rejected_scan_ratio", "missing_carton_ratio"],
    "order": ["log_units", "relative_units", "orders_30d", "days_since_prev", "units_vs_outflow"],
    "pharmacy_week": ["log_units_7d", "tx_7d", "relative_week", "dispensed_vs_received_28d",
                      "stock_discrepancy_ratio"],
}


# ============================================================================ computations
def shipment_features(x: dict) -> dict:
    s = SS.derived(x.get("sensor"))
    lim = (x.get("sensor") or {}).get("limits") or {}
    peak = None
    if s["tempMax"] is not None and lim:
        width = max(0.1, lim["maxTempC"] - lim["minTempC"])
        peak = max(0.0, s["tempMax"] - lim["maxTempC"], lim["minTempC"] - s["tempMin"]) / width
    sensor = x.get("sensor") or {}
    offline = None
    if s["observedSec"] is not None:
        offline = s["offlineSec"] / (s["observedSec"] + s["offlineSec"]) if (s["observedSec"] + s["offlineSec"]) else 0.0
    cartons = x.get("cartons")
    return {
        "delay_ratio": _ratio(x.get("actualSec"), x.get("expectedSec")),
        "route_deviation_episodes": _num(x.get("deviationEpisodes")),
        "temp_out_fraction": _num(s["tempOutFraction"]),
        "temp_max_run": _num(sensor.get("tempMaxRun") if s["readings"] else None),
        "temp_peak_excess": _num(peak),
        "hum_out_fraction": _num(s["humOutFraction"]),
        "hum_max_run": _num(sensor.get("humMaxRun") if s["readings"] else None),
        "sensor_offline_fraction": _num(offline),
        "rejected_scan_ratio": _ratio(x.get("scanRejected"), x.get("scanAttempts")),
        "missing_carton_ratio": _ratio(x.get("missingAtFirstReceipt"), cartons),
        "cold_chain": _num(None if x.get("coldChain") is None else (1.0 if x["coldChain"] else 0.0)),
        "log_cartons": _num(None if cartons is None else math.log1p(cartons)),
    }


def order_features(x: dict) -> dict:
    at: datetime = x["at"]
    hist = sorted((t, u) for t, u in (x.get("history") or []) if t < at)   # strictly earlier: no leakage
    prior90 = [u for t, u in hist if t >= at - timedelta(days=90)]
    prev = max((t for t, _ in hist), default=None)
    med90 = median(prior90) if len(prior90) >= 3 else None
    rel = x["units"] / med90 if med90 and med90 > 0 else None
    outflow = x.get("buyerOutflow30d")
    # features-1.1: short windows (previous orders only, unless stated)
    last24 = [(t, u) for t, u in hist if t >= at - timedelta(hours=24)]
    base = [t for t, _ in hist if at - timedelta(days=90) <= t < at - timedelta(days=7)]
    weekly = len(base) / (83.0 / 7.0)
    times = [t for t, _ in hist[-3:]] + [at]
    gaps = [(b - a).total_seconds() / 3600.0 for a, b in zip(times, times[1:])]
    return {
        "log_units": math.log1p(x["units"]),
        "relative_units": _num(rel),
        "orders_30d": float(sum(1 for t, _ in hist if t >= at - timedelta(days=30))),
        "days_since_prev": _num(None if prev is None else (at - prev).total_seconds() / 86400.0),
        "items": float(x.get("items") or 1),
        "units_vs_outflow": _ratio(x["units"], outflow) if outflow else NaN,
        "buyer_is_pharmacy": 1.0 if x.get("buyerType") == "pharmacy" else 0.0,
        "orders_1h": float(sum(1 for t, _ in hist if t >= at - timedelta(hours=1))),
        "orders_24h": float(len(last24)),
        "orders_7d": float(sum(1 for t, _ in hist if t >= at - timedelta(days=7))),
        "units_24h_rel": _num((x["units"] + sum(u for _, u in last24)) / med90 if med90 and med90 > 0 else None),
        "min_gap_hours": _num(min(gaps) if gaps else None),
        "recent_vs_normal": _num((sum(1 for t, _ in hist if t >= at - timedelta(days=7)) + 1) / weekly
                                 if len(base) >= 3 else None),
        "normal_weekly_orders": weekly,
    }


def pharmacy_week_features(x: dict) -> dict:
    at: datetime = x["at"]
    disp = [(t, u) for t, u in (x.get("dispensing") or []) if t <= at]
    rec = [(t, u) for t, u in (x.get("received") or []) if t <= at]
    week = [u for t, u in disp if t > at - timedelta(days=7)]
    prior = [u for t, u in disp if at - timedelta(days=35) < t <= at - timedelta(days=7)]
    d28 = sum(u for t, u in disp if t > at - timedelta(days=28))
    r28 = sum(u for t, u in rec if t > at - timedelta(days=28))
    rel = sum(week) / (sum(prior) / 4.0) if prior and sum(prior) > 0 else None
    dvr = None
    if r28 > 0:
        dvr = min(10.0, d28 / r28)
    elif d28 > 0 and x.get("receivedKnown", True):
        dvr = 10.0
    held = x.get("cartonsHeld")
    return {
        "log_units_7d": math.log1p(sum(week)),
        "tx_7d": float(len(week)),
        "mean_units_tx": _num(sum(week) / len(week) if week else None),
        "max_units_tx": _num(max(week) if week else None),
        "relative_week": _num(rel),
        "dispensed_vs_received_28d": _num(dvr),
        "blocked_attempts_7d": _num(x.get("blocked7d")),
        "stock_discrepancy_ratio": _ratio(x.get("cartonsInconsistent"), held) if held else NaN,
        "holds_28d": _num(x.get("holds28d")),
    }


COMPUTE = {"shipment": shipment_features, "order": order_features, "pharmacy_week": pharmacy_week_features}


def compute(kind: str, x: dict, version: str | None = None) -> dict:
    """Features of ``kind`` in the order of ``version`` (default: current). One implementation for every version:
    the newest definition is computed and the version's columns are selected (earlier columns never change)."""
    full = COMPUTE[kind](x)
    assert list(full) == FEATURE_SETS["features-1.1"][kind], f"feature order changed for {kind}"
    cols = FEATURE_SETS[version or _C.FEATURE_VERSION][kind]
    return {c: full[c] for c in cols}


def burst_rule(f: dict) -> list[str]:
    """Stage 10 short-window purchase-pattern rule (INFORMATIONAL – shown next to the existing rules, never creates a
    finding). Thresholds chosen on the TRAINING dataset's validation organisations (full-s20261210) and measured once
    on fresh data (full-s20261299): ≥ 2 previous orders in 24 h AND the smallest recent gap ≤ 1.5 h AND the day's
    volume ≥ 2× the buyer's median order. ML_STAGE10_IMPROVEMENT_REPORT.md §5."""
    def num(k):
        v = f.get(k)
        return v if isinstance(v, (int, float)) and v == v else None

    o24, gap, u24 = num("orders_24h"), num("min_gap_hours"), num("units_24h_rel")
    if o24 is not None and o24 >= 2 and gap is not None and gap <= 1.5 and u24 is not None and u24 >= 2:
        return ["short-window purchase pattern (Stage 10 comparison rule, informational)"]
    return []


def coverage(kind: str, values: dict) -> float:
    core = CORE[kind]
    ok = sum(1 for k in core if SS.finite(values.get(k)))
    return ok / len(core)


# ---- rule baselines (Module H): the EXISTING deterministic rules where they exist -------------------------
def rule_flags(kind: str, f: dict) -> list[str]:
    """Which existing (or, for orders, simple documented) rules would flag this observation."""
    flags = []

    def gt(k, v):
        return SS.finite(f.get(k)) and f[k] > v

    if kind == "shipment":
        if gt("delay_ratio", 1.5):
            flags.append("delay rule (Stage 6)")
        if gt("route_deviation_episodes", 0):
            flags.append("route deviation rule (Stage 6)")
        if (SS.finite(f.get("temp_max_run")) and f["temp_max_run"] >= 3) or \
                (SS.finite(f.get("hum_max_run")) and f["hum_max_run"] >= 3):
            flags.append("excursion rule: 3 consecutive readings (Stage 6)")
        if gt("missing_carton_ratio", 0):
            flags.append("partial-receipt rule (Stage 7)")
        if gt("sensor_offline_fraction", 0.0):
            flags.append("sensor offline rule (Stage 6)")
    elif kind == "order":
        if gt("relative_units", 3.0):
            flags.append("simple threshold: > 3× the buyer's median order (comparison rule, Stage 9)")
    elif kind == "pharmacy_week":
        if gt("blocked_attempts_7d", 0):
            flags.append("blocked dispensing attempt rule (Stage 7)")
        if gt("stock_discrepancy_ratio", 0):
            flags.append("quantity conservation rule (Stage 7/8)")
    return flags
