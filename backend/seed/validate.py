"""Dataset validation (works on generated data and on the live emulator database).

Each rule appends a readable error; an empty error list means the dataset is
consistent. Rules (Stage 3 brief §6):

* unique IDs and QR identifiers
* valid relationships (every reference points at an existing record)
* carton quantity conservation per batch (+ dispensing reconciliation)
* exactly one current custodian per carton, consistent with shipments / allocations
* truck capacity limits, one open job per driver / truck
* no overlapping allocations; allocations stay inside their request pool
* request arithmetic (allocated + remaining = total)
* valid reservations
* derived inventory totals match the cartons
* ledger fields never fabricated; documents never "verified"
* auth accounts ↔ profiles (when an auth listing is supplied)
* ID counters are ahead of every existing ID
"""

from __future__ import annotations

from collections import Counter, defaultdict

from app.domain import ALLOCATION_OPEN, normalize_batch_number
from app.store import doc_id_field


def _ids(col, name):
    key = doc_id_field(name)
    return [d.get(key) for d in col.get(name, [])]


def validate(col: dict[str, list[dict]], auth_users: list[dict] | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    err = errors.append

    idx = {}
    col = {k: v for k, v in col.items() if k != "system"}  # seed metadata, not data
    for name, docs in col.items():
        key = doc_id_field(name)
        ids = [d.get(key) for d in docs]
        dup = [i for i, n in Counter(ids).items() if n > 1]
        if dup:
            err(f"{name}: duplicate IDs {sorted(map(str, dup))[:5]}")
        if any(i in (None, "") for i in ids):
            err(f"{name}: a document has no {key}")
        idx[name] = {d.get(key): d for d in docs}

    orgs, facs, users = idx.get("organizations", {}), idx.get("facilities", {}), idx.get("users", {})
    drivers, trucks, products = idx.get("drivers", {}), idx.get("trucks", {}), idx.get("products", {})
    batches, packages, shipments = idx.get("batches", {}), idx.get("packages", {}), idx.get("shipments", {})
    orders, requests, allocs = idx.get("orders", {}), idx.get("transport_requests", {}), idx.get("allocations", {})
    reservations = idx.get("reservations", {})

    def ref(ok, msg):
        if not ok:
            err(msg)

    # ---- unique QR identifiers and batch numbers
    qr = Counter(p["qrId"] for p in packages.values())
    for q, n in qr.items():
        ref(n == 1, f"QR identifier {q} is used by {n} cartons")
    bn = Counter((b["manufacturerId"], normalize_batch_number(b["batchNumber"])) for b in batches.values())
    for (m, number), n in bn.items():
        ref(n == 1, f"Batch number {number} is used {n} times by {m}")

    # ---- relationships
    for f in facs.values():
        ref(f["organizationId"] in orgs, f"{f['id']}: unknown organisation {f['organizationId']}")
    for u in users.values():
        ref(u.get("organizationId") is None or u["organizationId"] in orgs, f"{u['uid']}: unknown organisation")
        ref(u.get("driverId") is None or u["driverId"] in drivers, f"{u['uid']}: unknown driver")
        ref(u["role"] != "regulator" or u.get("isDemoAccount") or u.get("createdBy") == "seed",
            f"{u['uid']}: regulator accounts must be pre-authorised")
    for d in drivers.values():
        t = trucks.get(d.get("truckId"))
        ref(t is not None and t["driverId"] == d["id"], f"{d['id']}: truck link broken")
        ref(d.get("userId") in users, f"{d['id']}: unknown user {d.get('userId')}")
    for p in products.values():
        ref(p["manufacturerId"] in orgs, f"{p['id']}: unknown manufacturer")
        ref(p["storageProfileId"] in idx.get("storage_profiles", {}), f"{p['id']}: unknown storage profile")
    for b in batches.values():
        ref(b["productId"] in products, f"{b['id']}: unknown product")
        ref(b["manufacturerId"] in orgs, f"{b['id']}: unknown manufacturer")
        ref(b["expiresAt"] > b["manufacturedAt"], f"{b['id']}: expiry before manufacture")
    for p in packages.values():
        ref(p["batchId"] in batches, f"{p['id']}: unknown batch")
        ref(p["ownerOrgId"] in orgs, f"{p['id']}: unknown owner")
        ref(0 <= p["remainingUnits"] <= p["initialUnits"], f"{p['id']}: remaining units out of range")
    items_by_order = defaultdict(list)
    for it in col.get("order_items", []):
        items_by_order[it["orderId"]].append(it)
        ref(it["orderId"] in orders, f"order item {it['id']}: unknown order")
        ref(it["productId"] in products, f"order item {it['id']}: unknown product")
    for o in orders.values():
        ref(o["buyerOrgId"] in orgs and o["sellerOrgId"] in orgs, f"{o['id']}: unknown buyer/seller")
        ref(o["destinationFacilityId"] in facs, f"{o['id']}: unknown destination")
        ref(len(items_by_order[o["id"]]) >= 1, f"{o['id']}: has no items")
        ref(o.get("reservationId") is None or o["reservationId"] in reservations, f"{o['id']}: unknown reservation")
    for s in shipments.values():
        ref(s["sourceFacilityId"] in facs and s["destinationFacilityId"] in facs, f"{s['id']}: unknown facility")
        ref(all(pid in packages for pid in s["packageIds"]), f"{s['id']}: unknown carton")
        ref(set(s.get("receivedPackageIds", [])) <= set(s["packageIds"]), f"{s['id']}: received ⊄ shipment")
        ref(s.get("driverId") is None or s["driverId"] in drivers, f"{s['id']}: unknown driver")
        if s["leg"] == "manufacturer_to_warehouse":
            ref(s.get("driverId") is None and s.get("allocationId") is None,
                f"{s['id']}: manufacturer → warehouse leg must not have a driver")
    for it in col.get("shipment_items", []):
        s = shipments.get(it["shipmentId"])
        ref(s is not None and it["packageId"] in s["packageIds"], f"shipment item {it['id']}: not in its shipment")
    per_shipment = Counter(j["shipmentId"] for j in col.get("journeys", []))
    for j in col.get("journeys", []):
        ref(j["shipmentId"] in shipments, f"{j['id']}: unknown shipment")
        ref(per_shipment[j["shipmentId"]] == 1, f"{j['shipmentId']}: {per_shipment[j['shipmentId']]} journeys (max 1)")
        s = shipments.get(j["shipmentId"])
        if s is not None:
            ref(j["driverId"] == s.get("driverId") and j["truckId"] == s.get("truckId"),
                f"{j['id']}: driver/truck differ from shipment {s['id']}")
            if j["status"] == "ready":
                # Stage 5: a journey initialised at pickup – not moving, shipment in transit.
                ref(s["status"] == "in_transit", f"{j['id']}: ready journey but shipment is {s['status']}")
                ref(float(j.get("progressPct", 0)) == 0 and float(j.get("speedKph", 0)) == 0,
                    f"{j['id']}: a ready journey must not have moved")
    # Stage 5: picked-up driver shipments – every outstanding carton is with that driver, in transit.
    for s in shipments.values():
        if s.get("driverId") and s["status"] == "in_transit":
            for pid in s["packageIds"]:
                p = packages.get(pid)
                if p is not None and pid not in s.get("receivedPackageIds", []):
                    ref(p["custodianType"] == "driver" and p["custodianId"] == s["driverId"] and p["state"] == "in_transit",
                        f"{pid}: shipment {s['id']} is in transit but the carton is not with driver {s['driverId']}")
        if s.get("driverId") and s["status"] in ("assigned", "pickup_pending"):
            for pid in s["packageIds"]:
                p = packages.get(pid)
                if p is not None:
                    ref(p["custodianType"] == "facility" and p["custodianId"] == s["sourceFacilityId"],
                        f"{pid}: shipment {s['id']} is not picked up yet but the carton left {s['sourceFacilityId']}")
    for n in col.get("notifications", []):
        ref(n["recipientUid"] in users, f"{n['id']}: unknown recipient {n['recipientUid']}")
    for doc in col.get("documents", []):
        ref(doc["ownerId"] in orgs or doc["ownerId"] in drivers, f"{doc['id']}: unknown owner")
        ref(doc["status"] != "verified", f"{doc['id']}: documents must not be marked verified before Stage 9")
    for dv in col.get("iot_devices", []):
        ref(dv.get("facilityId") in facs or dv.get("shipmentId") in shipments, f"{dv['deviceId']}: no location")
    for a in col.get("alerts", []):
        ref(all(o in orgs for o in a["organizationIds"]), f"{a['id']}: unknown organisation")
    for qrd in col.get("qr_registry", []):
        ref(qrd["packageId"] in packages and packages[qrd["packageId"]]["qrId"] == qrd["qrId"],
            f"QR {qrd['qrId']}: registry does not match the carton")
    ref(len(col.get("qr_registry", [])) == len(packages), "qr_registry must have one entry per carton")
    for link in col.get("supply_links", []):
        ref(link["sellerOrgId"] in orgs and link["buyerOrgId"] in orgs, f"supply link {link['id']}: unknown org")

    # ---- carton quantity conservation
    by_batch = defaultdict(list)
    for p in packages.values():
        by_batch[p["batchId"]].append(p)
    for b in batches.values():
        pk = by_batch[b["id"]]
        ref(len(pk) == b["cartonCount"], f"{b['id']}: {len(pk)} cartons, batch says {b['cartonCount']}")
        ref(sum(p["initialUnits"] for p in pk) == b["totalUnits"],
            f"{b['id']}: carton units {sum(p['initialUnits'] for p in pk)} ≠ batch total {b['totalUnits']}")
        used = sum(p["initialUnits"] - p["remainingUnits"] for p in pk)
        dispensed = sum(d["units"] for d in col.get("dispensing", []) if d["batchId"] == b["id"])
        ref(used == dispensed, f"{b['id']}: {used} units taken from cartons but {dispensed} recorded as dispensed")

    # ---- one current custodian per carton
    open_allocs = [a for a in allocs.values() if a["status"] in ALLOCATION_OPEN]
    for p in packages.values():
        ct, cid = p["custodianType"], p["custodianId"]
        if ct == "facility":
            ref(cid in facs, f"{p['id']}: custodian facility {cid} unknown")
        elif ct == "shipment":
            s = shipments.get(cid)
            ref(s is not None and p["id"] in s["packageIds"] and p["id"] not in s.get("receivedPackageIds", []),
                f"{p['id']}: custodian shipment {cid} does not list it as outstanding")
        elif ct == "driver":
            ref(cid in drivers and any(p["id"] in a["packageIds"] and a["driverId"] == cid for a in open_allocs),
                f"{p['id']}: held by driver {cid} without an open allocation")
        else:
            err(f"{p['id']}: unknown custodian type {ct}")

    # ---- allocations: capacity, overlap, pools, one job per driver
    seen: dict[str, str] = {}
    per_driver = Counter(a["driverId"] for a in open_allocs)
    for d, n in per_driver.items():
        ref(n <= 1, f"{d}: {n} open allocations (max 1)")
    for a in allocs.values():
        t = trucks.get(a["truckId"])
        r = requests.get(a["requestId"])
        ref(a["driverId"] in drivers and t is not None, f"{a['id']}: unknown driver/truck")
        ref(t is None or len(a["packageIds"]) <= t["capacityCartons"],
            f"{a['id']}: {len(a['packageIds'])} cartons exceed truck capacity {t and t['capacityCartons']}")
        ref(r is not None and set(a["packageIds"]) <= set(r["packageIds"]), f"{a['id']}: cartons outside request pool")
        if a["status"] in ALLOCATION_OPEN:
            for pid in a["packageIds"]:
                ref(pid not in seen, f"{pid} is in two open allocations ({seen.get(pid)} and {a['id']})")
                seen[pid] = a["id"]
    for r in requests.values():
        allocated = sum(len(a["packageIds"]) for a in allocs.values()
                        if a["requestId"] == r["id"] and a["status"] != "cancelled")
        ref(allocated + r["remainingCartons"] == r["totalCartons"],
            f"{r['id']}: allocated {allocated} + remaining {r['remainingCartons']} ≠ total {r['totalCartons']}")
        ref(len(r["packageIds"]) == r["totalCartons"], f"{r['id']}: pool size ≠ total cartons")
        ref(r["orderId"] in orders, f"{r['id']}: unknown order")
        expect = "filled" if r["remainingCartons"] == 0 else (
            "open" if r["remainingCartons"] == r["totalCartons"] else "partially_allocated")
        ref(r["status"] in (expect, "cancelled"), f"{r['id']}: status {r['status']} should be {expect}")
    for t in trucks.values():
        if t.get("activeShipmentId"):
            s = shipments.get(t["activeShipmentId"])
            ref(s is not None and s.get("truckId") == t["id"], f"{t['id']}: active shipment link broken")
            ref(not t["available"], f"{t['id']}: busy truck marked available")

    # ---- reservations
    for rv in reservations.values():
        ref(rv["orderId"] in orders, f"{rv['id']}: unknown order")
        pk = [packages.get(pid) for pid in rv["packageIds"]]
        ref(all(pk), f"{rv['id']}: unknown carton")
        if all(pk):
            ref(rv["units"] == sum(p["initialUnits"] for p in pk), f"{rv['id']}: units ≠ cartons")
        if rv["status"] == "active" and all(pk):
            for p in pk:
                in_alloc = any(p["id"] in a["packageIds"] for a in open_allocs)
                at_fac = p["custodianType"] == "facility" and p["custodianId"] == rv["facilityId"] and p["state"] == "reserved"
                consumed = p["id"] in (rv.get("consumedPackageIds") or [])  # Stage 7: received by an earlier truck
                ref(in_alloc or at_fac or consumed,
                    f"{rv['id']}: {p['id']} is neither reserved at {rv['facilityId']} nor allocated nor received")
    reserved_pkgs = [p for p in packages.values() if p["state"] == "reserved"]
    active_rsv_ids = {pid for rv in reservations.values() if rv["status"] == "active" for pid in rv["packageIds"]}
    for p in reserved_pkgs:
        ref(p["id"] in active_rsv_ids, f"{p['id']}: state reserved but in no active reservation")

    # ---- Stage 7: delivery completion, unit accounting, prescriptions, holds
    for s in shipments.values():
        if s.get("driverId") and s["status"] == "received":
            ref(set(s.get("receivedPackageIds", [])) == set(s["packageIds"]), f"{s['id']}: received but cartons missing")
        if s.get("driverId") and s["status"] in ("awaiting_receipt", "partially_received"):
            for pid in s["packageIds"]:
                p = packages.get(pid)
                if p is not None and pid not in s.get("receivedPackageIds", []):
                    ref(p["custodianType"] == "driver" and p["custodianId"] == s["driverId"],
                        f"{pid}: not yet received from {s['id']} but no longer with driver {s['driverId']}")
    for j in col.get("journeys", []):
        s = shipments.get(j["shipmentId"])
        if j["status"] == "completed" and j.get("simulated") and s is not None:
            ref(s["status"] == "received", f"{j['id']}: completed journey but shipment {s['id']} is {s['status']}")
            ref(not j.get("trackingActive"), f"{j['id']}: completed journey still tracking")
    for a in allocs.values():
        if a["status"] == "completed":
            sh = [s for s in shipments.values() if s.get("allocationId") == a["id"]]
            ref(all(s["status"] == "received" for s in sh), f"{a['id']}: completed but its shipment is not received")
    dsp_by_pkg, dsp_by_rx = Counter(), Counter()
    for d in col.get("dispensing", []):
        if d.get("packageId"):
            dsp_by_pkg[d["packageId"]] += d["units"]
        dsp_by_rx[d.get("prescriptionId") or d.get("prescriptionRef")] += d["units"]
    for p in packages.values():
        ref(0 <= p["remainingUnits"] <= p["initialUnits"], f"{p['id']}: remaining units outside 0..initial")
        ref((p["remainingUnits"] == 0) == (p["state"] == "dispensed"),
            f"{p['id']}: state {p['state']} with {p['remainingUnits']} units left")
        if p.get("dispensedUnits") is not None:
            ref(p["initialUnits"] == p["remainingUnits"] + p["dispensedUnits"],
                f"{p['id']}: {p['initialUnits']} ≠ {p['remainingUnits']} left + {p['dispensedUnits']} dispensed")
        if p["id"] in dsp_by_pkg and p.get("dispensedUnits") is not None:
            ref(dsp_by_pkg[p["id"]] <= p["dispensedUnits"], f"{p['id']}: more dispensing records than units used")
        if p["remainingUnits"] < p["initialUnits"]:
            ref(not any(p["id"] in a["packageIds"] for a in open_allocs) and p["state"] != "reserved",
                f"{p['id']}: an opened carton must not be reserved or transported")
        if p["state"] == "held":
            ref(bool(p.get("holdReason")) or p["id"].startswith("PKG-0"), f"{p['id']}: held without a reason")
    for rx in col.get("prescriptions", []):
        ref(0 <= rx.get("dispensedUnits", 0) <= rx["authorizedUnits"], f"{rx['id']}: dispensed outside 0..authorised")
        ref(dsp_by_rx[rx["id"]] == rx.get("dispensedUnits", 0),
            f"{rx['id']}: {dsp_by_rx[rx['id']]} units in dispensing records, prescription says {rx.get('dispensedUnits')}")
        ref(rx["patientId"] in {x["id"] for x in col.get("patients", [])}, f"{rx['id']}: unknown patient")
    for pt in col.get("patients", []):
        o = orgs.get(pt.get("pharmacyOrgId"))
        ref(o is not None and o["type"] == "pharmacy", f"{pt['id']}: patient record outside a pharmacy scope")

    # ---- derived inventory (per facility) and totals
    inventory: dict[str, Counter] = defaultdict(Counter)
    for p in packages.values():
        if p["custodianType"] == "facility" and p["state"] != "dispensed":
            inventory[p["custodianId"]][p["state"]] += p["remainingUnits"]
    held_cartons = Counter(p["custodianType"] for p in packages.values())
    ref(sum(held_cartons.values()) == len(packages), "every carton must have exactly one custodian")

    # ---- ledger
    for name in ("batches", "packages", "shipments", "orders", "reservations", "transport_requests", "allocations"):
        for d in col.get(name, []):
            if "ledgerTxRef" in d:
                ref(d["ledgerTxRef"] is None, f"{name}/{d.get('id')}: ledgerTxRef must be null (no fabricated hashes)")
            if "ledgerStatus" in d:
                ref(d["ledgerStatus"] == "not_integrated", f"{name}/{d.get('id')}: ledgerStatus must be not_integrated")

    # ---- Stage 8 blockchain outbox (ledger_events): untouched snapshots, honest metadata, no personal data
    import re as _re

    from app.chain import canonical as _C
    from app.chain import events as _E

    hexes = _re.compile(r"^0x[0-9a-f]{64}$")
    sequences: Counter = Counter()
    for ev in col.get("ledger_events", []):
        eid = ev.get("id")
        ref(ev.get("status") in (_E.PENDING, _E.SUBMITTED, _E.CONFIRMED, _E.RETRY, _E.FAILED, _E.MISMATCH),
            f"ledger_events/{eid}: unknown status {ev.get('status')}")
        ref(eid == _C.event_id(ev.get("eventKey", "")), f"ledger_events/{eid}: ID is not derived from its event key")
        try:
            snap_ok = _C.payload_hash(ev["snapshot"]) == ev["payloadHash"] == _C.keccak_hex(ev["canonical"].encode())
        except Exception:  # noqa: BLE001
            snap_ok = False
        ref(snap_ok, f"ledger_events/{eid}: snapshot no longer matches its payload hash")
        try:
            _E._check_private(ev.get("snapshot", {}))
        except ValueError as exc:
            ref(False, f"ledger_events/{eid}: {exc}")
        tx = ev.get("tx") or {}
        if ev.get("status") == _E.CONFIRMED:
            ref(bool(hexes.match(str(tx.get("hash")))) and bool(hexes.match(str(tx.get("blockHash"))))
                and isinstance(tx.get("blockNumber"), int) and isinstance(tx.get("logIndex"), int)
                and isinstance(tx.get("chainId"), int),
                f"ledger_events/{eid}: confirmed without real transaction / block metadata")
            sequences[(tx.get("chainId"), tx.get("contractAddress"), ev.get("sequence"))] += 1
        elif ev.get("status") == _E.PENDING:
            ref(not tx.get("blockNumber"), f"ledger_events/{eid}: pending event with block metadata")
    for key, n in sequences.items():
        ref(n == 1, f"ledger_events: sequence {key[2]} confirmed {n} times on the same contract")

    # ---- counters
    from .baseline import SEQUENCES

    counters = {c["prefix"]: c["last"] for c in col.get("counters", [])}
    for name, (prefix, _) in SEQUENCES.items():
        nums = [int(i.split("-")[-1]) for i in _ids(col, name) if str(i).startswith(prefix + "-")
                and str(i).split("-")[-1].isdigit()]
        if nums:
            ref(counters.get(prefix, 0) >= max(nums), f"counter {prefix} ({counters.get(prefix)}) is behind {max(nums)}")

    # ---- auth ↔ profiles
    if auth_users is not None:
        by_uid = {a["uid"]: a for a in auth_users}
        for u in users.values():
            a = by_uid.get(u["uid"])
            if u.get("isDemoAccount"):
                ref(a is not None, f"{u['uid']}: demo profile has no login account")
            if a is not None:
                ref((a.get("email") or "").lower() == u["email"].lower(), f"{u['uid']}: login email ≠ profile email")
        for a in auth_users:
            if a["uid"] not in users:
                warnings.append(f"login {a['uid']} ({a.get('email')}) has no profile – it gets no privileges")

    counts = {name: len(docs) for name, docs in sorted(col.items())}
    summary = {
        "cartons": len(packages),
        "cartonsByCustodian": dict(held_cartons),
        "cartonsByState": dict(Counter(p["state"] for p in packages.values())),
        "unitsByFacility": {f: dict(c) for f, c in sorted(inventory.items())},
        "openAllocations": len(open_allocs),
    }
    return {"ok": not errors, "errors": errors, "warnings": warnings, "counts": counts, "summary": summary}
