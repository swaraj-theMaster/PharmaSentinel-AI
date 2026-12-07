"""Explainable academic compliance scoring (Stage 9, Module V) – policy ``demo-compliance-1.0``.

NOT a government assessment. Prototype weights: documents 30 %, inventory & custody 25 %, transportation &
storage 20 %, blockchain integrity 15 %, role-specific transactions 10 %. docs/COMPLIANCE_SCORING_RULES.md
explains every input, period, deduction, cap and the missing-data rules. Summary:

* every component starts at 100 and loses points only for CONFIRMED, listed incidents (with evidence refs);
* component status: not_applicable | insufficient_data | confirmed_compliant | violations_found;
  missing evidence is never counted as 100 – such components are excluded and reported;
* overall = weighted mean of the ASSESSED applicable components (weights re-normalised); evidence coverage =
  assessed weight ÷ applicable weight. coverage ≥ 0.8 → score; 0.6–0.8 → provisional; < 0.6 → no overall score;
* bands: ≥ 80 higher demo compliance, 60–79.99 needs attention, < 60 priority review;
* priority-review flags are SEPARATE from the score: a confirmed blockchain integrity mismatch or an unresolved
  quality hold older than 7 days raises a flag even when the overall score is high;
* each incident is counted in ONE component only (e.g. a storage excursion → transportation & storage; the
  resulting quality hold → a flag, not a second deduction). Nothing is suspended automatically.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

POLICY = "demo-compliance-1.0"
WEIGHTS = {"documents": 30, "inventory_custody": 25, "transport_storage": 20, "blockchain_integrity": 15,
           "role_specific": 10}
LABELS = {"documents": "Document compliance", "inventory_custody": "Inventory & custody",
          "transport_storage": "Transportation & storage", "blockchain_integrity": "Blockchain integrity",
          "role_specific": "Role-specific transactions"}
PERIOD_DAYS = 90


def band(score: float | None) -> str | None:
    if score is None:
        return None
    return "higher_demo_compliance" if score >= 80 else "needs_attention" if score >= 60 else "priority_review"


def _component(name: str, applicable: bool, evidence: int, min_evidence: int, deductions: list[dict],
               notes: list[str], inputs: dict) -> dict:
    if not applicable:
        return {"component": name, "label": LABELS[name], "weight": WEIGHTS[name], "status": "not_applicable",
                "score": None, "evidence": evidence, "deductions": [], "notes": notes, "inputs": inputs}
    if evidence < min_evidence:
        return {"component": name, "label": LABELS[name], "weight": WEIGHTS[name], "status": "insufficient_data",
                "score": None, "evidence": evidence, "deductions": [], "notes": notes +
                [f"Only {evidence} evidence item(s); at least {min_evidence} needed – not scored (never assumed 100)."],
                "inputs": inputs}
    total = sum(d["points"] for d in deductions)
    score = max(0.0, 100.0 - total)
    return {"component": name, "label": LABELS[name], "weight": WEIGHTS[name],
            "status": "violations_found" if deductions else "confirmed_compliant", "score": round(score, 2),
            "evidence": evidence, "deductions": deductions, "notes": notes, "inputs": inputs}


def _capped(items: list[dict], cap: float) -> list[dict]:
    out, used = [], 0.0
    for d in items:
        pts = min(d["points"], max(0.0, cap - used))
        used += pts
        out.append({**d, "points": round(pts, 2), **({"capped": True} if pts < d["points"] else {})})
    return out


def score(facts: dict) -> dict:
    """``facts`` (see collect_facts) → explainable assessment. Pure function – no database access."""
    role = facts["role"]
    now = facts["now"]
    comps = []
    # ---------------------------------------------------------------- 1. documents (per required type)
    req = facts["requiredDocTypes"]
    ded, notes, ev = [], [], 0
    share = 100.0 / max(1, len(req))
    for t in req:
        docs = [d for d in facts["documents"] if d["typeCode"] == t and d.get("current", True)]
        if not docs:
            ded.append({"points": share, "reason": f"Required document '{t}' is missing.", "refs": []})
            ev += 1
            continue
        d = sorted(docs, key=lambda x: x.get("uploadedAt") or now)[-1]
        ev += 1
        if d.get("expiresAt") and d["expiresAt"] < now:
            ded.append({"points": share, "reason": f"{d['id']} ({t}) expired on {d['expiresAt'].date()}.",
                        "refs": [d["id"]]})
        elif d.get("status") == "rejected":
            ded.append({"points": share, "reason": f"{d['id']} ({t}) was rejected in review.", "refs": [d["id"]]})
        elif d.get("ocrOutcome") in ("registry_mismatch", "unknown_reference"):
            ded.append({"points": round(share * 0.4, 2), "reason": f"{d['id']} ({t}): OCR assessment "
                        f"'{d['ocrOutcome']}' against the synthetic registry – review needed.", "refs": [d["id"]]})
        elif d.get("ocrOutcome") is None:
            notes.append(f"{d['id']} ({t}): no OCR assessment yet – judged on its review status only.")
    comps.append(_component("documents", bool(req), ev, 1, ded, notes, {"requiredTypes": req}))
    # ---------------------------------------------------------------- 2. inventory & custody
    held = facts["cartonsHeld"]
    ded, notes = [], []
    for c in facts["conservationFailures"]:
        ded.append({"points": 25, "reason": f"{c}: original units ≠ remaining + dispensed.", "refs": [c]})
    for a in facts["integrityAlertsOpen"]:
        ded.append({"points": 50, "reason": f"Blockchain-backed state mismatch on {a['entityId']} ({a['id']}).",
                    "refs": [a["id"], a["entityId"]]})
    ev = len(held) + facts["receiptsInPeriod"]
    comps.append(_component("inventory_custody", role != "regulator", ev, 1, _capped(ded, 100), notes,
                            {"cartonsHeld": len(held), "receiptsInPeriod": facts["receiptsInPeriod"]}))
    # ---------------------------------------------------------------- 3. transportation & storage
    ded, notes = [], []
    for a in facts["storageAlerts"]:
        ded.append({"points": 15, "reason": f"{a['title']} ({a['id']}) – {a.get('where', '')}".strip(" –"),
                    "refs": [a["id"]]})
    for a in facts["delayAlerts"]:
        ded.append({"points": 5, "reason": f"Delivery delay on a shipment this organisation sent ({a['id']}).",
                    "refs": [a["id"]]})
    for a in facts["deviceAlerts"]:
        ded.append({"points": 5, "reason": f"Sensor not reporting ({a['id']}).", "refs": [a["id"]]})
    notes.append("Route deviations are attributed to the driver, not to the organisation (no deduction).")
    ev = facts["journeysAsSender"] + facts["facilitySensors"]
    comps.append(_component("transport_storage", role in ("warehouse", "distributor", "pharmacy", "manufacturer") and
                            (ev > 0 or facts["journeysAsReceiver"] > 0), ev, 1,
                            _capped(ded, 100), notes, {"journeysAsSender": facts["journeysAsSender"],
                                                       "journeysAsReceiver": facts["journeysAsReceiver"],
                                                       "facilitySensors": facts["facilitySensors"]}))
    # ---------------------------------------------------------------- 4. blockchain integrity
    led = facts["ledger"]
    ded, notes = [], []
    if led["failed"]:
        ded.append({"points": 20 * led["failed"], "reason": f"{led['failed']} evidence event(s) the contract refused.",
                    "refs": led.get("failedRefs", [])})
    if led["mismatch"]:
        ded.append({"points": 50, "reason": f"{led['mismatch']} event(s) with a different hash on the blockchain.",
                    "refs": led.get("mismatchRefs", [])})
    if led["pendingOld"]:
        notes.append(f"{led['pendingOld']} event(s) pending for more than an hour – infrastructure, not tampering "
                     "(no deduction).")
    if led.get("verification"):
        v = led["verification"]
        notes.append(f"Cached integrity verification {v['status']} at {v['checkedAt']} ({v['cartons']} cartons).")
    else:
        notes.append("No cached integrity verification covering this organisation – event statuses only.")
    comps.append(_component("blockchain_integrity", True, led["confirmed"] + led["failed"] + led["mismatch"], 1,
                            _capped(ded, 100), notes, {k: led[k] for k in ("confirmed", "pending", "failed", "mismatch")}))
    # ---------------------------------------------------------------- 5. role-specific
    ded, notes = [], []
    rs = facts["roleSpecific"]
    if role == "pharmacy":
        for a in rs.get("blockedDispensing", []):
            ded.append({"points": 10, "reason": f"Dispensing attempt refused by the prescription rules ({a}).",
                        "refs": [a]})
        ev = rs.get("dispensings", 0) + len(rs.get("blockedDispensing", []))
        notes.append("Evidence: dispensing transactions in the period.")
    elif role in ("manufacturer", "warehouse", "distributor"):
        for f in rs.get("graphFindings", []):
            ded.append({"points": 30, "reason": f"Graph finding '{f['kind']}' as sender: {f['text']}",
                        "refs": f.get("refs", [])})
        for s in rs.get("lateReceipts", []):
            ded.append({"points": 5, "reason": f"Arrived shipment {s} not received within 3 days.", "refs": [s]})
        ev = rs.get("outgoing", 0) + rs.get("incoming", 0)
        notes.append("Evidence: shipments sent and received in the period.")
    else:
        ev = 0
    comps.append(_component("role_specific", role != "regulator", ev, 1, _capped(ded, 100), notes,
                            {k: (len(v) if isinstance(v, list) else v) for k, v in rs.items()}))
    # ---------------------------------------------------------------- aggregate
    applicable = [c for c in comps if c["status"] != "not_applicable"]
    assessed = [c for c in applicable if c["score"] is not None]
    w_app = sum(c["weight"] for c in applicable)
    w_ass = sum(c["weight"] for c in assessed)
    coverage = round(w_ass / w_app, 3) if w_app else 0.0
    overall = round(sum(c["score"] * c["weight"] for c in assessed) / w_ass, 2) if w_ass else None
    reliability = "reliable" if coverage >= 0.8 else "provisional" if coverage >= 0.6 else "insufficient"
    if reliability == "insufficient":
        overall = None
    flags = []
    if facts["integrityAlertsOpen"] or led["mismatch"]:
        flags.append({"flag": "confirmed_integrity_mismatch", "text": "A blockchain-backed integrity mismatch is open "
                      "– priority review regardless of the overall score.",
                      "refs": [a["id"] for a in facts["integrityAlertsOpen"]]})
    old_holds = [h for h in facts["qualityHolds"] if h["heldAt"] and h["heldAt"] < now - timedelta(days=7)]
    if old_holds:
        flags.append({"flag": "unresolved_quality_hold", "text": f"{len(old_holds)} carton(s) on quality hold for more "
                      "than 7 days without a decision.", "refs": [h["id"] for h in old_holds]})
    for c in comps:
        c["weightUsed"] = round(c["weight"] / w_ass * 100, 2) if c["score"] is not None and w_ass else 0.0
    return {"policyVersion": POLICY, "organizationId": facts["orgId"], "role": role, "assessedAt": now,
            "periodDays": PERIOD_DAYS, "components": comps, "overallScore": overall, "band": band(overall),
            "reliability": reliability, "evidenceCoverage": coverage, "priorityFlags": flags,
            "priorityReview": bool(flags) or band(overall) == "priority_review",
            "weightsNote": "Weights of not-applicable or insufficient components are redistributed proportionally "
                           "over the assessed components (weightUsed).",
            "disclaimer": "Academic prototype policy with illustrative weights – not real government criteria. "
                          "A low score never suspends an account automatically."}


# ============================================================================ facts from Firestore (bounded)
def collect_facts(db, org_id: str, now: datetime | None = None) -> dict:
    from google.cloud.firestore_v1.base_query import FieldFilter

    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=PERIOD_DAYS)
    org = db.collection("organizations").document(org_id).get().to_dict() or {}
    role = org.get("type")
    from app.documents import required_types

    req = required_types(role) if role else []
    docs = []
    ocr = {}
    for s in db.collection("ocr_assessments").where(filter=FieldFilter("ownerId", "==", org_id)).stream():
        x = s.to_dict()
        if x.get("state") == "completed":
            prev = ocr.get(x["documentId"])
            if prev is None or x["completedAt"] > prev["completedAt"]:
                ocr[x["documentId"]] = x
    for s in db.collection("documents").where(filter=FieldFilter("ownerId", "==", org_id)).stream():
        d = s.to_dict()
        docs.append({"id": s.id, "typeCode": d.get("typeCode"), "status": d.get("status"),
                     "expiresAt": d.get("expiresAt"), "uploadedAt": d.get("uploadedAt") or d.get("createdAt"),
                     "current": not d.get("replacedByDocumentId"),
                     "ocrOutcome": (ocr.get(s.id) or {}).get("assessment", {}).get("outcome")})
    fac = [s.id for s in db.collection("facilities").where(filter=FieldFilter("organizationId", "==", org_id)).stream()]
    pk = [s.to_dict() | {"id": s.id} for s in db.collection("packages").where(filter=FieldFilter("ownerOrgId", "==", org_id))
          .stream()]
    held = [p for p in pk if p.get("custodianType") == "facility" and p.get("custodianId") in fac]
    cons = [p["id"] for p in pk if p.get("dispensedUnits") is not None and
            int(p["initialUnits"]) != int(p["remainingUnits"]) + int(p["dispensedUnits"])
            + int(p.get("writtenOffUnits") or 0)]          # Stage 11: original = remaining + dispensed + written off
    written_off = [p["id"] for p in pk if p.get("state") == "written_off"]
    alerts = [s.to_dict() for s in db.collection("alerts").where(filter=FieldFilter("organizationIds", "array_contains",
                                                                                   org_id)).stream()]
    recent = [a for a in alerts if a.get("raisedAt") and a["raisedAt"] >= since]
    ship_in = [s.to_dict() | {"id": s.id} for s in db.collection("shipments")
               .where(filter=FieldFilter("destinationFacilityId", "in", fac or ["-"])).stream()]
    ship_out = [s.to_dict() | {"id": s.id} for s in db.collection("shipments")
                .where(filter=FieldFilter("sourceFacilityId", "in", fac or ["-"])).stream()]
    out_ids = {s["id"] for s in ship_out}
    jr_out = [s for s in ship_out if s.get("journeyId")]
    devices = [s for s in db.collection("iot_devices").where(filter=FieldFilter("facilityId", "in", fac or ["-"])).stream()]
    storage = [a for a in recent if a.get("category") == "storage" and
               (a.get("shipmentId") in out_ids or a.get("entityId", "").startswith("DEV-FAC") or
                a.get("shipmentId") is None)]
    led = {"confirmed": 0, "pending": 0, "failed": 0, "mismatch": 0, "pendingOld": 0, "failedRefs": [],
           "mismatchRefs": []}
    for s in db.collection("ledger_events").where(filter=FieldFilter("organizationIds", "array_contains", org_id)) \
            .select(["status", "createdAt", "eventKey"]).stream():
        x = s.to_dict()
        st = x.get("status")
        if st == "confirmed":
            led["confirmed"] += 1
        elif st in ("pending", "submitted", "retry_required"):
            led["pending"] += 1
            if x.get("createdAt") and x["createdAt"] < now - timedelta(hours=1):
                led["pendingOld"] += 1
        elif st == "failed":
            led["failed"] += 1
            led["failedRefs"].append(x.get("eventKey"))
        elif st == "integrity_mismatch":
            led["mismatch"] += 1
            led["mismatchRefs"].append(x.get("eventKey"))
    snap = db.collection("analytics_snapshots").document("integrity").get()
    if snap.exists:
        v = snap.to_dict()
        led["verification"] = {"status": v.get("status"), "checkedAt": v.get("checkedAt"), "cartons": v.get("cartonCount")}
    integrity_open = [a | {"id": a["id"]} for a in alerts if a.get("category") == "blockchain_integrity" and
                      a.get("status") in ("open", "acknowledged", "investigating", "reopened")]
    holds = [{"id": p["id"], "heldAt": p.get("heldAt")} for p in held if p.get("state") == "held"]
    rs: dict = {}
    if role == "pharmacy":
        rs["dispensings"] = sum(1 for s in db.collection("dispensing").where(
            filter=FieldFilter("pharmacyOrgId", "==", org_id)).select(["dispensedAt"]).stream()
            if (s.to_dict().get("dispensedAt") or now) >= since)
        rs["blockedDispensing"] = [a["id"] for a in recent if a.get("category") == "prescription"]
    else:
        g = db.collection("analytics_snapshots").document("graph").get()
        gf = (g.to_dict() or {}).get("findings", []) if g.exists else []
        rs["graphFindings"] = [f for f in gf if f["nodes"] and f["nodes"][0] == org_id]
        rs["outgoing"] = len(ship_out)
        rs["incoming"] = len(ship_in)
        rs["lateReceipts"] = [s["id"] for s in ship_in if s.get("status") == "awaiting_receipt" and s.get("arrivedAt")
                              and s["arrivedAt"] < now - timedelta(days=3)]
    return {"orgId": org_id, "role": role, "now": now, "requiredDocTypes": req, "documents": docs,
            "cartonsHeld": [p["id"] for p in held], "conservationFailures": cons,
            "integrityAlertsOpen": [{"id": a["id"], "entityId": a.get("entityId")} for a in integrity_open],
            "receiptsInPeriod": sum(1 for s in ship_in if s.get("receivedAt") and s["receivedAt"] >= since),
            "storageAlerts": [{"id": a["id"], "title": a.get("title"), "where": a.get("shipmentId") or a.get("entityId"),
                               **_review_facts(a)} for a in storage],
            "delayAlerts": [{"id": a["id"], **_review_facts(a)} for a in recent if a.get("category") == "delay" and
                            a.get("shipmentId") in out_ids],
            "deviceAlerts": [{"id": a["id"], **_review_facts(a)} for a in recent if a.get("category") == "device"],
            "writtenOffCartons": written_off,
            "journeysAsSender": len(jr_out), "journeysAsReceiver": sum(1 for s in ship_in if s.get("journeyId")),
            "facilitySensors": len(devices), "ledger": led, "qualityHolds": holds, "roleSpecific": rs}



# ============================================================================ Stage 11: policy demo-compliance-1.1
POLICY_11 = "demo-compliance-1.1"
POLICIES = (POLICY, POLICY_11)
# Review classifications recorded by the regulator in triage (audited). Only the classifications marked
# "removes" change a deduction in policy 1.1 – every other review outcome (including "reviewed – no action")
# leaves the recorded operational evidence and its deduction in place. docs/COMPLIANCE_POLICY_1_1.md.
CLASSIFICATIONS = {
    "confirmed_evidence": {"label": "Confirmed evidence", "removes": False},
    "false_alarm": {"label": "False alarm established after review", "removes": True},
    "duplicate_incident": {"label": "Duplicate of another counted incident", "removes": True},
    "normal_explanation": {"label": "Reviewed statistical anomaly with a normal explanation", "removes": False},
    "confirmed_violation_corrected": {"label": "Confirmed violation – corrective action recorded", "removes": False},
    "infrastructure_interruption": {"label": "Infrastructure interruption (not the organisation's conduct)",
                                    "removes": True},
    "insufficient_evidence": {"label": "Insufficient evidence to decide", "removes": False},
}
# infrastructure interruption only removes deductions of alerts that measure infrastructure (sensor not reporting)
INFRA_FACT_KEYS = {"deviceAlerts"}


def _review_facts(a: dict) -> dict:
    """Classification + correlation key of an alert (facts only; policy 1.0 ignores both)."""
    c = (a.get("triage") or {}).get("classification") or {}
    return {"classification": c.get("value"), "classificationReason": c.get("reason"),
            "duplicateOf": c.get("duplicateOf"), "category": a.get("category"),
            "correlationKey": f"{a.get('category')}:{a.get('shipmentId')}" if a.get("shipmentId") else None,
            "reviewStatus": a.get("status")}


def adjust_facts_v11(facts: dict) -> tuple[dict, list[dict]]:
    """Policy 1.1 adjustments of the alert evidence. Returns (facts for the 1.0 scoring rules, explanation list).
    1. correlated alerts (same category + same shipment) are ONE incident: counted once, the others listed;
    2. a reviewed false alarm / confirmed duplicate (of an alert that is still counted) / infrastructure
       interruption (sensor alerts only) removes that deduction; the alert itself and its history stay unchanged;
    3. anything else – unreviewed, confirmed, "no action", corrected, insufficient evidence – keeps its deduction."""
    adj = dict(facts)
    notes: list[dict] = []
    for key in ("storageAlerts", "delayAlerts", "deviceAlerts"):
        kept, seen = [], {}
        for a in sorted(facts.get(key) or [], key=lambda x: x["id"]):
            cls = a.get("classification")
            rule = CLASSIFICATIONS.get(cls or "", {})
            if cls == "false_alarm" or (cls == "infrastructure_interruption" and key in INFRA_FACT_KEYS):
                notes.append({"alertId": a["id"], "action": "deduction_removed", "classification": cls,
                              "label": rule.get("label"), "reason": a.get("classificationReason")})
                continue
            if cls == "infrastructure_interruption" and key not in INFRA_FACT_KEYS:
                notes.append({"alertId": a["id"], "action": "kept", "classification": cls,
                              "label": "Infrastructure classification does not apply to this evidence type – "
                                       "deduction kept."})
            ck = a.get("correlationKey")
            if ck and ck in seen:
                notes.append({"alertId": a["id"], "action": "correlated_duplicate", "countedAs": seen[ck],
                              "label": f"Same incident as {seen[ck]} (same category and shipment) – counted once."})
                continue
            if cls == "duplicate_incident":
                target = a.get("duplicateOf")
                if target and any(x["id"] == target for x in kept):
                    notes.append({"alertId": a["id"], "action": "deduction_removed", "classification": cls,
                                  "label": rule.get("label"), "countedAs": target,
                                  "reason": a.get("classificationReason")})
                    continue
                notes.append({"alertId": a["id"], "action": "kept", "classification": cls,
                              "label": "Marked duplicate, but the original is not counted here – deduction kept."})
            elif cls and not rule.get("removes"):
                notes.append({"alertId": a["id"], "action": "kept", "classification": cls, "label": rule.get("label"),
                              "reason": a.get("classificationReason")})
            elif not cls and a.get("reviewStatus") == "resolved":
                notes.append({"alertId": a["id"], "action": "kept", "classification": None,
                              "label": "Resolved without a review classification – the recorded event still counts."})
            if ck:
                seen[ck] = a["id"]
            kept.append(a)
        adj[key] = kept
    return adj, notes


def score_v11(facts: dict) -> dict:
    """Policy 1.1 = the unchanged 1.0 component rules, weights, evidence thresholds and flags, applied to the
    review-adjusted evidence. Written-off cartons stay visible (inventory note) and are never a conservation
    failure."""
    adj, notes = adjust_facts_v11(facts)
    res = score(adj)
    res["policyVersion"] = POLICY_11
    res["reviewAdjustments"] = notes
    for c in res["components"]:
        if c["component"] == "transport_storage" and notes:
            c["notes"] = list(c["notes"]) + [f"{len([n for n in notes if n['action'] != 'kept'])} alert(s) adjusted "
                                             "by documented review classifications or correlation (see "
                                             "reviewAdjustments)."]
        if c["component"] == "inventory_custody" and facts.get("writtenOffCartons"):
            c["notes"] = list(c["notes"]) + [f"{len(facts['writtenOffCartons'])} carton(s) with an authorised loss "
                                             "disposition – listed, never counted as conservation failures."]
            c["inputs"] = {**c["inputs"], "writtenOffCartons": len(facts["writtenOffCartons"])}
    res["weightsNote"] = res.get("weightsNote", "") + " Policy 1.1 keeps the 1.0 weights."
    return res


def score_policy(facts: dict, policy: str) -> dict:
    if policy == POLICY_11:
        return score_v11(facts)
    if policy == POLICY:
        return score(facts)
    raise ValueError(f"unknown compliance policy {policy}")


def compare(previous: dict | None, current: dict) -> list[str]:
    """Plain-language reasons why ``current`` differs from ``previous`` (same organisation)."""
    if previous is None:
        return ["First assessment of this organisation with this policy."]
    out = []
    if previous.get("policyVersion") != current.get("policyVersion"):
        out.append(f"Different policy: {previous.get('policyVersion')} → {current.get('policyVersion')}.")
    pc = {c["component"]: c for c in previous.get("components") or []}
    for c in current.get("components") or []:
        p = pc.get(c["component"])
        if p is None:
            continue
        if p.get("score") != c.get("score") or p.get("status") != c.get("status"):
            before = {r for d in p.get("deductions") or [] for r in d.get("refs") or []}
            after = {r for d in c.get("deductions") or [] for r in d.get("refs") or []}
            added, removed = sorted(after - before), sorted(before - after)
            txt = f"{c['label']}: {p.get('score')} → {c.get('score')}"
            if added:
                txt += f"; new evidence {', '.join(added[:6])}"
            if removed:
                txt += f"; no longer deducted {', '.join(removed[:6])}"
            out.append(txt + ".")
    if previous.get("overallScore") != current.get("overallScore"):
        out.append(f"Overall {previous.get('overallScore')} → {current.get('overallScore')}.")
    if [f["flag"] for f in previous.get("priorityFlags") or []] != [f["flag"] for f in current.get("priorityFlags")
                                                                    or []]:
        out.append("Priority-review flags changed: " + (", ".join(f["flag"] for f in current.get("priorityFlags") or [])
                                                         or "none") + ".")
    return out or ["No change in components, score or flags."]
