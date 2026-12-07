"""Stage 10 integration – real HTTP + isolated TEST emulators (never the development data):
durable assessment jobs (crash window between commit and scheduling, recovery of abandoned jobs, retry / failure,
no duplicates), the investigation lifecycle on a real partial delivery (duplicate-case prevention, reviewer,
clarification to the organisation, privacy, authorised demo hold excluded from FEFO + blockchain outbox event,
release, unresolved-discrepancy custody, later receipt reconciled into the case timeline, resolve / reopen),
triage, surveillance summary / map / drill-down, reports and role checks."""

from __future__ import annotations

import pytest

from app import jobs
from tests.test_api import err
from tests.test_stage7_api import (DIST, PHARM, REG, confirm, drive_to_arrival, picked_up, scan,  # noqa: F401
                                   sim)

pytestmark = pytest.mark.emulator


def _jobs(db):
    return {j["id"]: j for j in db.all().get("assessment_jobs", [])}


def test_durable_jobs_survive_the_crash_window_and_recover(sim):
    api, engine, ft, db = sim
    assert not jobs.running(), "tests drive the worker explicitly (PHARMA_INTEL_AUTOSTART=0)"
    # a failed business transaction leaves no job
    bad = api.post("/orders", DIST, json={"clientRequestId": "j-bad", "sellerOrgId": "ORG-W01",
                                          "items": [{"productId": "PRD-01", "requestedUnits": 750}]})
    assert bad.status_code in (400, 409) and not any(k.startswith("order__") for k in _jobs(db))
    ok = api.post("/orders", DIST, json={"clientRequestId": "j-ok", "sellerOrgId": "ORG-W01",
                                         "items": [{"productId": "PRD-01", "requestedUnits": 600}]})
    assert ok.status_code == 201, ok.text
    oid = ok.json()["order"]["id"]
    # the job was committed WITH the order – no worker ran, nothing was queued in memory ("crash" right after commit)
    j = _jobs(db)[f"order__{oid}"]
    assert j["state"] == "pending" and j["trigger"] == "purchase_request"
    # a delivery receipt writes shipment + graph + compliance jobs in its own transaction
    (who, sid, jid), = picked_up(api, db)
    drive_to_arrival(api, engine, ft, who, jid)
    for p in db.get("shipments", sid)["packageIds"]:
        scan(api, DIST, sid, f"QR-{p}")
    assert confirm(api, DIST, sid, "j-c1").status_code == 200
    ids = _jobs(db)
    assert f"shipment__{sid}" in ids and f"graph__{sid}" in ids
    assert any(k.startswith("compliance__ORG-D01@") for k in ids)
    # "restart": the worker finds and completes every pending job – and analytics never touch stock
    before = {p["id"]: (p["state"], p.get("holdKind")) for p in db.all().get("packages", [])}
    n = jobs.process_due(limit=50)
    assert {p["id"]: (p["state"], p.get("holdKind")) for p in db.all().get("packages", [])} == before,         "no automatic intervention from ML / graph / compliance jobs"
    assert n >= 3
    after = _jobs(db)
    assert after[f"order__{oid}"]["state"] == "completed" and after[f"shipment__{sid}"]["state"] == "completed"
    assert db.where("ml_assessments", "entityId", sid), "the assessment exists"
    count = len(db.all().get("ml_assessments", []))
    assert jobs.process_due(limit=50) == 0                       # nothing due again, nothing duplicated
    assert len(db.all().get("ml_assessments", [])) == count
    # an abandoned job (worker crashed while processing) is claimed again after its lease expired
    from datetime import datetime, timedelta, timezone

    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.add({"assessment_jobs": [{**after[f"order__{oid}"], "state": "processing", "leaseUntil": past}]})
    rec_before = jobs.STATS["recovered"]
    assert jobs.process(f"order__{oid}")["state"] == "completed" and jobs.STATS["recovered"] == rec_before + 1
    # failures back off, stay visible and end as "failed" after MAX_ATTEMPTS
    db.add({"assessment_jobs": [{"id": "shipment__SHP-NOPE", "kind": "shipment", "entityId": "SHP-NOPE",
                                 "trigger": "test", "state": "pending", "attempts": 0, "nextAttemptAt": past,
                                 "requestedAt": past, "createdAt": past}]})
    r1 = jobs.process("shipment__SHP-NOPE")
    assert r1["state"] == "retry" and r1["lastError"] and r1["nextAttemptAt"] > datetime.now(timezone.utc)
    db.add({"assessment_jobs": [{**db.get("assessment_jobs", "shipment__SHP-NOPE"), "attempts": jobs.MAX_ATTEMPTS - 1,
                                 "nextAttemptAt": past}]})
    assert jobs.process("shipment__SHP-NOPE")["state"] == "failed"
    lst = api.get("/assessment-jobs?state=failed", REG).json()
    assert any(x["id"] == "shipment__SHP-NOPE" for x in lst["items"]) and lst["counts"]["failed"] >= 1
    err(api.get("/assessment-jobs", DIST), 403, "forbidden")
    assert api.post("/assessment-jobs/shipment__SHP-NOPE/retry", REG).json()["state"] == "pending"


def test_investigation_lifecycle_clarification_hold_reconciliation_and_privacy(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    pkgs = db.get("shipments", sid)["packageIds"]
    drive_to_arrival(api, engine, ft, who, jid)
    for p in pkgs[:3]:
        scan(api, DIST, sid, f"QR-{p}")
    part = confirm(api, DIST, sid, "i-p1", partial=True).json()
    alert = part["alertId"]
    assert part["missingPackageIds"] == [pkgs[3]]
    # triage sees the alert; organisations cannot use triage
    t = api.get(f"/triage?shipment={sid}", REG).json()
    assert any(i["id"] == alert and i["triageStatus"] == "new" for i in t["items"])
    err(api.get("/triage", DIST), 403, "forbidden")
    # open a case – repeating with another request ID does NOT create a second case
    body = {"title": "Partial delivery review", "summary": "One carton not received", "priority": "high",
            "alertIds": [alert]}
    c1 = api.post("/investigations", REG, json={**body, "clientRequestId": "case-1"})
    assert c1.status_code == 201, c1.text
    case = c1.json()["case"]
    cid = case["id"]
    assert case["status"] == "open" and sid in case["shipmentIds"] and "ORG-D01" in case["organizationIds"]
    again = api.post("/investigations", REG, json={**body, "clientRequestId": "case-2"}).json()
    assert again["existing"] is True and again["case"]["id"] == cid
    assert api.post("/investigations", REG, json={**body, "clientRequestId": "case-1"}).json()["case"]["id"] == cid
    assert len(db.all().get("investigation_cases", [])) == 1
    assert db.get("alerts", alert)["status"] == "investigating"
    err(api.get("/investigations", DIST), 403, "forbidden")
    err(api.get(f"/investigations/{cid}", PHARM), 403, "forbidden")
    detail = api.get(f"/investigations/{cid}", REG).json()
    ob = detail["openCargoObligations"][0]
    assert ob["missingPackageIds"] == [pkgs[3]] and ob["truckStillAssigned"] is True
    assert detail["evidence"][0]["currentStatus"] == "current"
    # reviewer, regulator-only note
    reg_uid = api.get("/regulators", REG).json()["items"][0]["uid"]
    assert api.post(f"/investigations/{cid}/assign", REG, json={"clientRequestId": "as1", "assigneeUid": reg_uid}
                    ).json()["case"]["assignee"]["uid"] == reg_uid
    api.post(f"/investigations/{cid}/notes", REG, json={"clientRequestId": "n1", "text": "Internal: check driver log"})
    # clarification to the receiving organisation
    cl = api.post(f"/investigations/{cid}/clarifications", REG, json={
        "clientRequestId": "cl1", "recipientType": "organization", "recipientId": "ORG-D01",
        "question": "Please explain the carton that was not received.", "refs": [sid], "dueDays": 3})
    assert cl.status_code == 201, cl.text
    clr = cl.json()["clarification"]["id"]
    assert db.get("investigation_cases", cid)["status"] == "awaiting_clarification"
    mine = api.get("/clarifications/mine", DIST).json()
    assert [r["id"] for r in mine["requests"]] == [clr]
    assert "Internal" not in str(mine), "regulator-only notes never reach the organisation"
    assert api.get("/clarifications/mine", PHARM).json()["requests"] == []
    err(api.get(f"/clarifications/{clr}", PHARM), 403, "forbidden")
    err(api.post(f"/clarifications/{clr}/respond", PHARM, json={"clientRequestId": "x", "text": "Not ours at all."}),
        403, "forbidden")
    notes_before = len(db.where("notifications", "recipientUid", "USR-R01"))
    resp = api.post(f"/clarifications/{clr}/respond", DIST,
                    json={"clientRequestId": "r1", "text": "The carton is still on the truck; driver informed."})
    assert resp.status_code == 200 and resp.json()["clarification"]["status"] == "responded"
    assert api.post(f"/clarifications/{clr}/respond", DIST,
                    json={"clientRequestId": "r1", "text": "The carton is still on the truck; driver informed."}
                    ).status_code == 200                                      # retry = same answer
    assert len(db.where("notifications", "recipientUid", "USR-R01")) == notes_before + 1, "no duplicate notification"
    err(api.post(f"/clarifications/{clr}/respond", DIST, json={"clientRequestId": "r2", "text": "Second answer here"}),
        409, "conflict")
    assert api.post(f"/clarifications/{clr}/review", REG, json={"clientRequestId": "rv1", "outcome": "accepted",
                                                                "remarks": "Thank you, accepted."}).status_code == 200
    # authorised demo hold on a received carton: counted but excluded from FEFO; blockchain outbox event
    avail_before = _available(api)
    dec = {"clientRequestId": "d1", "type": "apply_quality_hold", "reason": "Hold pending review of the delivery",
           "packageIds": [pkgs[1]]}
    err(api.post(f"/investigations/{cid}/decisions", REG, json=dec), 400, "confirmation_required")
    d1 = api.post(f"/investigations/{cid}/decisions", REG, json={**dec, "confirm": True})
    assert d1.status_code == 201, d1.text
    p1 = db.get("packages", pkgs[1])
    assert p1["state"] == "held" and p1["holdCaseId"] == cid and d1.json()["decision"]["official"] is False
    # FEFO exclusion: hold an otherwise ELIGIBLE baseline carton of the distributor (linked as evidence first)
    base = next(p for p in db.where("packages", "custodianId", "FAC-D01")
                if p["state"] == "available" and p["id"] not in pkgs and p["remainingUnits"] == p["initialUnits"])
    err(api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d1x", "type": "apply_quality_hold", "reason": "Not part of the case evidence",
        "packageIds": [base["id"]], "confirm": True}), 409, "not_in_case")
    assert api.post(f"/investigations/{cid}/evidence", REG, json={"clientRequestId": "e1", "type": "package",
                                                                  "id": base["id"]}).status_code == 200
    assert api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d1b", "type": "apply_quality_hold", "reason": "Hold stock of the same product (demo)",
        "packageIds": [base["id"]], "confirm": True}).status_code == 201
    assert _available(api) == avail_before - base["remainingUnits"], "held stock is no longer offered (FEFO)"
    assert db.get("packages", base["id"])["state"] == "held"
    ev = [e for e in db.all().get("ledger_events", []) if e["eventType"] == "QUALITY_HOLD_CREATED"
          and e["entityType"] == "CASE" and e["entityId"] == cid and pkgs[1] in e["cartonIds"]]
    assert len(ev) == 1 and ev[0]["status"] == "pending"                    # outbox: stays visibly pending
    assert "reason" not in str(ev[0]["snapshot"]).lower() or "Hold pending" not in str(ev[0]["snapshot"])
    err(api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d2", "type": "apply_quality_hold", "reason": "Missing carton cannot be held",
        "packageIds": [pkgs[3]], "confirm": True}), 422, "not_eligible")      # still with the driver
    # unresolved discrepancy: custody stays with the driver, truck stays assigned, nothing written off
    d3 = api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d3", "type": "record_unresolved_discrepancy", "reason": "Carton not yet delivered",
        "shipmentId": sid, "confirm": True}).json()
    assert d3["decision"]["packageIds"] == [pkgs[3]]
    left = db.get("packages", pkgs[3])
    assert left["custodianType"] == "driver" and db.get("trucks", "TRK-91")["activeShipmentId"] == sid
    # the later valid receipt (existing operation) is reconciled into the case timeline
    scan(api, DIST, sid, f"QR-{pkgs[3]}")
    assert confirm(api, DIST, sid, "i-p2").json()["journeyCompleted"]
    kinds = [e["kind"] for e in db.where("investigation_events", "caseId", cid)]
    assert "reconciliation" in kinds and "clarification_response" in kinds and "decision" in kinds
    # release one hold, keep another; resolving the case never clears a hold
    rel = api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d4", "type": "release_hold", "reason": "Reviewed – release (demo)", "packageIds": [pkgs[1]],
        "confirm": True})
    assert rel.status_code == 201 and db.get("packages", pkgs[1])["state"] == "available"
    api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d5", "type": "apply_quality_hold", "reason": "Second carton kept for review",
        "packageIds": [pkgs[2]], "confirm": True})
    res = api.post(f"/investigations/{cid}/transition", REG, json={
        "clientRequestId": "t1", "status": "resolved", "outcome": "hold_decision_recorded",
        "reason": "Carton reconciled; one carton stays on demo hold."})
    assert res.status_code == 200, res.text
    assert db.get("packages", pkgs[2])["state"] == "held", "resolving the case does not release holds"
    assert db.get("alerts", alert)["status"] == "resolved"
    assert api.post(f"/investigations/{cid}/transition", REG, json={
        "clientRequestId": "t2", "status": "reopened", "reason": "New evidence arrived"}).json()["case"]["status"] == \
        "reopened"
    assert any(a["entityId"] == cid for a in db.all().get("audit_logs", []))
    # the organisation sees the decisions communicated to it, never internal notes
    mine = api.get("/clarifications/mine", DIST).json()
    assert any(d["type"] == "apply_quality_hold" for d in mine["decisions"])
    assert "Internal: check driver log" not in str(mine)


def _available(api) -> int:
    sup = api.get("/suppliers", PHARM).json()
    d01 = next(x for x in sup if x["organization"]["id"] == "ORG-D01")
    return sum(p["availableUnits"] for p in d01["products"])


def test_triage_actions_surveillance_map_state_reports_and_roles(sim):
    api, engine, ft, db = sim
    (who, sid, jid), = picked_up(api, db)
    drive_to_arrival(api, engine, ft, who, jid)
    pkgs = db.get("shipments", sid)["packageIds"]
    for p in pkgs[:2]:
        scan(api, DIST, sid, f"QR-{p}")
    alert = confirm(api, DIST, sid, "s-p1", partial=True).json()["alertId"]
    act = {"source": "alert", "id": alert}
    assert api.post("/triage/action", REG, json={**act, "clientRequestId": "a1", "action": "acknowledge"}
                    ).json()["triageStatus"] == "acknowledged"
    err(api.post("/triage/action", REG, json={**act, "clientRequestId": "a2", "action": "no_action"}), 400,
        "validation_failed")                                                   # a reason is required
    api.post("/triage/action", REG, json={**act, "clientRequestId": "a3", "action": "note", "text": "Called depot"})
    done = api.post("/triage/action", REG, json={**act, "clientRequestId": "a4", "action": "no_action",
                                                 "reason": "Driver confirmed the carton is on board"})
    assert done.json()["triageStatus"] == "reviewed_no_action"
    hist = api.get(f"/triage/alert/{alert}/history", REG).json()["items"]
    assert [h["action"] for h in hist] == ["acknowledge", "note", "no_action"]
    err(api.post("/triage/action", DIST, json={**act, "clientRequestId": "a5", "action": "acknowledge"}), 403,
        "forbidden")
    # surveillance centre
    s = api.get("/surveillance/summary", REG).json()
    keys = {c["key"] for c in s["cards"]}
    assert {"registeredOrganizations", "openCases", "heldCartons", "unresolvedDiscrepancies"} <= keys
    err(api.get("/surveillance/summary", DIST), 403, "forbidden")
    m = api.get("/surveillance/map?layer=transport&period=all", REG).json()
    rows = {r["code"]: r for r in m["states"]}
    assert len(rows) == 37 and rows["KA"]["observedOrganizations"] >= 1 and m["national"]["distinctRecords"] >= 1
    assert rows["AR"]["class"] == "no_records"
    st = api.get("/surveillance/states/KA?period=all", REG).json()
    assert st["name"] == "Karnataka" and any(o["id"] == "ORG-D01" for o in st["organizations"])
    assert "PAT-" not in str(st) and "RX-" not in str(st)
    err(api.get("/surveillance/states/ZZ", REG), 404, "not_found")
    research = api.get("/surveillance/map?mode=research&layer=ml", REG).json()
    assert research["mode"] == "research" and ("available" in research)
    # reports
    csv = api.get("/reports/alerts_findings?format=csv&period=all", REG)
    assert csv.status_code == 200 and "NOT an official CDSCO" in csv.text and "PAT-" not in csv.text
    pdf = api.get("/reports/state_summary?format=pdf", REG)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    err(api.get("/reports/state_summary", DIST), 403, "forbidden")
    err(api.get("/reports/investigation_timeline?format=csv", REG), 400, "validation_failed")
