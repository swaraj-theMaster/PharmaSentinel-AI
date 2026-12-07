"""Regulatory surveillance centre (Stage 10, Modules A–G): national summary, state-wise geographic aggregation
(operational demo vs isolated synthetic research), state drill-down and the unified triage list.
Formulas, denominators, colour classes and the attribution policy: docs/GEOGRAPHIC_SURVEILLANCE_SPEC.md.

Reads are BOUNDED (each collection ≤ ``LIMIT`` most-relevant documents) and cached briefly in memory; the
geographic aggregation of the operational data is also stored in ``analytics_snapshots/geo_operational`` with its
computation time, and research aggregations in local files – never recomputed on every screen refresh.
Wording: "recorded review activity" / "synthetic surveillance findings" – never "dangerous" or "fraudulent".
"""

from __future__ import annotations

import csv
import hashlib
import json
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import geo

LIMIT = 2000
CACHE_S = 20
_cache: dict = {}
_lock = threading.Lock()

PERIODS = {"7d": 7, "30d": 30, "90d": 90, "all": None}
TRANSPORT_CATS = {"storage", "delay", "route_deviation", "device", "scan_mismatch"}
DOCUMENT_ALERT_CATS = {"certificate"}
OPEN_ALERT = {"open", "acknowledged", "investigating", "reopened"}
OPEN_FINDING = {"open", "acknowledged", "under_review", "escalated_for_stage10", "escalated_to_investigation",
                "reopened"}
CASE_ACTIVE = {"open", "under_review", "awaiting_clarification", "decision_pending", "reopened"}
MIN_ORGS = 2              # a per-organisation rate is shown only with ≥ 2 observed organisations in the state
MIN_SHIPMENTS = 5         # a per-shipment rate only with ≥ 5 observed shipments
# colour classes for rates (documented thresholds)
ORG_RATE = (25.0, 75.0)       # per 100 observed organisations: < 25 low, 25–75 moderate, ≥ 75 high
SHIP_RATE = (5.0, 15.0)       # per 100 observed shipments
RESEARCH_RATE = (5.0, 10.0)   # research: flagged observations per 100 observations: < 5 low, 5–10 moderate, ≥ 10 high
RESEARCH_MIN_OBS = 50
LAYERS = {
    "findings": {"label": "Open surveillance findings (all Stage 9 evidence types)", "denominator": "organizations"},
    "ml": {"label": "Statistical ML anomalies (Isolation Forest – prompts for review)", "denominator": "organizations"},
    "integrity": {"label": "Blockchain integrity discrepancies (confirmed, shown separately)",
                  "denominator": "organizations"},
    "documents": {"label": "OCR registry mismatches and document alerts", "denominator": "organizations"},
    "transport": {"label": "Transport and sensor alerts", "denominator": "shipments"},
    "compliance": {"label": "Compliance assessments (demo-compliance-1.0)", "denominator": "organizations"},
    "cases_open": {"label": "Open investigations", "denominator": "organizations"},
    "cases_resolved": {"label": "Resolved investigations", "denominator": "organizations"},
}
RESEARCH_LAYERS = {
    "ml": "Observations flagged by the active Isolation Forest models",
    "scenarios": "Injected synthetic anomaly scenarios (research ground truth)",
    "rules": "Observations flagged by the existing deterministic rules",
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def db():
    from .firebase import db as _db

    return _db()


def invalidate() -> None:
    with _lock:
        _cache.clear()


def _stream(col: str, order: str | None = None) -> list[dict]:
    from google.cloud import firestore

    q = db().collection(col)
    if order:
        q = q.order_by(order, direction=firestore.Query.DESCENDING)
    return [s.to_dict() | {"id": (s.to_dict() or {}).get("id") or s.id} for s in q.limit(LIMIT).stream()]


def load() -> dict:
    """One bounded snapshot of what surveillance needs (cached CACHE_S seconds)."""
    with _lock:
        hit = _cache.get("data")
        if hit and time.time() - hit[0] < CACHE_S:
            return hit[1]
    data = {
        "organizations": _stream("organizations"), "facilities": _stream("facilities"),
        "shipments": _stream("shipments"), "alerts": _stream("alerts", "raisedAt"),
        "findings": _stream("surveillance_findings", "assessedAt"),
        "compliance": _stream("compliance_assessments", "assessedAt"),
        "cases": _stream("investigation_cases", "createdAt"),
        "held": [s.to_dict() | {"id": s.id} for s in
                 db().collection("packages").where("state", "==", "held").limit(LIMIT).stream()],
        "journeys_active": sum(1 for _ in db().collection("journeys").where(
            "status", "in", ["ready", "moving", "paused", "arrived"]).limit(LIMIT).stream()),
        "loadedAt": now(),
    }
    with _lock:
        _cache["data"] = (time.time(), data)
    return data


# ===================================================================== attribution (Module C)
class Maps:
    def __init__(self, d: dict):
        self.org_state = {o["id"]: geo.normalize(o.get("stateCode")) for o in d["organizations"]}
        self.org = {o["id"]: o for o in d["organizations"]}
        self.fac = {f["id"]: f for f in d["facilities"]}
        self.ship = {s["id"]: s for s in d["shipments"]}

    def fac_state(self, fid):
        f = self.fac.get(fid)
        if not f:
            return geo.UNASSIGNED
        st = geo.normalize(f.get("stateCode"))
        return st if st != geo.UNASSIGNED else self.org_state.get(f.get("organizationId"), geo.UNASSIGNED)

    def ship_states(self, sid) -> dict:
        s = self.ship.get(sid)
        if not s:
            return {}
        return {"source": self.fac_state(s.get("sourceFacilityId")),
                "destination": self.fac_state(s.get("destinationFacilityId"))}


def attribute(kind: str, rec: dict, m: Maps) -> dict[str, list[str]]:
    """state → roles. Policy (docs/GEOGRAPHIC_SURVEILLANCE_SPEC.md §4):
    shipment-related records → source AND destination state (roles kept); facility sensor alerts → facility state;
    organisation records → each linked organisation's state; driver-only records → UNASSIGNED (drivers have no
    state); an explicit, valid event location is used only when no organisation / facility link exists."""
    out: dict[str, set] = defaultdict(set)
    sid = rec.get("shipmentId") or (rec.get("entityId") if (rec.get("entityType") or "").lower() == "shipment"
                                    else None)
    if kind == "alert" and (rec.get("entityType") or "").lower() in ("facility", "device") and \
            str(rec.get("entityId") or "").startswith(("FAC-", "DEV-FAC")):
        fid = str(rec["entityId"]).replace("DEV-", "")
        out[m.fac_state(fid)].add("facility")
    elif sid and sid in m.ship:
        for role, st in m.ship_states(sid).items():
            out[st].add(role)
    elif kind == "case":
        for st in rec.get("stateCodes") or []:
            out[geo.normalize(st)].add("case_organization")
    else:
        for o in rec.get("organizationIds") or []:
            out[m.org_state.get(o, geo.UNASSIGNED)].add("organization")
        if kind == "compliance":
            out[m.org_state.get(rec.get("organizationId"), geo.UNASSIGNED)].add("organization")
    if not out:
        st = geo.normalize(rec.get("stateCode"))
        out[st].add("event_location" if st != geo.UNASSIGNED else "unattributed")
    return {k: sorted(v) for k, v in out.items()}


def _in_period(t, days) -> bool:
    if days is None:
        return True
    return bool(t) and t >= now() - timedelta(days=days)


def _cls(count: int, denom: int, kind: str) -> tuple[str, float | None]:
    lo, hi = ORG_RATE if kind == "organizations" else SHIP_RATE
    minimum = MIN_ORGS if kind == "organizations" else MIN_SHIPMENTS
    if denom == 0 and count == 0:
        return "no_records", None
    if count == 0:
        return "observed_zero", 0.0
    if denom < minimum:
        return "insufficient_evidence", None
    rate = round(100.0 * count / denom, 1)
    return ("low" if rate < lo else "moderate" if rate < hi else "high"), rate


# ===================================================================== operational map (Modules D / E)
def _layer_records(layer: str, d: dict, days) -> list[tuple[str, dict, bool]]:
    """(kind, record, open) of a layer within the period."""
    out = []
    if layer in ("findings", "ml", "documents"):
        for f in d["findings"]:
            if not _in_period(f.get("assessedAt"), days):
                continue
            if layer == "ml" and f.get("kind") != "ml_anomaly":
                continue
            if layer == "documents" and f.get("kind") != "ocr_registry":
                continue
            is_open = f.get("reviewStatus", "open") in OPEN_FINDING
            if layer == "findings" and not is_open:
                continue
            out.append(("finding", f, is_open))
    if layer in ("documents", "transport", "integrity"):
        for a in d["alerts"]:
            if not _in_period(a.get("raisedAt"), days):
                continue
            cat = a.get("category")
            ok = (layer == "documents" and cat in DOCUMENT_ALERT_CATS) or \
                 (layer == "transport" and cat in TRANSPORT_CATS) or \
                 (layer == "integrity" and cat == "blockchain_integrity")
            if ok:
                out.append(("alert", a, a.get("status") in OPEN_ALERT))
    if layer in ("cases_open", "cases_resolved"):
        for c in d["cases"]:
            if layer == "cases_open" and c.get("status") in CASE_ACTIVE and _in_period(c.get("createdAt"), days):
                out.append(("case", c, True))
            if layer == "cases_resolved" and c.get("status") in ("resolved", "closed") and \
                    _in_period((c.get("resolution") or {}).get("at") or c.get("latestActivityAt"), days):
                out.append(("case", c, False))
    return out


def latest_compliance(d: dict) -> dict[str, dict]:
    latest = {}
    for c in d["compliance"]:                      # sorted newest first
        latest.setdefault(c.get("organizationId"), c)
    return latest


def operational_map(layer: str = "findings", period: str = "30d", d: dict | None = None) -> dict:
    if layer not in LAYERS:
        raise ValueError("unknown layer")
    days = PERIODS.get(period, 30)
    d = d or load()
    m = Maps(d)
    orgs_by_state: dict[str, list] = defaultdict(list)
    for o in d["organizations"]:
        orgs_by_state[m.org_state[o["id"]]].append(o["id"])
    ships_by_state: dict[str, set] = defaultdict(set)
    for s in d["shipments"]:
        if not _in_period(s.get("dispatchedAt") or s.get("receivedAt"), days) and days is not None:
            continue
        for st in set(m.ship_states(s["id"]).values()):
            ships_by_state[st].add(s["id"])
    held_by_state: dict[str, int] = defaultdict(int)
    for p in d["held"]:
        held_by_state[m.fac_state(p.get("custodianId"))] += 1
    integrity_by_state: dict[str, int] = defaultdict(int)
    for a in d["alerts"]:
        if a.get("category") == "blockchain_integrity" and a.get("status") in OPEN_ALERT:
            for st in attribute("alert", a, m):
                integrity_by_state[st] += 1
    denom_kind = LAYERS[layer]["denominator"]
    counts: dict[str, set] = defaultdict(set)
    open_counts: dict[str, set] = defaultdict(set)
    roles: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    distinct, distinct_open = set(), set()
    comp_by_state: dict[str, list] = defaultdict(list)
    if layer == "compliance":
        for org, c in latest_compliance(d).items():
            comp_by_state[m.org_state.get(org, geo.UNASSIGNED)].append(c)
    else:
        for kind, rec, is_open in _layer_records(layer, d, days):
            key = f"{kind}:{rec['id']}"
            distinct.add(key)
            if is_open:
                distinct_open.add(key)
            for st, rs in attribute(kind, rec, m).items():
                counts[st].add(key)
                if is_open:
                    open_counts[st].add(key)
                for r in rs:
                    roles[st][r] += 1
    states = []
    for code in geo.CODES + [geo.UNASSIGNED]:
        n_org = len(orgs_by_state.get(code, []))
        n_ship = len(ships_by_state.get(code, set()))
        denom = n_org if denom_kind == "organizations" else n_ship
        row = {"code": code, "name": geo.name(code), "kind": geo.KINDS.get(code, "unassigned"),
               "observedOrganizations": n_org, "observedShipments": n_ship,
               "heldCartons": held_by_state.get(code, 0), "openIntegrityDiscrepancies": integrity_by_state.get(code, 0)}
        if layer == "compliance":
            cs = comp_by_state.get(code, [])
            reliable = [c for c in cs if c.get("reliability") == "reliable" and c.get("overallScore") is not None]
            prio = [c for c in cs if c.get("priorityReview")]
            row.update({"assessed": len(cs), "reliable": len(reliable), "priorityReview": len(prio),
                        "meanReliableScore": round(sum(c["overallScore"] for c in reliable) / len(reliable), 1)
                        if reliable else None,
                        "bands": {b: sum(1 for c in cs if c.get("band") == b) for b in
                                  ("higher_demo_compliance", "needs_attention", "priority_review")},
                        "insufficient": sum(1 for c in cs if c.get("reliability") == "insufficient")})
            if n_org == 0:
                row["class"] = "no_records"
            elif not cs:
                row["class"] = "insufficient_evidence"
            elif prio:
                row["class"] = "high"
            elif any(c.get("band") == "needs_attention" for c in cs):
                row["class"] = "moderate"
            elif reliable:
                row["class"] = "low"
            else:
                row["class"] = "insufficient_evidence"
            row["count"] = len(prio)
            row["rate"] = round(100 * len(prio) / n_org, 1) if n_org >= MIN_ORGS else None
        else:
            cnt = len(counts.get(code, set()))
            cls, rate = _cls(cnt, denom, denom_kind)
            row.update({"count": cnt, "openCount": len(open_counts.get(code, set())), "denominator": denom,
                        "rate": rate, "class": cls, "roles": dict(roles.get(code, {}))})
        states.append(row)
    attributed = sum(r.get("count", 0) for r in states) if layer != "compliance" else None
    return {"mode": "operational", "layer": layer, "layerLabel": LAYERS[layer]["label"], "period": period,
            "periodDays": days, "denominator": denom_kind, "states": states,
            "national": {"distinctRecords": len(distinct), "distinctOpen": len(distinct_open),
                         "stateAttributions": attributed,
                         "note": "A shipment record counts in its source AND destination state on the map; the "
                                 "national totals count each record once."},
            "thresholds": {"organizationRatePer100": ORG_RATE, "shipmentRatePer100": SHIP_RATE,
                           "minimumOrganizations": MIN_ORGS, "minimumShipments": MIN_SHIPMENTS},
            "computedAt": now(), "dataLoadedAt": d["loadedAt"],
            "coverage": {"organizationsTotal": len(d["organizations"]),
                         "organizationsWithState": sum(1 for o in d["organizations"]
                                                       if m.org_state[o["id"]] != geo.UNASSIGNED),
                         "statesWithOrganizations": sum(1 for r in states if r["observedOrganizations"] and
                                                        r["code"] != geo.UNASSIGNED)},
            "label": "Operational demo data – fictional organisations of this local application. Recorded review "
                     "activity, not a statement about any real state."}


# ===================================================================== research map (Module E)
def research_map(dataset: str = "full-s20261201", layer: str = "ml") -> dict:
    """Aggregates the isolated research dataset (files) with the ACTIVE models – cached in a local file."""
    from ml import config as C
    from ml import features as F
    from ml import registry as R

    if layer not in RESEARCH_LAYERS:
        raise ValueError("unknown research layer")
    ds = C.DATASETS_DIR / dataset
    if not (ds / "organizations.csv").exists():
        return {"mode": "research", "available": False, "dataset": dataset,
                "message": "The research dataset is not on this computer (scripts\\ml-generate.ps1)."}
    reg = R.registry()
    versions = {k: (reg.get(k) or {}).get("active") for k in C.KINDS}
    cache_dir = C.REPORTS_DIR.parent / "research_geo"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = f"{dataset}__{hashlib.sha256(json.dumps(versions, sort_keys=True).encode()).hexdigest()[:12]}.json"
    cfile = cache_dir / key
    if cfile.exists():
        agg = json.loads(cfile.read_text(encoding="utf-8"))
    else:
        agg = _research_aggregate(ds, versions, C, F, R)
        cfile.write_text(json.dumps(agg, default=str), encoding="utf-8")
    states = []
    for code in geo.CODES + [geo.UNASSIGNED]:
        s = agg["states"].get(code, {"organizations": 0, "observations": 0, "ml": 0, "scenarios": 0, "rules": 0})
        cnt = s[layer]
        _c, rate = _cls(cnt, s["organizations"], "organizations")
        obs_rate = round(100 * cnt / s["observations"], 2) if s["observations"] else None
        # research colours: flagged OBSERVATIONS per 100 observations (each research organisation has many
        # observations over 180 days, so a per-organisation rate is not comparable to the operational map)
        if not s["observations"]:
            cls = "no_records"
        elif cnt == 0:
            cls = "observed_zero"
        elif s["observations"] < RESEARCH_MIN_OBS:
            cls = "insufficient_evidence"
        else:
            cls = "low" if obs_rate < RESEARCH_RATE[0] else "moderate" if obs_rate < RESEARCH_RATE[1] else "high"
        states.append({"code": code, "name": geo.name(code), "kind": geo.KINDS.get(code, "unassigned"),
                       "observedOrganizations": s["organizations"], "observations": s["observations"],
                       "count": cnt, "rate": rate, "ratePer100Observations": obs_rate, "class": cls,
                       "byKind": s.get("byKind", {})})
    return {"mode": "research", "available": True, "dataset": dataset, "layer": layer,
            "layerLabel": RESEARCH_LAYERS[layer], "models": versions, "states": states,
            "national": {"distinctRecords": sum(r["count"] for r in states)},
            "computedAt": agg["computedAt"], "stateMapping": agg["stateMapping"],
            "label": "Isolated synthetic research dataset — not operational data and not real pharmaceutical activity.",
            "denominator": "observations", "thresholds": {"per100Observations": RESEARCH_RATE,
                                                          "minimumObservations": RESEARCH_MIN_OBS}}


def _research_aggregate(ds: Path, versions: dict, C, F, R) -> dict:
    import numpy as np
    import pandas as pd

    orgs = pd.read_csv(ds / "organizations.csv")
    mapping = {}
    for raw in sorted(set(orgs["state"].astype(str))):
        mapping[raw] = geo.normalize(raw)
    org_state = {r.org_id: mapping[str(r.state)] for r in orgs.itertuples()}
    out: dict = defaultdict(lambda: {"organizations": 0, "observations": 0, "ml": 0, "scenarios": 0, "rules": 0,
                                     "byKind": {}})
    for o, st in org_state.items():
        out[st]["organizations"] += 1
    for kind in C.KINDS:
        f = pd.read_csv(ds / f"features_{kind}.csv")
        lab = pd.read_csv(ds / f"labels_{kind}.csv").set_index("obs_id")
        flags = np.zeros(len(f), dtype=bool)
        if versions.get(kind):
            _v, pipe, meta = R.load_active(kind)
            cols = meta["features"]
            if all(c in f.columns for c in cols):
                flags = (-pipe.score_samples(f[cols].to_numpy(dtype=float))) >= float(meta["threshold"])
        rules = [bool(F.rule_flags(kind, {k: (None if pd.isna(v) else v) for k, v in row.items()}))
                 for row in f[[c for c in f.columns if c not in ("obs_id", "group", "at")]].to_dict("records")]
        for i, row in enumerate(f[["obs_id", "group"]].itertuples(index=False)):
            st = org_state.get(row.group, geo.UNASSIGNED)
            s = out[st]
            s["observations"] += 1
            bk = s["byKind"].setdefault(kind, {"observations": 0, "ml": 0, "scenarios": 0, "rules": 0})
            bk["observations"] += 1
            if flags[i]:
                s["ml"] += 1
                bk["ml"] += 1
            if int(lab.loc[row.obs_id, "is_anomaly"]):
                s["scenarios"] += 1
                bk["scenarios"] += 1
            if rules[i]:
                s["rules"] += 1
                bk["rules"] += 1
    return {"states": dict(out), "computedAt": now().isoformat(), "stateMapping": mapping}


# ===================================================================== summary (Module A)
def summary(d: dict | None = None) -> dict:
    from . import jobs

    d = d or load()
    alerts, findings, cases = d["alerts"], d["findings"], d["cases"]
    open_alerts = [a for a in alerts if a.get("status") in OPEN_ALERT]
    open_find = [f for f in findings if f.get("reviewStatus", "open") in OPEN_FINDING]
    prio = [c for c in latest_compliance(d).values() if c.get("priorityReview")]
    from .firebase import db as _db

    clar_wait = sum(1 for _ in _db().collection("clarification_requests").where(
        "status", "in", ["requested", "further_information_requested"]).limit(LIMIT).stream())
    discrepancies = [s for s in d["shipments"] if s.get("status") == "partially_received"]
    try:
        job_counts = jobs.counts()
    except Exception:  # noqa: BLE001
        job_counts = None
    cards = [
        ("registeredOrganizations", "Registered organisations", len(d["organizations"]), "/regulator/organizations"),
        ("activeShipments", "Active shipments",
         sum(1 for s in d["shipments"] if s.get("status") in ("assigned", "pickup_pending", "in_transit",
                                                               "awaiting_receipt", "partially_received")),
         "/regulator/transport"),
        ("activeTrucks", "Active simulated trucks", d["journeys_active"], "/regulator/transport"),
        ("openOperationalAlerts", "Open operational alerts",
         sum(1 for a in open_alerts if a.get("category") not in ("ml_anomaly", "graph_flow", "ocr_registry",
                                                                 "compliance_warning")),
         "/regulator/triage?source=alert"),
        ("mlFindings", "Statistical anomaly findings (open)", sum(1 for f in open_find if f.get("kind") == "ml_anomaly"),
         "/regulator/triage?type=ml_anomaly"),
        ("ocrMismatches", "OCR registry mismatches (open)", sum(1 for f in open_find if f.get("kind") == "ocr_registry"),
         "/regulator/triage?type=ocr_registry"),
        ("graphFindings", "Graph findings (open)", sum(1 for f in open_find if f.get("kind") == "graph_flow"),
         "/regulator/triage?type=graph_flow"),
        ("integrityDiscrepancies", "Blockchain integrity discrepancies (open)",
         sum(1 for a in open_alerts if a.get("category") == "blockchain_integrity"),
         "/regulator/triage?type=blockchain_integrity"),
        ("priorityReviewOrganizations", "Organisations needing priority review", len(prio), "/regulator/compliance"),
        ("openCases", "Open investigation cases", sum(1 for c in cases if c.get("status") in CASE_ACTIVE),
         "/regulator/investigations?status=active"),
        ("casesAwaitingResponse", "Clarifications awaiting a response", clar_wait,
         "/regulator/investigations?status=awaiting_clarification"),
        ("resolvedCases", "Resolved / closed cases", sum(1 for c in cases if c.get("status") in ("resolved", "closed")),
         "/regulator/investigations?status=resolved"),
        ("heldCartons", "Cartons on quality hold", len(d["held"]), "/regulator/holds"),
        ("unresolvedDiscrepancies", "Unresolved delivery discrepancies", len(discrepancies),
         "/regulator/triage?type=scan_mismatch"),
    ]
    return {"cards": [{"key": k, "label": lbl, "value": v, "link": link} for k, lbl, v, link in cards],
            "computedAt": now(), "dataLoadedAt": d["loadedAt"], "jobs": job_counts,
            "coverage": {"limitPerCollection": LIMIT,
                         "truncated": [c for c in ("alerts", "findings", "shipments", "compliance", "cases")
                                       if len(d[c]) >= LIMIT]},
            "label": "Academic demo surveillance centre – fictional records; not an official CDSCO system."}


# ===================================================================== state drill-down (Module F)
def state_detail(code: str, period: str = "30d", page: int = 1, size: int = 20, d: dict | None = None) -> dict:
    code = geo.normalize(code) if code != geo.UNASSIGNED else code
    days = PERIODS.get(period, 30)
    d = d or load()
    m = Maps(d)
    orgs = [o for o in d["organizations"] if m.org_state[o["id"]] == code]
    org_ids = {o["id"] for o in orgs}
    comp = latest_compliance(d)
    ships = [s for s in d["shipments"] if code in set(m.ship_states(s["id"]).values())
             and (days is None or _in_period(s.get("dispatchedAt") or s.get("receivedAt"), days))]
    items = []
    for kind, recs, tfield in (("alert", d["alerts"], "raisedAt"), ("finding", d["findings"], "assessedAt")):
        for r in recs:
            if _in_period(r.get(tfield), days) and code in attribute(kind, r, m):
                items.append(triage_item(kind, r, m))
    items.sort(key=lambda x: str(x["raisedAt"]), reverse=True)
    by_cat: dict[str, int] = defaultdict(int)
    for i in items:
        by_cat[i["evidenceType"]] += 1
    cases = [c for c in d["cases"] if code in (c.get("stateCodes") or [])]
    start = max(0, (page - 1) * size)
    return {
        "code": code, "name": geo.name(code), "period": period,
        "organizations": [{"id": o["id"], "name": o.get("name"), "type": o.get("type"), "city": o.get("city"),
                           "compliance": {k: (comp.get(o["id"]) or {}).get(k) for k in
                                          ("overallScore", "band", "reliability", "evidenceCoverage", "priorityReview",
                                           "assessedAt")}} for o in sorted(orgs, key=lambda o: o["id"])],
        "observedShipments": len(ships),
        "shipments": [{"id": s["id"], "status": s.get("status"), "leg": s.get("leg"),
                       "roles": [r for r, st in m.ship_states(s["id"]).items() if st == code]}
                      for s in sorted(ships, key=lambda s: s["id"])][:50],
        "openAlerts": sum(1 for i in items if i["source"] == "alert" and i["triageStatus"] not in
                          ("resolved", "reviewed_no_action")),
        "findingsByCategory": dict(by_cat),
        "complianceDistribution": {b: sum(1 for o in org_ids if (comp.get(o) or {}).get("band") == b)
                                   for b in ("higher_demo_compliance", "needs_attention", "priority_review")}
        | {"not_assessed": sum(1 for o in org_ids if o not in comp),
           "insufficient": sum(1 for o in org_ids if (comp.get(o) or {}).get("reliability") == "insufficient")},
        "priorityReviewOrganizations": sorted(o for o in org_ids if (comp.get(o) or {}).get("priorityReview")),
        "openInvestigations": [{"id": c["id"], "title": c["title"], "status": c["status"], "priority": c["priority"]}
                               for c in cases if c.get("status") in CASE_ACTIVE],
        "recentActivity": {"items": items[start:start + size], "page": page, "size": size, "total": len(items)},
        "heldCartons": sum(1 for p in d["held"] if m.fac_state(p.get("custodianId")) == code),
        "coverage": {"organizations": len(orgs), "withCompliance": sum(1 for o in org_ids if o in comp)},
        "computedAt": now(),
        "privacy": "Aggregated organisation-level records only – no patient, prescription or referral data.",
    }


# ===================================================================== unified triage (Module G)
EVIDENCE_LABELS = {
    "route_deviation": "Route deviation", "delay": "Delivery delay", "storage": "Temperature / humidity excursion",
    "device": "Sensor offline", "scan_mismatch": "Delivery discrepancy", "quality_hold": "Quality hold",
    "blockchain_integrity": "Blockchain integrity discrepancy", "blockchain_infrastructure":
        "Blockchain infrastructure warning (not misconduct)", "ml_anomaly": "Statistical ML anomaly (not proof)",
    "graph_flow": "Graph flow finding", "ocr_registry": "OCR registry mismatch (not proof of forgery)",
    "compliance_warning": "Compliance warning (academic policy, not an official violation)",
    "certificate": "Document / certificate", "pending_dispatch": "Pending dispatch", "expiry": "Expiry",
    "prescription": "Refused dispensing attempt (prescription rule)",
}


def triage_item(source: str, r: dict, m: Maps) -> dict:
    from . import investigations as INV

    etype = r.get("category") if source == "alert" else r.get("kind")
    if source == "alert" and etype == "storage" and "humid" in str(r.get("title", "")).lower():
        label = "Humidity excursion"
    elif source == "alert" and etype == "storage":
        label = "Temperature excursion"
    elif source == "alert" and etype == "scan_mismatch" and "driver" in str(r.get("title", "")).lower():
        label = "Driver-reported problem"
    else:
        label = EVIDENCE_LABELS.get(etype, str(etype).replace("_", " "))
    tri = r.get("triage") or {}
    ddl = INV.deadline(source, r)
    status = INV.triage_status(source, r)
    sid = r.get("shipmentId") or (r.get("entityId") if (r.get("entityType") or "").lower() == "shipment" else None)
    return INV.scrub({"source": source, "id": r["id"], "evidenceType": etype, "evidenceLabel": label,
            "title": r.get("title"), "severity": r.get("severity") or "medium", "triageStatus": status,
            "sourceStatus": r.get("status") if source == "alert" else r.get("reviewStatus"),
            "organizationIds": r.get("organizationIds") or [], "stateCodes": sorted(attribute(source, r, m)),
            "shipmentId": sid, "entityType": r.get("entityType"), "entityId": r.get("entityId"),
            "raisedAt": r.get("raisedAt") if source == "alert" else r.get("assessedAt"),
            "assignee": tri.get("assignee"), "deadlineAt": ddl,
            "overdue": bool(ddl and ddl < now() and status not in ("resolved", "reviewed_no_action")),
            "caseIds": tri.get("caseIds") or [], "refs": (r.get("refs") or [])[:20] + (r.get("packageIds") or [])[:20],
            "aiGenerated": source == "finding" and etype == "ml_anomaly"})


def correlate(items: list[dict]) -> dict[str, str]:
    """Union-find over shared shipment / entity / referenced IDs → correlation group per item."""
    parent: dict[str, str] = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    keyed: dict[str, list[str]] = defaultdict(list)
    for it in items:
        k = f"{it['source']}:{it['id']}"
        find(k)
        keys = {it.get("shipmentId"), it.get("entityId") if it.get("entityType") not in (None, "organization") else None,
                *[x for x in it.get("refs") or [] if isinstance(x, str) and x.startswith(("SHP-", "PKG-", "DOC-",
                                                                                         "ALT-"))]}
        if it["source"] == "alert":
            keys.add(it["id"])
        for key in keys:
            if key:
                keyed[key].append(k)
    for ks in keyed.values():
        for k in ks[1:]:
            union(ks[0], k)
    return {k: find(k) for k in parent}


SEV_RANK = {"high": 0, "medium": 1, "low": 2}


def triage(filters: dict, d: dict | None = None) -> dict:
    d = d or load()
    m = Maps(d)
    items = [triage_item("alert", a, m) for a in d["alerts"]] + [triage_item("finding", f, m) for f in d["findings"]]
    groups = correlate(items)
    members: dict[str, list] = defaultdict(list)
    for it in items:
        g = groups[f"{it['source']}:{it['id']}"]
        it["correlationGroup"] = g
        members[g].append(f"{it['source']}:{it['id']}")
    for it in items:
        it["linkedRecords"] = [x for x in members[it["correlationGroup"]] if x != f"{it['source']}:{it['id']}"]
    q = (filters.get("q") or "").strip().lower()
    days = PERIODS.get(filters.get("period") or "all")

    def keep(it):
        if filters.get("source") and it["source"] != filters["source"]:
            return False
        if filters.get("type") and it["evidenceType"] != filters["type"]:
            return False
        if filters.get("severity") and it["severity"] != filters["severity"]:
            return False
        if filters.get("status"):
            want = filters["status"]
            if want == "active" and it["triageStatus"] in ("resolved", "reviewed_no_action"):
                return False
            if want not in ("active",) and it["triageStatus"] != want:
                return False
        if filters.get("org") and filters["org"].upper() not in it["organizationIds"]:
            return False
        if filters.get("state") and geo.normalize(filters["state"]) not in it["stateCodes"] and \
                filters["state"] != geo.UNASSIGNED:
            return False
        if filters.get("shipment") and (it.get("shipmentId") or "") != filters["shipment"].upper():
            return False
        if filters.get("assignee") and (it.get("assignee") or {}).get("uid") != filters["assignee"]:
            return False
        if filters.get("case") == "linked" and not it["caseIds"]:
            return False
        if filters.get("case") == "unlinked" and it["caseIds"]:
            return False
        if filters.get("overdue") and not it["overdue"]:
            return False
        if days is not None and not _in_period(it["raisedAt"], days):
            return False
        if q and q not in " ".join(str(x) for x in (it["id"], it["title"], it["evidenceLabel"], it.get("shipmentId"),
                                                     " ".join(it["organizationIds"]))).lower():
            return False
        return True

    rows = [it for it in items if keep(it)]
    if filters.get("sort") == "time":
        rows.sort(key=lambda x: str(x["raisedAt"]), reverse=True)
    else:
        rows.sort(key=lambda x: (SEV_RANK.get(x["severity"], 3), -(x["raisedAt"].timestamp() if hasattr(
            x["raisedAt"], "timestamp") else 0)))
    page, size = max(1, int(filters.get("page") or 1)), min(100, max(5, int(filters.get("size") or 25)))
    start = (page - 1) * size
    distinct_groups = len({it["correlationGroup"] for it in rows})
    return {"items": rows[start:start + size], "page": page, "size": size, "total": len(rows),
            "correlatedIncidentGroups": distinct_groups,
            "facets": {"evidenceType": dict(_count(rows, "evidenceType")), "triageStatus": dict(_count(rows,
                                                                                                    "triageStatus")),
                       "severity": dict(_count(rows, "severity"))},
            "computedAt": now()}


def _count(rows, key):
    c: dict = defaultdict(int)
    for r in rows:
        c[r[key]] += 1
    return c


def escalated_queue(d: dict | None = None) -> list[dict]:
    """Module J: Stage 9 findings marked escalated_for_stage10 that have no case yet (nothing opened automatically)."""
    d = d or load()
    m = Maps(d)
    return [triage_item("finding", f, m) for f in d["findings"]
            if f.get("reviewStatus") == "escalated_for_stage10" and not (f.get("triage") or {}).get("caseIds")]


# ===================================================================== CSV helper for reports
def to_csv(rows: list[dict], columns: list[str]) -> str:
    import io

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: (", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in r.items()})
    return buf.getvalue()
