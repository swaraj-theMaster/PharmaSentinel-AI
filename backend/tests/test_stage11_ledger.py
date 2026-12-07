"""Stage 11 – companion PharmaSentinelReconciliation contract on an ISOLATED Anvil chain (never the development Besu
network): a real loss disposition over HTTP creates a CARTON_LOSS_DISPOSITION outbox event; it stays pending while
the companion contract is not deployed (nothing is lost, the original ledger keeps working); after deployment the
same worker anchors it on the companion contract (own sequence, zero fee, real receipt), integrity verification uses
both contracts and confirms original = remaining + dispensed + written off."""

from __future__ import annotations

import pytest

from app.chain import events as E
from app.chain import verify as V
from app.chain.deploy import deploy
from app.chain.ledger import BlockchainLedger
from app.firebase import db
from tests.test_stage8_ledger import Chain, anvil_url, chain, open_events, sim8  # noqa: F401
from tests.test_stage7_api import DIST, REG, confirm, drive_to_arrival, picked_up, scan

pytestmark = pytest.mark.emulator


def _deploy_recon(c: Chain) -> dict:
    path = c.settings.recon_path
    return deploy(c.url, c.admin.key.hex(), c.writer.address, network="anvil-test", expected_chain_id=31337,
                  manifest_path=path, contract_name="PharmaSentinelReconciliation")


def test_loss_disposition_is_anchored_on_the_companion_contract(sim8):
    api, engine, ft, fdb, c = sim8
    (who, sid, jid), = picked_up(api, fdb)
    pkgs = fdb.get("shipments", sid)["packageIds"]
    from app.chain import migration as MIG

    from datetime import timedelta

    from app.clock import DEMO_NOW

    # baseline checkpoints make the fixture cartons verifiable (as in the Stage 8 tests); stamped just before the
    # app's fixed demo clock so that every later business event follows it
    MIG.run(db(), now=DEMO_NOW - timedelta(minutes=1))
    drive_to_arrival(api, engine, ft, who, jid)
    for p in pkgs[:3]:
        scan(api, DIST, sid, f"QR-{p}")
    part = confirm(api, DIST, sid, "lp-1", partial=True).json()
    cid = api.post("/investigations", REG, json={"clientRequestId": "c1", "title": "Lost carton",
                                                 "alertIds": [part["alertId"]]}).json()["case"]["id"]
    w = c.drain()                                    # everything of the original lifecycle is confirmed first
    assert not open_events()
    r = api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d1", "type": "record_permanent_loss", "reason": "Unaccounted for after review (demo).",
        "confirm": True, "shipmentId": sid, "packageIds": [pkgs[3]],
        "clarificationUnavailableReason": "Driver profile is fictional; no contact possible in the demo."})
    assert r.status_code == 201, r.text
    lid = r.json()["decision"]["ledgerEventIds"][0]
    # companion contract NOT deployed yet: the event stays pending with a visible reason; nothing else is blocked
    w = c.worker("w2")
    for _ in range(3):
        w.run_cycle()
    w._release_lease()
    ev = db().collection(E.COLLECTION).document(lid).get().to_dict()
    assert ev["status"] == "pending" and "PharmaSentinelReconciliation" in (ev.get("lastError") or "")
    # deploy the companion ONCE on the same chain; the original contract is untouched
    m = _deploy_recon(c)
    assert m["contract"] == "PharmaSentinelReconciliation" and m["contractAddress"] != c.manifest["contractAddress"]
    assert m["chainId"] == c.manifest["chainId"]
    orig_count = BlockchainLedger(c.settings).event_count()
    fdb.add({E.COLLECTION: [{**ev, "nextAttemptAt": ev["createdAt"]}]})
    c.drain(c.worker("w3"))
    ev = db().collection(E.COLLECTION).document(lid).get().to_dict()
    assert ev["status"] == "confirmed", ev
    assert ev["tx"]["contractAddress"].lower() == m["contractAddress"].lower() and ev["tx"]["contract"] == "reconciliation"
    assert ev["tx"]["feeWei"] == 0 and ev["sequence"] == 1
    rc = c.w3.eth.get_transaction_receipt(ev["tx"]["hash"])
    assert rc["status"] == 1 and rc["to"].lower() == m["contractAddress"].lower()
    recon = BlockchainLedger(c.settings, contract="reconciliation")
    assert recon.event_count() == 1 and recon.get_event(lid)["payloadHash"] == ev["payloadHash"]
    assert BlockchainLedger(c.settings).event_count() == orig_count, "nothing was written to the original contract"
    # verification across both contracts: the written-off carton matches its evidence and conservation holds
    rep = V.Verifier(db(), BlockchainLedger(c.settings), recon).verify("carton", pkgs[3])
    car = rep["cartons"][0]
    assert rep["status"] == "confirmed_matching", ([x for x in car["comparison"] if not x["matches"]],
                                                   car["problems"])
    assert car["conservation"]["writtenOff"] == car["conservation"]["original"] and car["conservation"]["holds"]
    shp = V.Verifier(db(), BlockchainLedger(c.settings), recon).verify("shipment", sid)
    assert shp["status"] == "confirmed_matching", shp
    st = api.get("/ledger/status", REG).json()
    assert st["reconciliation"]["eventCount"] == 1 and st["reconciliation"]["identityOk"] is True
    det = api.get(f"/ledger/events/{lid}", REG).json()
    assert det["check"]["status"] == "confirmed_matching"
    # repeated decision request: same decision, no second event
    again = api.post(f"/investigations/{cid}/decisions", REG, json={
        "clientRequestId": "d1", "type": "record_permanent_loss", "reason": "Unaccounted for after review (demo).",
        "confirm": True, "shipmentId": sid, "packageIds": [pkgs[3]],
        "clarificationUnavailableReason": "Driver profile is fictional; no contact possible in the demo."}).json()
    assert again["decision"]["ledgerEventIds"] == [lid]
    assert len([e for e in fdb.all()[E.COLLECTION] if e["eventType"] == "CARTON_LOSS_DISPOSITION"]) == 1
