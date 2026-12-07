"""Read-only views for the six portals, ported from
``frontend/lib/repositories/mock_supply_repository.dart``.

Every view is scoped by the authenticated actor exactly as the mock scoped it
by ``Viewer`` (own organisation, own driver record, or regulator-wide).
Inventory and batch status are derived from cartons, never stored separately.
"""

from __future__ import annotations

from datetime import datetime

from . import domain as D
from .clock import UTC
from .errors import ApiError
from .operations import Actor, Ctx, driver_eligibility, visible_requests_for
from .records import project

_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


def ordered(docs, key: str = "id") -> list[dict]:
    """Seed order first (field `seq`, the Stage 2 list order), then by ID."""
    return sorted(docs, key=lambda d: (d.get("seq", 10**9), str(d.get(key, ""))))


def _facility_ids_of(ctx: Ctx, org_id) -> set[str]:
    return {f["id"] for f in ctx.facilities_of(org_id)}


def _can_see_linked(v: Actor, org_ids, driver_ids) -> bool:
    if v.is_regulator:
        return True
    if v.role == "driver":
        return v.driverId in (driver_ids or [])
    return v.organizationId in (org_ids or [])


def shipment_view(ctx: Ctx, s: dict) -> dict:
    batch_ids = sorted({ctx.package(pid)["batchId"] for pid in s["packageIds"] if ctx.package(pid)})
    journeys = [j for j in ctx.data.all("journeys") if j["shipmentId"] == s["id"]]
    return {
        "shipment": project("shipments", s),
        "source": project("facilities", ctx.facility(s["sourceFacilityId"])),
        "destination": project("facilities", ctx.facility(s["destinationFacilityId"])),
        "batchIds": batch_ids,
        "driver": project("drivers", ctx.driver(s.get("driverId"))),
        "truck": project("trucks", ctx.truck(s.get("truckId"))),
        "journey": project("journeys", journeys[0]) if journeys else None,
    }


def _shipments_for(ctx: Ctx, v: Actor, scope: str) -> list[dict]:
    own = _facility_ids_of(ctx, v.organizationId)

    def include(s):
        if scope == "incoming":
            return s["destinationFacilityId"] in own
        if scope == "outgoing":
            return s["sourceFacilityId"] in own
        if scope == "ownJourneys":
            return v.driverId is not None and s.get("driverId") == v.driverId
        if scope == "ownProducts":
            for pid in s["packageIds"]:
                p = ctx.package(pid)
                b = ctx.batch(p["batchId"]) if p else None
                if b and b["manufacturerId"] == v.organizationId:
                    return True
            return False
        if scope == "all":
            return v.is_regulator
        raise ApiError("validation_failed", f"Unknown shipment scope {scope!r}.", {"scope": "Unknown scope."})

    chosen = [s for s in ctx.data.all("shipments") if include(s)]
    chosen.sort(key=lambda s: s["id"])
    chosen.sort(key=lambda s: (s.get("dispatchedAt") or _EPOCH), reverse=True)
    chosen.sort(key=lambda s: 0 if s["status"] in D.SHIPMENT_ACTIVE else 1)
    return [shipment_view(ctx, s) for s in chosen]


def _alerts_for(ctx: Ctx, v: Actor) -> list[dict]:
    out = [a for a in ctx.data.all("alerts") if _can_see_linked(v, a.get("organizationIds"), a.get("driverIds"))]
    out.sort(key=lambda a: a["id"])
    out.sort(key=lambda a: a["raisedAt"], reverse=True)
    return out


def _inventory_for(ctx: Ctx, v: Actor) -> list[dict]:
    facilities = [f["id"] for f in ctx.data.all("facilities")] if v.is_regulator else \
        [f["id"] for f in ctx.facilities_of(v.organizationId)]
    packages = ctx.data.all("packages")
    lines = []
    for fid in facilities:
        by_batch: dict[str, list[dict]] = {}
        for p in sorted(packages, key=lambda p: p["id"]):
            if p["custodianType"] == "facility" and p["custodianId"] == fid and p["state"] != "dispensed":
                by_batch.setdefault(p["batchId"], []).append(p)
        for bid, pkgs in by_batch.items():
            b = ctx.batch(bid)

            def total(state):
                return sum(p["remainingUnits"] for p in pkgs if p["state"] == state)

            lines.append({
                "facilityId": fid, "batch": project("batches", b), "product": project("products", ctx.product(b["productId"])),
                "availableUnits": total("available"), "reservedUnits": total("reserved"),
                "heldUnits": total("held"), "expiredUnits": total("expired"), "cartons": len(pkgs),
                # Stage 7 – all derived from the carton records (no separate stock totals)
                "openedCartons": sum(1 for p in pkgs if p["remainingUnits"] < p["initialUnits"]),
                "heldCartons": sum(1 for p in pkgs if p["state"] == "held"),
                "dispensedUnits": sum(p["initialUnits"] - p["remainingUnits"] for p in pkgs),
                "originalUnits": sum(p["initialUnits"] for p in pkgs),
            })
    lines.sort(key=lambda l: l["batch"]["expiresAt"])  # FEFO, stable
    return lines


def _sensor_view(ctx: Ctx, r: dict) -> dict:
    profile = ctx.get("storage_profiles", r["storageProfileId"])
    stale = ctx.today - r["heartbeatAt"] > D.STALE_AFTER
    outside = (r["temperatureC"] < profile["minTempC"] or r["temperatureC"] > profile["maxTempC"]
               or r["humidityPct"] < profile["minHumidityPct"] or r["humidityPct"] > profile["maxHumidityPct"])
    return {"reading": project("iot_devices", r), "profile": project("storage_profiles", profile),
            "health": "stale" if stale else ("excursion" if outside else "normal")}


def _sensors_for(ctx: Ctx, v: Actor) -> list[dict]:
    own = _facility_ids_of(ctx, v.organizationId)

    def visible(r):
        if v.is_regulator:
            return True
        if r.get("facilityId"):
            return r["facilityId"] in own
        s = ctx.shipment(r.get("shipmentId"))
        if s is None:
            return False
        if v.role == "driver":
            return s.get("driverId") == v.driverId
        return s["sourceFacilityId"] in own or s["destinationFacilityId"] in own

    devices = ordered(ctx.data.all("iot_devices"), "deviceId")
    return [_sensor_view(ctx, r) for r in devices if visible(r)]


def _near_expiry(ctx: Ctx, b: dict) -> bool:
    return b["expiresAt"] - ctx.today <= D.NEAR_EXPIRY


def _kpi(kid, label, value: int, caption, emphasis=None) -> dict:
    return {"id": kid, "label": label, "value": D.format_count(value), "caption": caption,
            "emphasis": emphasis or "neutral"}


def _attention_if(value: int) -> str:
    return "attention" if value > 0 else "good"


def _is_open_order(o) -> bool:
    return o["status"] not in D.ORDER_CLOSED


# ---------------------------------------------------------------- endpoints


def reference_data(ctx: Ctx) -> dict:
    def listed(col):
        return [project(col, d) for d in ordered(ctx.data.all(col))]

    return {"organizations": listed("organizations"), "facilities": listed("facilities"), "products": listed("products"),
            "storageProfiles": listed("storage_profiles"), "drivers": listed("drivers"), "trucks": listed("trucks")}


def dashboard(ctx: Ctx) -> dict:
    v = ctx.actor
    open_alerts = len([a for a in _alerts_for(ctx, v) if a["status"] != "resolved"])
    return {
        "manufacturer": _manufacturer_dashboard,
        "warehouse": _warehouse_dashboard,
        "driver": _driver_dashboard,
        "distributor": _distributor_dashboard,
        "pharmacy": _pharmacy_dashboard,
        "regulator": lambda c, vv, _: _regulator_dashboard(c, vv),
    }[v.role](ctx, v, open_alerts)


def _manufacturer_dashboard(ctx: Ctx, v: Actor, open_alerts: int) -> dict:
    own = [b for b in ctx.data.all("batches") if b["manufacturerId"] == v.organizationId]
    own_ids = {b["id"] for b in own}
    pkgs = [p for p in ctx.data.all("packages") if p["batchId"] in own_ids]
    plant = _facility_ids_of(ctx, v.organizationId)
    active = [s for s in _shipments_for(ctx, v, "ownProducts") if s["shipment"]["status"] in D.SHIPMENT_ACTIVE]

    def cartons_at(role):
        n = 0
        for p in pkgs:
            if p["custodianType"] != "facility":
                continue
            f = ctx.facility(p["custodianId"])
            org = ctx.org(f["organizationId"])
            if org["type"] == role and f["id"] not in plant:
                n += 1
        return n

    pending = len([b for b in own if any(p["batchId"] == b["id"] and p["custodianType"] == "facility"
                                         and p["custodianId"] in plant for p in pkgs)])
    near = len([b for b in own if _near_expiry(ctx, b)])
    return {
        "kpis": [
            _kpi("batches", "Batches created", len(own), "All time"),
            _kpi("pending_dispatch", "Pending dispatch", pending, "Batches with cartons at your plant",
                 _attention_if(pending)),
            _kpi("awaiting_receipt", "Awaiting warehouse receipt",
                 len([s for s in active if s["shipment"]["leg"] == "manufacturer_to_warehouse"]),
                 "Dispatched, not confirmed"),
            _kpi("active_trucks", "Trucks carrying your stock",
                 len([s for s in active if s["shipment"]["driverId"] is not None]), "Active downstream journeys"),
            _kpi("near_expiry", "Near-expiry batches", near, "Expiring within 90 days", _attention_if(near)),
            _kpi("alerts", "Open alerts", open_alerts, "Need attention", _attention_if(open_alerts)),
        ],
        "chartTitle": "Where your cartons are now",
        "chartUnit": "cartons",
        "chart": [
            {"label": "At your plant", "value": len([p for p in pkgs if p["custodianId"] in plant])},
            {"label": "In transit", "value": len([p for p in pkgs if p["state"] == "in_transit"])},
            {"label": "At warehouses", "value": cartons_at("warehouse")},
            {"label": "At distributors", "value": cartons_at("distributor")},
            {"label": "At pharmacies", "value": cartons_at("pharmacy")},
        ],
    }


def _warehouse_dashboard(ctx: Ctx, v: Actor, open_alerts: int) -> dict:
    stock = _inventory_for(ctx, v)
    available = sum(l["availableUnits"] for l in stock)
    reserved = sum(l["reservedUnits"] for l in stock)
    pending = len([o for o in ctx.data.all("orders") if o["sellerOrgId"] == v.organizationId and o["status"] == "pending"])
    sensor_issues = len([s for s in _sensors_for(ctx, v) if s["reading"]["facilityId"] and s["health"] != "normal"])
    by_product: dict[str, int] = {}
    for l in stock:
        total = l["availableUnits"] + l["reservedUnits"] + l["heldUnits"] + l["expiredUnits"]
        by_product[l["product"]["name"]] = by_product.get(l["product"]["name"], 0) + total
    return {
        "kpis": [
            _kpi("incoming", "Incoming shipments",
                 len([s for s in _shipments_for(ctx, v, "incoming") if s["shipment"]["status"] in D.SHIPMENT_ACTIVE]),
                 "From manufacturers"),
            _kpi("available", "Available units", available, "Ready to allocate", "good"),
            _kpi("reserved", "Reserved units", reserved, "Held for accepted orders"),
            _kpi("requests", "Pending distributor requests", pending, "Waiting for your decision", _attention_if(pending)),
            _kpi("trucks", "Active outgoing trucks",
                 len([s for s in _shipments_for(ctx, v, "outgoing") if s["shipment"]["status"] in D.SHIPMENT_ACTIVE]),
                 "Left your facility"),
            _kpi("sensors", "Sensor issues", sensor_issues, "Excursion or stale (simulated)", _attention_if(sensor_issues)),
        ],
        "chartTitle": "Stock held by product",
        "chartUnit": "units",
        "chart": [{"label": k, "value": n} for k, n in by_product.items()],
    }


def _driver_dashboard(ctx: Ctx, v: Actor, open_alerts: int) -> dict:
    truck = next((t for t in ctx.data.all("trucks") if t["driverId"] == v.driverId), None)
    mine = _shipments_for(ctx, v, "ownJourneys")
    active = next((s for s in mine if s["shipment"]["status"] in D.SHIPMENT_ACTIVE), None)
    done = [s for s in mine if s["shipment"]["status"] == "received"]
    open_count = len(visible_requests_for(ctx, v))
    chart = []
    for s in reversed(mine):
        sh = s["shipment"]
        when = sh.get("receivedAt") or sh.get("dispatchedAt")
        label = "in progress" if sh["status"] in D.SHIPMENT_ACTIVE else (D.format_date(when) if when else "â€”")
        chart.append({"label": f"{sh['id']} · {label}", "value": len(sh["packageIds"])})
    return {
        "kpis": [
            _kpi("capacity", "Truck capacity", truck["capacityCartons"] if truck else 0, "Standardized cartons"),
            _kpi("load", "Current load", len(active["shipment"]["packageIds"]) if active else 0,
                 "No active journey" if active is None else "Cartons on board"),
            _kpi("open_requests", "Open transport requests", open_count, "You can accept these now"),
            _kpi("completed", "Completed deliveries", len(done), "All time", "good"),
            _kpi("alerts", "Open alerts", open_alerts, "Linked to your journeys", _attention_if(open_alerts)),
        ],
        "chartTitle": "Cartons carried per journey",
        "chartUnit": "cartons",
        "chart": chart,
    }


def _distributor_dashboard(ctx: Ctx, v: Actor, open_alerts: int) -> dict:
    stock = _inventory_for(ctx, v)
    available = sum(l["availableUnits"] for l in stock)
    orders = ctx.data.all("orders")
    pharmacy = len([o for o in orders if o["sellerOrgId"] == v.organizationId and o["status"] == "pending"])
    purchases = len([o for o in orders if o["buyerOrgId"] == v.organizationId and _is_open_order(o)])
    return {
        "kpis": [
            _kpi("incoming", "Incoming shipments",
                 len([s for s in _shipments_for(ctx, v, "incoming") if s["shipment"]["status"] in D.SHIPMENT_ACTIVE]),
                 "Trucks on the way to you"),
            _kpi("outgoing", "Outgoing shipments",
                 len([s for s in _shipments_for(ctx, v, "outgoing") if s["shipment"]["status"] in D.SHIPMENT_ACTIVE]),
                 "To pharmacies"),
            _kpi("available", "Available units", available, "In your depot", "good"),
            _kpi("pharmacy_requests", "Pharmacy requests", pharmacy, "Waiting for your decision", _attention_if(pharmacy)),
            _kpi("purchases", "Open purchase orders", purchases, "Placed with warehouses"),
            _kpi("alerts", "Open alerts", open_alerts, "Need attention", _attention_if(open_alerts)),
        ],
        "chartTitle": "Stock by batch (FEFO order)",
        "chartUnit": "units",
        "chart": [{"label": f"{l['batch']['id']} · exp {D.format_date(l['batch']['expiresAt'])}",
                   "value": l["availableUnits"] + l["reservedUnits"] + l["heldUnits"] + l["expiredUnits"]}
                  for l in stock],
    }


def _pharmacy_dashboard(ctx: Ctx, v: Actor, open_alerts: int) -> dict:
    stock = _inventory_for(ctx, v)
    available = sum(l["availableUnits"] for l in stock)
    records = [d for d in ctx.data.all("dispensing") if d["pharmacyOrgId"] == v.organizationId]
    now = ctx.today
    last30 = [d for d in records if (now - d["dispensedAt"]).days < 30]
    pending = len([o for o in ctx.data.all("orders") if o["buyerOrgId"] == v.organizationId and _is_open_order(o)])
    near = len([l for l in stock if l["batch"]["expiresAt"] - now <= D.NEAR_EXPIRY])

    def week_total(w):
        return sum(d["units"] for d in records if w * 7 <= (now - d["dispensedAt"]).days < (w + 1) * 7)

    return {
        "kpis": [
            _kpi("available", "Available units", available, "Ready to dispense", "good"),
            _kpi("pending_orders", "Open orders", pending, "Waiting for delivery"),
            _kpi("dispensed", "Units dispensed", sum(d["units"] for d in last30),
                 f"Last 30 days · {D.plural(len(last30), 'record')}"),
            _kpi("near_expiry", "Near-expiry batches", near, "Expiring within 90 days", _attention_if(near)),
            _kpi("alerts", "Open alerts", open_alerts, "Need attention", _attention_if(open_alerts)),
        ],
        "chartTitle": "Units dispensed per week",
        "chartUnit": "units",
        "chart": [{"label": "3 weeks ago", "value": week_total(3)}, {"label": "2 weeks ago", "value": week_total(2)},
                  {"label": "Last week", "value": week_total(1)}, {"label": "This week", "value": week_total(0)}],
    }


def _regulator_dashboard(ctx: Ctx, v: Actor) -> dict:
    alerts = [a for a in _alerts_for(ctx, v) if a["status"] != "resolved"]
    high = len([a for a in alerts if a["severity"] in ("high", "critical")])
    awaiting = len([d for d in ctx.data.all("documents") if d["status"] in ("submitted", "under_review")])
    return {
        "kpis": [
            _kpi("organizations", "Registered organisations", len(ctx.data.all("organizations")), "Fictional demo entities"),
            _kpi("active_shipments", "Active shipments",
                 len([s for s in ctx.data.all("shipments") if s["status"] in D.SHIPMENT_ACTIVE]), "Across the network"),
            _kpi("alerts", "Unresolved alerts", len(alerts), "All categories", _attention_if(len(alerts))),
            _kpi("high_alerts", "High / critical alerts", high, "Need human review", "critical" if high > 0 else "good"),
            _kpi("documents", "Documents awaiting review", awaiting, "Automatic OCR + human demo review"),
            # Stage 11: the real number of assessed organisations (scores since Stage 9, policy 1.1 since Stage 11)
            _kpi("compliance", "Organisations with a compliance score",
                 len({a.get("organizationId") for a in ctx.data.all("compliance_assessments")}),
                 "Explainable academic policy (see Compliance)"),
        ],
        "chartTitle": "Unresolved alerts by severity",
        "chartUnit": "alerts",
        "chart": [{"label": label, "value": len([a for a in alerts if a["severity"] == sev])}
                  for sev, label in (("critical", "Critical"), ("high", "High"), ("medium", "Medium"), ("low", "Low"))],
    }


def alerts(ctx: Ctx) -> list[dict]:
    return [project("alerts", a) for a in _alerts_for(ctx, ctx.actor)]


def activity(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    out = [e for e in ctx.data.all("audit_logs") if _can_see_linked(v, e.get("organizationIds"), e.get("driverIds"))]
    out.sort(key=lambda e: e["id"])
    out.sort(key=lambda e: e["occurredAt"], reverse=True)
    return [project("audit_logs", e) for e in out]


def notifications(ctx: Ctx) -> list[dict]:
    out = ctx.data.where("notifications", "recipientUid", "==", ctx.actor.uid)
    out.sort(key=lambda n: n["id"])
    out.sort(key=lambda n: n["createdAt"], reverse=True)
    return [project("notifications", n) for n in out]


def batches(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    out = [b for b in ctx.data.all("batches") if v.is_regulator or b["manufacturerId"] == v.organizationId]
    out.sort(key=lambda b: b["id"])
    out.sort(key=lambda b: b["manufacturedAt"], reverse=True)
    return [project("batches", b) for b in out]


def batch_trace(ctx: Ctx, batch_id: str) -> dict | None:
    v = ctx.actor
    b = ctx.batch(batch_id.strip().upper())
    if b is None or (not v.is_regulator and b["manufacturerId"] != v.organizationId):
        return None
    packages = sorted(ctx.data.where("packages", "batchId", "==", b["id"]), key=lambda p: p["id"])
    ids = {p["id"] for p in packages}
    ships = [s for s in ctx.data.all("shipments") if any(pid in ids for pid in s["packageIds"])]
    ships.sort(key=lambda s: s["id"])
    ships.sort(key=lambda s: s.get("dispatchedAt") or _EPOCH)
    ship_ids = {s["id"] for s in ships}
    events = [e for e in ctx.data.all("audit_logs") if e["entityId"] == b["id"] or e["entityId"] in ship_ids]
    events.sort(key=lambda e: e["id"])
    events.sort(key=lambda e: e["occurredAt"])
    by_location: dict[str, int] = {}
    for p in packages:
        if p["custodianType"] == "facility":
            label = ctx.facility(p["custodianId"])["name"]
        elif p["custodianType"] == "driver":
            label = "On a truck (in transit)"
        else:
            label = "Dispatched (in transit)"
        by_location[label] = by_location.get(label, 0) + 1
    return {"batch": project("batches", b), "product": project("products", ctx.product(b["productId"])),
            "packages": [project("packages", p) for p in packages],
            "shipments": [shipment_view(ctx, s) for s in ships],
            "events": [project("audit_logs", e) for e in events], "cartonsByLocation": by_location}


def inventory(ctx: Ctx) -> list[dict]:
    return _inventory_for(ctx, ctx.actor)


def orders(ctx: Ctx, direction: str) -> list[dict]:
    v = ctx.actor
    if direction not in ("purchases", "sales"):
        raise ApiError("validation_failed", "direction must be purchases or sales.", {"direction": "purchases or sales"})
    out = []
    for o in ctx.data.all("orders"):
        if v.is_regulator or (o["buyerOrgId"] if direction == "purchases" else o["sellerOrgId"]) == v.organizationId:
            out.append(o)
    out.sort(key=lambda o: o["id"])
    out.sort(key=lambda o: o["requestedAt"], reverse=True)
    return [{"order": ctx.order_json(o), "buyer": project("organizations", ctx.org(o["buyerOrgId"])),
             "seller": project("organizations", ctx.org(o["sellerOrgId"])),
             "destination": project("facilities", ctx.facility(o["destinationFacilityId"]))} for o in out]


def shipments(ctx: Ctx, scope: str) -> list[dict]:
    return _shipments_for(ctx, ctx.actor, scope)


def transport_requests(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    own = _facility_ids_of(ctx, v.organizationId)
    visible = {r["id"] for r in visible_requests_for(ctx, v)} if v.role == "driver" else set()
    out = []
    for r in ctx.data.all("transport_requests"):
        if v.is_regulator or (r["id"] in visible if v.role == "driver" else r["sourceFacilityId"] in own):
            out.append(r)
    out.sort(key=lambda r: r["id"])
    out.sort(key=lambda r: r["createdAt"], reverse=True)
    return [project("transport_requests", r) for r in out]


def driver_work(ctx: Ctx) -> dict | None:
    v = ctx.actor
    d = ctx.driver(v.driverId)
    if d is None:
        return None
    truck = ctx.truck(d["truckId"])
    mine = _shipments_for(ctx, v, "ownJourneys")
    active = next((s for s in mine if s["shipment"]["status"] in D.SHIPMENT_ACTIVE), None)
    manifest = []
    for pid in (active["shipment"]["packageIds"] if active else []):
        p = ctx.package(pid)
        if p:
            manifest.append({"package": project("packages", p), "batch": project("batches", ctx.batch(p["batchId"]))})
    return {"driver": project("drivers", d), "truck": project("trucks", truck),
            "openRequests": [project("transport_requests", r) for r in visible_requests_for(ctx, v)],
            "active": active, "history": [s for s in mine if s["shipment"]["status"] not in D.SHIPMENT_ACTIVE],
            "eligibility": driver_eligibility(ctx, d), "manifest": manifest}


def documents(ctx: Ctx) -> list[dict]:
    from .documents import list_documents

    return list_documents(ctx)


def sensors(ctx: Ctx) -> list[dict]:
    return _sensors_for(ctx, ctx.actor)


def dispensing(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    if not v.is_regulator and v.role != "pharmacy":
        return []
    out = [d for d in ctx.data.all("dispensing") if v.is_regulator or d["pharmacyOrgId"] == v.organizationId]
    out.sort(key=lambda d: d["id"])
    out.sort(key=lambda d: d["dispensedAt"], reverse=True)
    rows = [project("dispensing", d) for d in out]
    if v.is_regulator:  # Stage 7: the regulator sees pseudonymous references only
        rows = [{**x, "patientId": None, "referralId": None} for x in rows]
    return rows


def state_activity(ctx: Ctx) -> list[dict]:
    if not ctx.actor.is_regulator:
        raise ApiError("forbidden", "The heatmap is available to the regulator only.")
    orgs = ordered(ctx.data.all("organizations"))
    alerts_all = ctx.data.all("alerts")
    codes: list[str] = []
    for o in orgs:
        if o["stateCode"] not in codes:
            codes.append(o["stateCode"])
    out = [{"stateCode": c, "stateName": D.STATE_NAMES.get(c, c),
            "alertCount": len([a for a in alerts_all if a["stateCode"] == c]),
            "organizationCount": len([o for o in orgs if o["stateCode"] == c])} for c in codes]
    out.sort(key=lambda s: s["alertCount"], reverse=True)
    return out


def organizations(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    return [project("organizations", o) for o in ordered(ctx.data.all("organizations"))
            if v.is_regulator or o["id"] == v.organizationId]
