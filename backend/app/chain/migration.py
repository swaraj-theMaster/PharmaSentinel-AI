"""Historical migration of Stage 1–7 records into the ledger outbox (Stage 8, Module J).

Additive, repeat-safe and non-destructive: business records are only READ; new
``ledger_events`` documents get deterministic IDs, so running the migration again
creates nothing new (an existing event with a different hash is reported, never
overwritten).

Honest categories (``origin``):

* ``retrospective`` – a historical operation whose details are fully stored in the
  records (batch creation, carton registration, dispatch, receipts grouped by their
  stored receipt time, pickups, arrivals, quality holds/decisions, dispensing). The
  ORIGINAL operation time is preserved; the anchoring time is the block time.
  These events are labelled "retrospectively anchored" everywhere and are used for the
  lifecycle timeline only.
* ``baseline`` – one *current-state checkpoint* per carton (owner, custody, units, hold)
  at migration time. Integrity verification of historical cartons starts from it.
* records with **insufficient evidence** (no stored operation time, e.g. the Stage 1
  seed records) get no invented event; they are listed in the migration report.

Native Stage 8 events are the ones written by business operations after the upgrade.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from google.cloud import firestore

from . import events as E

MIGRATION_DOC = ("system", "ledger_migration")
MIGRATION_VERSION = "stage8-ledger-migration-v1"
EVIDENCE = "reconstructed from stored Stage 1-7 records (retrospective, not a live Stage 8 event)"


def _t(v):
    return v if isinstance(v, datetime) else None


def _carton(p: dict, units=None) -> dict:
    return {"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}", "batchId": p["batchId"],
            "units": int(p["initialUnits"] if units is None else units)}


def plan(data: dict[str, dict[str, dict]], now: datetime) -> tuple[list[dict], dict]:
    """Builds every migration event from a read-only snapshot. Pure function (tested)."""
    pk, bt, sh, jr = data["packages"], data["batches"], data["shipments"], data["journeys"]
    fac, orgs = data["facilities"], data["organizations"]
    items = data["shipment_items"]
    report = {"retrospective": defaultdict(int), "baseline": 0, "insufficient": []}
    staged: list[tuple[datetime, dict]] = []

    def org_of_fac(fid):
        return (fac.get(fid) or {}).get("organizationId")

    def mfr(pkgs):
        return sorted({(bt.get(p["batchId"]) or {}).get("manufacturerId") for p in pkgs} - {None})

    def add(event_type, key, t, payload, entity_type, entity_id, pkgs, org_ids, driver_ids=(), extra_refs=()):
        refs = set(extra_refs)
        for p in pkgs:
            refs.update({p["id"], p.get("qrId") or f"QR-{p['id']}", p["batchId"]})
        staged.append((t, dict(event_type=event_type, event_key=f"RETRO|{key}", operation_time=t,
                                payload={**payload, "evidenceBasis": EVIDENCE}, entity_type=entity_type,
                                entity_id=entity_id, refs=refs, org_ids=[o for o in org_ids if o],
                                driver_ids=driver_ids, origin="retrospective",
                                carton_ids=[p["id"] for p in pkgs])))
        report["retrospective"][event_type] += 1

    by_batch = defaultdict(list)
    for p in pk.values():
        by_batch[p["batchId"]].append(p)

    # 1–2 batches + carton registration
    for bid, b in sorted(bt.items()):
        cartons = sorted(by_batch.get(bid, []), key=lambda p: p["id"])
        t = _t(b.get("createdAt"))
        if t is None or not cartons:
            report["insufficient"].append(f"{bid}: no stored creation time (seed record) – covered by the baseline only")
            continue
        plant = next((f["id"] for f in sorted(fac.values(), key=lambda f: f["id"])
                      if f.get("organizationId") == b["manufacturerId"]), None)
        add("BATCH_CREATED", f"BATCH_CREATED|{bid}", t,
            {"batchId": bid, "batchNumber": b["batchNumber"], "productId": b["productId"],
             "manufacturerOrgId": b["manufacturerId"], "plantFacilityId": plant,
             "manufacturedOn": b.get("manufacturedAt"), "expiresOn": b.get("expiresAt"),
             "totalUnits": int(b["totalUnits"]), "cartonCount": len(cartons)},
            "BATCH", bid, [], [b["manufacturerId"]], extra_refs=[bid, b["batchNumber"]])
        add("CARTONS_REGISTERED", f"CARTONS_REGISTERED|{bid}", t,
            {"batchId": bid, "manufacturerOrgId": b["manufacturerId"],
             "cartons": [{"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}",
                          "initialUnits": int(p["initialUnits"]), "ownerOrgId": b["manufacturerId"],
                          "custodianType": "facility", "custodianId": plant} for p in cartons],
             "cartonCount": len(cartons), "totalUnits": sum(int(p["initialUnits"]) for p in cartons)},
            "BATCH", bid, cartons, [b["manufacturerId"]], extra_refs=[bid])

    # 3–9 shipments, receipts, pickups, arrivals
    for sid, s in sorted(sh.items()):
        pkgs = [pk[i] for i in sorted(s.get("packageIds") or []) if i in pk]
        if not pkgs:
            continue
        src, dst = s.get("sourceFacilityId"), s.get("destinationFacilityId")
        so, do = org_of_fac(src), org_of_fac(dst)
        orgs_ = sorted({so, do, *mfr(pkgs)} - {None})
        if s["leg"] == "manufacturer_to_warehouse":
            t = _t(s.get("dispatchedAt"))
            if t is None:
                report["insufficient"].append(f"{sid}: no dispatch time")
            else:
                add("DISPATCH_TO_WAREHOUSE", f"DISPATCH_TO_WAREHOUSE|{sid}", t,
                    {"shipmentId": sid, "leg": s["leg"], "senderOrgId": so, "receiverOrgId": do,
                     "sourceFacilityId": src, "destinationFacilityId": dst, "cartons": [_carton(p) for p in pkgs],
                     "cartonCount": len(pkgs), "ownerAfter": so, "custodyAfter": {"type": "shipment", "id": sid}},
                    "SHIPMENT", sid, pkgs, orgs_, extra_refs=[sid])
        j = next((x for x in jr.values() if x.get("shipmentId") == sid), None)
        if j is not None and _t(j.get("pickedUpAt")):
            etype = "SECOND_LEG_PICKUP" if s["leg"] == "distributor_to_pharmacy" else "DRIVER_PICKUP"
            add(etype, f"{etype}|{sid}", j["pickedUpAt"],
                {"shipmentId": sid, "journeyId": j["id"], "leg": s["leg"], "driverId": j.get("driverId"),
                 "truckId": j.get("truckId"), "sourceFacilityId": src, "destinationFacilityId": dst,
                 "cartons": [_carton(p) for p in pkgs], "cartonCount": len(pkgs), "ownerAfter": so,
                 "custodyAfter": {"type": "driver", "id": j.get("driverId")}},
                "SHIPMENT", sid, pkgs, orgs_, [j.get("driverId")], extra_refs=[sid, j["id"]])
        if j is not None and _t(j.get("arrivedAt")):
            add("ARRIVAL", f"ARRIVAL|{j['id']}", j["arrivedAt"],
                {"journeyId": j["id"], "shipmentId": sid, "leg": s["leg"], "driverId": j.get("driverId"),
                 "truckId": j.get("truckId"), "destinationFacilityId": dst, "cartonIds": [p["id"] for p in pkgs],
                 "cartonCount": len(pkgs), "simulated": True},
                "SHIPMENT", sid, pkgs, orgs_, [j.get("driverId")], extra_refs=[sid, j["id"]])
        # receipts grouped by their stored receipt time
        groups = defaultdict(list)
        for p in pkgs:
            it = items.get(f"{sid}_{p['id']}") or {}
            rt = _t(it.get("receivedAt"))
            if it.get("status") == "received" and rt is not None:
                groups[rt].append(p)
        if not groups and s.get("receivedPackageIds"):
            report["insufficient"].append(f"{sid}: received cartons without stored receipt times")
        rtype = {"manufacturer_to_warehouse": "WAREHOUSE_RECEIPT",
                 "warehouse_to_distributor": "DISTRIBUTOR_RECEIPT",
                 "distributor_to_pharmacy": "PHARMACY_RECEIPT"}.get(s["leg"])
        for n, (rt, rp) in enumerate(sorted(groups.items()), 1):
            rp = sorted(rp, key=lambda p: p["id"])
            add(rtype, f"{rtype}|{sid}|{n}", rt,
                {"shipmentId": sid, "leg": s["leg"], "journeyId": (j or {}).get("id"), "orderId": s.get("orderId"),
                 "allocationId": s.get("allocationId"), "receiverOrgId": do, "facilityId": dst,
                 "receiptNumber": n, "receivedCartons": [_carton(p) for p in rp], "receivedCount": len(rp),
                 "ownerAfter": do, "custodyAfter": {"type": "facility", "id": dst}},
                "SHIPMENT", sid, rp, orgs_, [(j or {}).get("driverId")], extra_refs=[sid])

    # 10–11 quality holds and decisions
    holds = defaultdict(list)
    for p in pk.values():
        if _t(p.get("heldAt")):
            holds[(p.get("holdShipmentId"), p["heldAt"])].append(p)
    for (sid, t), hp in sorted(holds.items(), key=lambda kv: (kv[0][1], kv[0][0] or "")):
        hp = sorted(hp, key=lambda p: p["id"])
        add("QUALITY_HOLD_CREATED", f"QUALITY_HOLD_CREATED|{sid}|{hp[0]['id']}", t,
            {"shipmentId": sid, "cartons": [{"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}",
                                            "batchId": p["batchId"], "holdKind": p.get("holdKind")} for p in hp],
             "policy": "demo_quality_hold_v1", "official": False},
            "SHIPMENT", sid or hp[0]["id"], hp, sorted({p.get("ownerOrgId") for p in hp} | set(mfr(hp)) - {None}),
            extra_refs=[sid] if sid else [])
    for p in sorted(pk.values(), key=lambda p: p["id"]):
        for n, h in enumerate(p.get("holdHistory") or [], 1):
            if not _t(h.get("at")):
                continue
            add("QUALITY_HOLD_DECISION", f"QUALITY_HOLD_DECISION|{p['id']}|{n}", h["at"],
                {"packageId": p["id"], "qrId": p.get("qrId") or f"QR-{p['id']}", "batchId": p["batchId"],
                 "decision": h.get("decision"), "decisionNumber": n, "decidedByRole": "regulator",
                 "policy": h.get("policy"), "official": False, "heldAfter": h.get("decision") == "keep_hold"},
                "CARTON", p["id"], [p], [p.get("ownerOrgId"), *mfr([p])])

    # 12 dispensing (non-personal fields only)
    for d in sorted(data["dispensing"].values(), key=lambda d: d["id"]):
        p = pk.get(d.get("packageId") or "")
        t = _t(d.get("dispensedAt"))
        if p is None or t is None:
            report["insufficient"].append(f"{d['id']}: no carton or time recorded (seed record)")
            continue
        after = d.get("remainingCartonUnits")
        add("DISPENSING", f"DISPENSING|{d['id']}", t,
            {"dispensingId": d["id"], "pharmacyOrgId": d["pharmacyOrgId"], "packageId": p["id"],
             "qrId": p.get("qrId") or f"QR-{p['id']}", "batchId": d["batchId"], "productId": d["productId"],
             "units": int(d["units"]), "cartonInitialUnits": int(p["initialUnits"]),
             "cartonUnitsAfter": None if after is None else int(after),
             "cartonUnitsBefore": None if after is None else int(after) + int(d["units"])},
            "CARTON", p["id"], [p], [d["pharmacyOrgId"], *mfr([p])], extra_refs=[d["id"]])

    # retrospective first (original time order), then one baseline per carton
    staged.sort(key=lambda x: (x[0], x[1]["event_key"]))
    out = []
    i = 0
    for _, kw in staged:
        out.append(E.build_event(created_at=now + timedelta(milliseconds=i), **kw))
        i += 1
    for pid in sorted(pk):
        p = pk[pid]
        dispensed = p.get("dispensedUnits")
        if dispensed is None:
            dispensed = int(p["initialUnits"]) - int(p["remainingUnits"])
        out.append(E.build_event(
            created_at=now + timedelta(milliseconds=i), event_type="BASELINE_CHECKPOINT",
            event_key=f"BASELINE|v1|{pid}", operation_time=now, origin="baseline",
            payload={"packageId": pid, "qrId": p.get("qrId") or f"QR-{pid}", "batchId": p["batchId"],
                     "initialUnits": int(p["initialUnits"]), "remainingUnits": int(p["remainingUnits"]),
                     "dispensedUnits": int(dispensed), "ownerOrgId": p.get("ownerOrgId"),
                     "custodianType": p.get("custodianType"), "custodianId": p.get("custodianId"),
                     "held": p.get("state") == "held", "state": p.get("state"),
                     "evidenceBasis": "current-state checkpoint at the Stage 8 upgrade; earlier history is "
                                      "retrospective or incomplete"},
            entity_type="CARTON", entity_id=pid, refs=[pid, p.get("qrId") or f"QR-{pid}", p["batchId"]],
            org_ids=[p.get("ownerOrgId"), (bt.get(p["batchId"]) or {}).get("manufacturerId")], carton_ids=[pid]))
        i += 1
        report["baseline"] += 1
    report["retrospective"] = dict(report["retrospective"])
    return out, report


COLS = ["packages", "batches", "shipments", "journeys", "facilities", "organizations", "shipment_items", "dispensing"]


def load(client) -> dict[str, dict[str, dict]]:
    return {c: {s.id: s.to_dict() for s in client.collection(c).stream()} for c in COLS}


def run(client, now: datetime | None = None, force_report: bool = False) -> dict:
    """Runs the migration once. A second run finds the marker and returns the stored report."""
    marker = client.collection(MIGRATION_DOC[0]).document(MIGRATION_DOC[1])
    snap = marker.get()
    if snap.exists and not force_report:
        return {**snap.to_dict(), "alreadyDone": True}
    now = now or datetime.now(timezone.utc)
    evs, report = plan(load(client), now)
    col = client.collection(E.COLLECTION)
    created = skipped = conflicts = 0
    for i in range(0, len(evs), 200):
        chunk = evs[i:i + 200]
        existing = {s.id: s.to_dict() for s in client.get_all([col.document(e["id"]) for e in chunk]) if s.exists}
        batch = client.batch()
        for ev in chunk:
            old = existing.get(ev["id"])
            if old is not None:
                # A baseline checkpoint belongs to the time it was taken: the existing one stays.
                if old["payloadHash"] != ev["payloadHash"] and ev["origin"] != "baseline":
                    conflicts += 1   # never overwrite – reported only
                else:
                    skipped += 1
                continue
            batch.create(col.document(ev["id"]), ev)
            created += 1
        batch.commit()
    doc = {"version": MIGRATION_VERSION, "ranAt": now, "created": created, "alreadyPresent": skipped,
           "conflicts": conflicts, "retrospective": report["retrospective"], "baselineCheckpoints": report["baseline"],
           "insufficientEvidence": report["insufficient"][:200], "insufficientCount": len(report["insufficient"])}
    marker.set(doc)
    E.notify_new_events()
    return doc


if __name__ == "__main__":  # python -m app.chain.migration
    import json

    from ..firebase import db

    print(json.dumps(run(db()), default=str, indent=2))
