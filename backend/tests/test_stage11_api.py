"""Stage 11 integration – real HTTP + isolated TEST emulators (never the development data):
permanent-loss reconciliation on real partial deliveries (preconditions, authorisation, conservation, truck release,
multi-truck isolation, FEFO / dispensing / receipt exclusions, idempotency), product catalogue with immutable
specification versions, facility and truck administration, the supply-link workflow (request → counterparty →
regulator, duplicates, invalid pairs, deactivation keeps accepted orders), the synthetic registry (regulator only,
revisions, sample file), compliance policy 1.1 with review classifications, the setup checklist and pending-account
restrictions."""

from __future__ import annotations

import pytest

from tests.test_api import err, sign_up
from tests.test_stage7_api import (DIST, M, PHARM, REG, W, confirm, drive_to_arrival, picked_up, scan,  # noqa: F401
                                   sim)

pytestmark = pytest.mark.emulator


def _partial(api, engine, ft, db, trucks, received=3):
    """Real journey + partial receipt (the last cartons missing) + an investigation case on the alert."""
    who, sid, jid = trucks[0]
    pkgs = db.get("shipments", sid)["packageIds"]
    drive_to_arrival(api, engine, ft, who, jid)
    for p in pkgs[:received]:
        scan(api, DIST, sid, f"QR-{p}")
    part = confirm(api, DIST, sid, "lp-1", partial=True).json()
    case = api.post("/investigations", REG, json={"clientRequestId": "lc-1", "title": "Missing carton review",
                                                  "priority": "high", "alertIds": [part["alertId"]]}).json()["case"]
    return sid, pkgs, part, case


def _loss(api, cid, sid, pids, crid, **kw):
    body = {"clientRequestId": crid, "type": "record_permanent_loss", "reason": kw.pop("reason",
            "Driver and receiver could not account for the carton after review."), "confirm": kw.pop("confirm", True),
            "shipmentId": sid, "packageIds": pids, **kw}
    return api.post(f"/investigations/{cid}/decisions", REG, json=body)


def test_permanent_loss_disposition_rules_conservation_and_truck_release(sim):
    api, engine, ft, db = sim
    trucks = picked_up(api, db, caps=(4, 2), count=6)
    sid, pkgs, part, case = _partial(api, engine, ft, db, trucks)
    cid, missing = case["id"], pkgs[3]
    other_sid = trucks[1][1]
    truck = db.get("shipments", sid)["truckId"]
    assert db.get("trucks", truck)["activeShipmentId"] == sid, "default: the truck stays assigned"
    # preconditions: clarification history or a documented reason
    err(_loss(api, cid, sid, [missing], "l-0"), 409, "clarification_required")
    # only the regulator; confirmation; reason
    r = api.post(f"/investigations/{cid}/decisions", DIST, json={"clientRequestId": "l-x", "type": "record_permanent_loss",
                                                                 "reason": "x" * 12, "confirm": True, "shipmentId": sid,
                                                                 "packageIds": [missing]})
    err(r, 403, "forbidden")
    err(_loss(api, cid, sid, [missing], "l-1", confirm=False), 400, "confirmation_required")
    # wrong case: a case that does not link the shipment
    other_case = api.post("/investigations", REG, json={"clientRequestId": "oc", "title": "Unrelated case",
                                                        "evidence": [{"type": "shipment", "id": other_sid}]}).json()["case"]
    err(_loss(api, other_case["id"], sid, [missing], "l-2", clarificationUnavailableReason="Driver unreachable in demo"),
        400, "validation_failed")
    # received carton / arbitrary carton / unknown carton are refused
    err(_loss(api, cid, sid, [pkgs[0]], "l-3", clarificationUnavailableReason="Driver unreachable in the demo"),
        409, "already_received")
    err(_loss(api, cid, sid, [db.get("shipments", other_sid)["packageIds"][0]], "l-4",
              clarificationUnavailableReason="Driver unreachable in the demo"), 409, "not_outstanding")
    # clarification history makes it possible
    api.post(f"/investigations/{cid}/clarifications", REG, json={
        "clientRequestId": "lcl", "recipientType": "driver", "recipientId": db.get("shipments", sid)["driverId"],
        "question": "Where is the carton that was not delivered?", "refs": [sid], "dueDays": 2})
    before = db.get("packages", missing)
    ok = _loss(api, cid, sid, [missing], "l-5")
    assert ok.status_code == 201, ok.text
    res = ok.json()
    rec = res["reconciliation"]
    assert rec["writtenOffPackageIds"] == [missing] and rec["obligationsLeft"] == [] and rec["truckReleased"] is True
    assert rec["shipmentStatus"] == "received_with_loss" and rec["clarificationBasis"] == "clarification_history"
    # repeated request = same decision, nothing written off twice
    again = _loss(api, cid, sid, [missing], "l-5").json()
    assert again["decision"]["id"] == res["decision"]["id"]
    err(_loss(api, cid, sid, [missing], "l-6"), 409, "already_written_off")
    p = db.get("packages", missing)
    assert p["state"] == "written_off" and p["remainingUnits"] == 0 and p["writtenOffUnits"] == before["remainingUnits"]
    assert p["initialUnits"] == before["initialUnits"], "original quantity never changes"
    assert p["initialUnits"] == p["remainingUnits"] + int(p.get("dispensedUnits") or 0) + p["writtenOffUnits"]
    assert (p["custodianType"], p["custodianId"]) == (before["custodianType"], before["custodianId"]), \
        "last known custody stays visible – a disposition is not a receipt"
    s = db.get("shipments", sid)
    assert s["packageIds"] == pkgs and s["receivedPackageIds"] == pkgs[:3] and s["writtenOffPackageIds"] == [missing]
    for q in pkgs[:3]:
        assert db.get("packages", q)["state"] in ("available", "held") and db.get("packages", q)["remainingUnits"] > 0
    assert db.get("trucks", truck)["activeShipmentId"] is None
    assert db.get("journeys", s["journeyId"])["status"] == "completed"
    # multi-truck isolation: the other truck keeps its job
    other = db.get("shipments", other_sid)
    assert db.get("trucks", other["truckId"])["activeShipmentId"] == other_sid
    assert all(db.get("packages", x)["state"] == "in_transit" for x in other["packageIds"])
    # blockchain evidence: one CARTON_LOSS_DISPOSITION outbox event for the companion contract
    evs = [e for e in db.all().get("ledger_events", []) if e["eventType"] == "CARTON_LOSS_DISPOSITION"]
    assert len(evs) == 1 and evs[0]["contract"] == "reconciliation" and evs[0]["entityId"] == missing
    assert evs[0]["snapshot"]["payload"]["writtenOffUnits"] == p["writtenOffUnits"]
    assert "reason" not in evs[0]["snapshot"]["payload"], "no free text on-chain"
    # closed shipment: no ordinary receipt any more; written-off stock never reserved or dispensed
    err(api.post(f"/deliveries/{sid}/scans", DIST, json={"code": f"QR-{missing}"}), 409, "already_resolved")
    from app import domain as D
    from app.domain import Candidate

    b = db.get("batches", p["batchId"])
    from app.clock import DEMO_NOW

    assert D.exclusion_for(Candidate(package=p, batch=b), now=DEMO_NOW, committed=set()) == "not_available"
    # case timeline + report
    detail = api.get(f"/investigations/{cid}", REG).json()
    assert any(e["kind"] == "decision" and "unaccounted" in e["text"] for e in detail["events"])
    assert detail["openCargoObligations"] == []
    rep = api.get("/reports/inventory_reconciliation", REG).json()
    row = next(x for x in rep["rows"] if x["carton"] == missing)
    assert row["conservationHolds"] is True and row["writtenOffUnits"] == p["writtenOffUnits"]
    err(api.get("/reports/inventory_reconciliation", DIST), 403, "forbidden")


def test_partial_loss_keeps_truck_until_every_obligation_is_resolved(sim):
    api, engine, ft, db = sim
    trucks = picked_up(api, db, caps=(4,), count=4)
    sid, pkgs, part, case = _partial(api, engine, ft, db, trucks, received=2)
    truck = db.get("shipments", sid)["truckId"]
    r = _loss(api, case["id"], sid, [pkgs[2]], "pl-1", clarificationUnavailableReason="Driver could not be reached")
    assert r.status_code == 201, r.text
    assert r.json()["reconciliation"]["obligationsLeft"] == [pkgs[3]]
    assert db.get("trucks", truck)["activeShipmentId"] == sid, "one carton is still owed – the truck stays assigned"
    assert db.get("shipments", sid)["status"] == "partially_received"
    # the remaining carton can still be received normally afterwards
    scan(api, DIST, sid, f"QR-{pkgs[3]}")
    fin = confirm(api, DIST, sid, "pl-2", partial=False)
    assert fin.status_code == 200, fin.text
    assert db.get("packages", pkgs[3])["state"] in ("available", "held")
    assert db.get("packages", pkgs[2])["state"] == "written_off"


def test_product_catalogue_versions_retirement_and_batches(sim):
    api, engine, ft, db = sim
    body = {"clientRequestId": "p1", "productCode": "DEMO-PRD-901", "name": "Demo Analgesic 25 mg tablets",
            "strength": "25 mg", "form": "Tablet", "category": "Analgesic (fictional)", "unitsPerCarton": 50,
            "storageProfileId": "SP-AMB", "shelfLifeDays": 720}
    err(api.post("/catalogue/products", DIST, json=body), 403, "forbidden")
    err(api.post("/catalogue/products", M, json={**body, "clientRequestId": "p0", "unitsPerCarton": 0}), 400,
        "validation_failed")
    c = api.post("/catalogue/products", M, json=body)
    assert c.status_code == 201, c.text
    prod = c.json()["product"]
    pid = prod["id"]
    assert prod["status"] == "draft" and prod["specVersion"] == 1 and prod["manufacturerId"] == "ORG-M01"
    err(api.post("/catalogue/products", M, json={**body, "clientRequestId": "p2"}), 409, "duplicate_product_code")
    batch = {"productId": pid, "batchNumber": "S11-A", "manufacturedOn": "2026-11-01", "expiresOn": "2027-11-01",
             "totalUnits": 100, "cartonUnits": [50, 50]}
    err(api.post("/batches", M, json={**batch, "clientRequestId": "b0"}), 409, "product_not_active")
    assert api.post(f"/catalogue/products/{pid}/status", M, json={"clientRequestId": "s1", "status": "active"}
                    ).json()["product"]["status"] == "active"
    err(api.post("/batches", M, json={**batch, "clientRequestId": "b1", "totalUnits": 120, "cartonUnits": [60, 60]}),
        409, "packaging_mismatch")
    b1 = api.post("/batches", M, json={**batch, "clientRequestId": "b2"})
    assert b1.status_code == 201, b1.text
    bid = b1.json()["batch"]["id"]
    assert db.get("batches", bid)["productSpec"]["specVersion"] == 1
    # new specification: 100 per carton; the old batch keeps 50 and v1
    up = api.patch(f"/catalogue/products/{pid}", M, json={"clientRequestId": "u1", "unitsPerCarton": 100,
                                                          "reason": "New larger carton for future batches"})
    assert up.status_code == 200 and up.json()["product"]["specVersion"] == 2
    assert db.get("batches", bid)["productSpec"]["unitsPerCarton"] == 50
    assert all(p["initialUnits"] == 50 for p in db.where("packages", "batchId", bid))
    b2 = api.post("/batches", M, json={**batch, "clientRequestId": "b3", "batchNumber": "S11-B", "totalUnits": 200,
                                       "cartonUnits": [100, 100]})
    assert b2.status_code == 201 and db.get("batches", b2.json()["batch"]["id"])["productSpec"]["specVersion"] == 2
    detail = api.get(f"/catalogue/products/{pid}", M).json()
    assert [v["version"] for v in detail["versions"]] == [1, 2] and detail["batchCount"] == 2
    err(api.get(f"/catalogue/products/{pid}", DIST), 403, "forbidden")
    # another manufacturer's product can never be edited
    db.add({"products": [{"id": "PRD-77", "manufacturerId": "ORG-M02", "name": "Other maker product", "category": "x",
                          "strength": "1 mg", "form": "Tablet", "shelfLifeDays": 365, "prescriptionRequired": True,
                          "storageProfileId": "SP-AMB", "status": "active", "specVersion": 1, "unitsPerCarton": 10}]})
    err(api.patch("/catalogue/products/PRD-77", M, json={"clientRequestId": "u2", "name": "Taken over",
                                                        "reason": "should fail"}), 403, "forbidden")
    # retire: no new batches, history stays
    err(api.post(f"/catalogue/products/{pid}/status", M, json={"clientRequestId": "s2", "status": "retired"}),
        400, "validation_failed")
    assert api.post(f"/catalogue/products/{pid}/status", M, json={"clientRequestId": "s3", "status": "retired",
                                                                  "reason": "Replaced by a new pack"}
                    ).json()["product"]["status"] == "retired"
    err(api.post("/batches", M, json={**batch, "clientRequestId": "b4", "batchNumber": "S11-C", "totalUnits": 200,
                                      "cartonUnits": [100, 100]}), 409, "product_not_active")
    assert api.get(f"/batches/{bid}", M).status_code == 200


def test_supply_link_workflow_and_deactivation(sim):
    api, engine, ft, db = sim
    err(api.post("/supply-links/requests", M, json={"clientRequestId": "q0", "counterpartyOrgId": "ORG-D01"}),
        409, "invalid_role_pair")
    err(api.post("/supply-links/requests", M, json={"clientRequestId": "q1", "counterpartyOrgId": "ORG-W01"}),
        409, "duplicate_link")
    # an order accepted while the link is active survives its deactivation
    o = api.post("/orders", DIST, json={"clientRequestId": "o1", "sellerOrgId": "ORG-W01",
                                        "items": [{"productId": "PRD-01", "requestedUnits": 100}]})
    assert o.status_code == 201, o.text
    oid = o.json()["order"]["id"]
    assert db.get("orders", oid)["supplyAuthorization"]["linkId"] == "ORG-W01__ORG-D01"
    err(api.post("/supply-links/ORG-W01__ORG-D01/deactivate", PHARM, json={"clientRequestId": "d0",
                                                                           "reason": "Not my link at all"}),
        403, "forbidden")
    d = api.post("/supply-links/ORG-W01__ORG-D01/deactivate", W, json={"clientRequestId": "d1",
                                                                       "reason": "Contract ended (demo)"})
    assert d.status_code == 200 and oid in d.json()["openOrdersKept"]
    assert db.get("orders", oid)["status"] not in ("cancelled", "rejected"), "accepted business is not cancelled"
    new = api.post("/orders", DIST, json={"clientRequestId": "o2", "sellerOrgId": "ORG-W01",
                                          "items": [{"productId": "PRD-01", "requestedUnits": 100}]})
    assert new.status_code >= 400 and new.json()["code"] == "unauthorized_supplier"
    # request again: distributor -> warehouse accepts -> regulator authorises
    rq = api.post("/supply-links/requests", DIST, json={"clientRequestId": "q2", "counterpartyOrgId": "ORG-W01",
                                                        "note": "Please restore"})
    assert rq.status_code == 201, rq.text
    rid = rq.json()["request"]["id"]
    err(api.post("/supply-links/requests", DIST, json={"clientRequestId": "q3", "counterpartyOrgId": "ORG-W01"}),
        409, "duplicate_request")
    err(api.post(f"/supply-links/requests/{rid}/authorize", REG, json={"clientRequestId": "z0", "decision": "authorize",
                                                                       "reason": "Looks fine"}),
        409, "counterparty_agreement_required")
    err(api.post(f"/supply-links/requests/{rid}/respond", DIST, json={"clientRequestId": "r0", "decision": "accept"}),
        403, "forbidden")
    assert api.post(f"/supply-links/requests/{rid}/respond", W, json={"clientRequestId": "r1", "decision": "accept"}
                    ).json()["request"]["status"] == "counterparty_accepted"
    err(api.post(f"/supply-links/requests/{rid}/authorize", W, json={"clientRequestId": "z1", "decision": "authorize",
                                                                     "reason": "self approval"}), 403, "forbidden")
    a = api.post(f"/supply-links/requests/{rid}/authorize", REG, json={"clientRequestId": "z2", "decision": "authorize",
                                                                       "reason": "Both parties agreed (demo)"})
    assert a.status_code == 200, a.text
    link = db.get("supply_links", "ORG-W01__ORG-D01")
    assert link["active"] is True and link["version"] == 2 and len(link["history"]) == 2
    assert link["history"][0]["deactivationReason"] == "Contract ended (demo)"
    assert api.post("/orders", DIST, json={"clientRequestId": "o3", "sellerOrgId": "ORG-W01",
                                           "items": [{"productId": "PRD-01", "requestedUnits": 100}]}).status_code == 201
    ov = api.get("/supply-links", PHARM).json()
    assert all("ORG-P01" in (l["sellerOrgId"], l["buyerOrgId"]) for l in ov["links"])


def test_registry_facility_truck_checklist_and_pending_account(sim):
    api, engine, ft, db = sim
    entry = {"clientRequestId": "g1", "typeCode": "retail_licence", "referenceNumber": "DEMO-RT-LIC-0901",
             "holderName": "New Demo Pharmacy", "holderReference": "ORG-P01",
             "issuingAuthority": "Demo Retail Licensing Cell (fictional)", "issuedAt": "2025-01-01",
             "expiresAt": "2030-01-01"}
    err(api.post("/registry", PHARM, json=entry), 403, "forbidden")
    g = api.post("/registry", REG, json=entry)
    assert g.status_code == 201, g.text
    rid = g.json()["entry"]["id"]
    assert "groundTruth" not in g.text and "expectedOutcome" not in g.text
    err(api.post("/registry", REG, json={**entry, "clientRequestId": "g2"}), 409, "duplicate_reference")
    err(api.post("/registry", REG, json={**entry, "clientRequestId": "g3", "referenceNumber": "REAL-123"}), 400,
        "validation_failed")
    u = api.patch(f"/registry/{rid}", REG, json={"clientRequestId": "g4", "registryStatus": "withdrawn",
                                                "reason": "Demo: licence withdrawn"})
    assert u.status_code == 200 and u.json()["entry"]["revision"] == 2 and len(u.json()["entry"]["history"]) == 2
    pdf = api.get(f"/registry/{rid}/sample-document", REG)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    # facility: own only, canonical state, capacity not below stock
    fac = api.get("/facilities/mine", DIST).json()["items"][0]
    assert len(api.get("/facilities/mine", DIST).json()["states"]) == 36
    err(api.patch(f"/facilities/{fac['id']}", PHARM, json={"clientRequestId": "f0", "city": "Elsewhere"}), 403,
        "forbidden")
    err(api.patch(f"/facilities/{fac['id']}", DIST, json={"clientRequestId": "f1", "stateCode": "Atlantis"}), 400,
        "validation_failed")
    ok = api.patch(f"/facilities/{fac['id']}", DIST, json={"clientRequestId": "f2", "stateCode": "Karnataka",
                                                           "coldStorage": True})
    assert ok.status_code == 200 and ok.json()["facility"]["stateCode"] == "KA"
    # truck: a busy truck cannot change capacity; a free one can; nothing releases it
    (who, sid, jid), = picked_up(api, db)
    err(api.patch("/trucks/me", who, json={"clientRequestId": "t1", "capacityCartons": 1}), 409, "truck_busy")
    free = api.patch("/trucks/me", "driver6@demo.example", json={"clientRequestId": "t2", "vehicleType": "Insulated demo van"})
    assert free.status_code == 200, free.text
    err(api.patch("/trucks/me", M, json={"clientRequestId": "t3", "vehicleType": "Box truck"}), 403, "forbidden")
    # checklist
    cl = api.get("/setup/checklist", M).json()
    assert cl["role"] == "manufacturer" and {i["key"] for i in cl["items"]} >= {"products", "links", "documents"}
    # pending accounts cannot use Stage 11 operations
    tok = sign_up("pending11@example.org")
    from tests.test_api import bearer

    r = api.http.post(api.base + "/users/register", headers=bearer(tok),
                      json={"displayName": "Pending Person", "role": "pharmacy"})
    assert r.status_code == 201, r.text
    p = api.http.get(api.base + "/catalogue/products", headers=bearer(tok))
    assert p.status_code == 403
    q = api.http.post(api.base + "/supply-links/requests", headers=bearer(tok),
                      json={"clientRequestId": "x", "counterpartyOrgId": "ORG-D01"})
    assert q.status_code == 403


def test_compliance_policy_11_classification_history_and_compare(sim):
    api, engine, ft, db = sim
    v10 = api.post("/intel/compliance/ORG-W01/assess?policy=1.0", REG).json()
    assert v10["policyVersion"] == "demo-compliance-1.0"
    err(api.post("/intel/compliance/ORG-W01/assess?policy=1.0", W), 403, "forbidden")
    v11 = api.post("/intel/compliance/ORG-W01/assess", REG).json()
    assert v11["policyVersion"] == "demo-compliance-1.1" and "reviewAdjustments" in v11
    assert v11["differencesFromPrevious"], "explains the difference to the previous 1.1 assessment"
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc) - timedelta(hours=1)

    def alert(aid, sid, title):
        return {"id": aid, "title": title, "category": "storage", "status": "open", "severity": "high",
                "organizationIds": ["ORG-W01"], "driverIds": [], "entityType": "device", "entityId": "DEV-FAC-W01",
                "shipmentId": sid, "raisedAt": now, "stateCode": "MH", "dedupeKey": aid, "description": "test"}

    # facility alerts: ALT-T3 becomes a reviewed false alarm, ALT-T4 is reviewed "no action" (correlation: unit tests)
    db.add({"alerts": [alert("ALT-T1", None, "Facility humidity high (test)"),
                       alert("ALT-T3", None, "Facility temperature spike (test)"),
                       alert("ALT-T4", None, "Facility temperature high (test)")]})
    base = api.post("/intel/compliance/ORG-W01/assess", REG).json()

    def ded_refs(res):
        c = next(x for x in res["components"] if x["component"] == "transport_storage")
        return {r for d in c["deductions"] for r in d["refs"]}

    assert {"ALT-T1", "ALT-T3", "ALT-T4"} <= ded_refs(base)
    err(api.post("/triage/action", REG, json={"clientRequestId": "c0", "source": "alert", "id": "ALT-T3",
                                              "action": "classify", "classification": "normal_explanation",
                                              "reason": "Explained by a demo"}), 400, "validation_failed")
    ok = api.post("/triage/action", REG, json={"clientRequestId": "c1", "source": "alert", "id": "ALT-T3",
                                               "action": "classify", "classification": "false_alarm",
                                               "reason": "Sensor log shows a calibration test (demo)."})
    assert ok.status_code == 200, ok.text
    assert db.get("alerts", "ALT-T3")["status"] == "open", "classification never edits the alert status"
    nr = api.post("/triage/action", REG, json={"clientRequestId": "c2", "source": "alert", "id": "ALT-T4",
                                               "action": "no_action", "reason": "Reviewed – no further action (demo)"})
    assert nr.status_code == 200, nr.text
    err(api.post("/triage/action", REG, json={"clientRequestId": "c3", "source": "alert", "id": "ALT-T1",
                                              "action": "classify", "classification": "duplicate_incident",
                                              "reason": "Same incident"}), 400, "validation_failed")
    again = api.post("/intel/compliance/ORG-W01/assess", REG).json()
    refs = ded_refs(again)
    assert "ALT-T3" not in refs, "a documented false alarm removes its deduction"
    assert "ALT-T4" in refs, "a 'no action' review does not erase a recorded operational event"
    assert any(n["alertId"] == "ALT-T3" and n["action"] == "deduction_removed" for n in again["reviewAdjustments"])
    assert any("ALT-T3" in d for d in again["differencesFromPrevious"]), "the change is explained"
    hist = api.get("/intel/compliance/ORG-W01/history?limit=20", REG).json()["items"]
    assert len([h for h in hist if h["policyVersion"] == "demo-compliance-1.1"]) >= 3
    cmp = api.get("/compliance/ORG-W01/compare", REG).json()
    assert cmp["latest"]["demo-compliance-1.0"]["id"] == v10["id"], "policy 1.0 history preserved"
    assert {h["policyVersion"] for h in cmp["history"]} >= {"demo-compliance-1.0", "demo-compliance-1.1"}
    err(api.get("/compliance/ORG-W01/compare", DIST), 403, "forbidden")
