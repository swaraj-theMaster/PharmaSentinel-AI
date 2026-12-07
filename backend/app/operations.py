"""Stage 2 operational workflows (Modules A–F), ported from
``frontend/lib/repositories/mock_operations.dart`` to run inside Firestore
transactions.

Every public mutating function has the shape ``op(data, clock, actor, request)``
and is executed by ``service.py`` inside :func:`store.run_transaction`:

1. the idempotency record is read first (same key + same payload → the
   stored original response, no new writes; different payload →
   ``idempotency_conflict``);
2. everything is validated using transactional reads only;
3. all writes are buffered and committed together, including the
   idempotency record. A failure (``ApiError``) commits nothing.

The actor always comes from the verified Firebase ID token + server-side
profile (``auth.py``), never from the request body.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from . import domain as D
from .clock import Clock, date_only, parse_instant
from .errors import ApiError
from .records import project, to_wire
from .store import Data
from .chain import events as L

POLICY_ID = "demo_policy_v1"
IDEMPOTENCY_TTL = timedelta(hours=24)


# ===================================================================== actor


@dataclass(frozen=True)
class Actor:
    uid: str
    role: str
    status: str
    displayName: str = ""
    email: str = ""
    organizationId: str | None = None
    driverId: str | None = None
    isDemoAccount: bool = False

    @property
    def is_regulator(self) -> bool:
        return self.role == "regulator"


# ===================================================================== context


class Ctx:
    """Lookups and side-effect helpers shared by operations and read views."""

    def __init__(self, data: Data, clock: Clock, actor: Actor | None = None) -> None:
        self.data = data
        self.clock = clock
        self.actor = actor
        self._now: datetime | None = None
        self._open_allocs: list[dict] | None = None

    # ---- time
    def now(self) -> datetime:
        """One server timestamp per operation (all records of one commit share it)."""
        if self._now is None:
            self._now = self.clock.now()
        return self._now

    @property
    def today(self) -> datetime:
        return self.clock.peek()

    # ---- lookups
    def get(self, col: str, doc_id: str | None) -> dict | None:
        return self.data.get(col, doc_id) if doc_id else None

    def org(self, oid):
        return self.get("organizations", oid)

    def facility(self, fid):
        return self.get("facilities", fid)

    def facilities_of(self, oid) -> list[dict]:
        if not oid:
            return []
        return sorted(self.data.where("facilities", "organizationId", "==", oid), key=lambda f: f["id"])

    def product(self, pid):
        return self.get("products", pid)

    def batch(self, bid):
        return self.get("batches", bid)

    def package(self, pid):
        return self.get("packages", pid)

    def shipment(self, sid):
        return self.get("shipments", sid)

    def driver(self, did):
        return self.get("drivers", did)

    def truck(self, tid):
        return self.get("trucks", tid)

    def order(self, oid):
        return self.get("orders", oid)

    def order_items(self, order_id: str) -> list[dict]:
        return sorted(self.data.where("order_items", "orderId", "==", order_id), key=lambda i: i.get("lineNo", 0))

    def order_json(self, o: dict) -> dict:
        out = project("orders", o)
        out["items"] = [project("order_items", i) for i in self.order_items(o["id"])]
        return out

    def open_allocations(self) -> list[dict]:
        if self._open_allocs is None:
            self._open_allocs = self.data.where("allocations", "status", "in", sorted(D.ALLOCATION_OPEN))
        return self._open_allocs

    def committed_package_ids(self) -> set[str]:
        ids: set[str] = set()
        for r in self.data.where("reservations", "status", "==", "active"):
            ids.update(r.get("packageIds", []))
        for a in self.open_allocations():
            ids.update(a.get("packageIds", []))
        return ids

    def actor_label(self, v: Actor) -> str:
        if v.role == "driver":
            d = self.driver(v.driverId)
            return d["displayName"] if d else "Driver"
        o = self.org(v.organizationId)
        return o["name"] if o else D.ROLE_LABELS.get(v.role, v.role)

    # ---- writes
    def put(self, col: str, doc: dict, doc_id: str | None = None) -> None:
        self.data.put(col, doc_id or doc.get("id") or doc.get("uid"), doc)

    def event(self, v: Actor, action, entity_type, entity_id, *, org_ids, driver_ids=()) -> str:
        eid = self.data.next_id("EVT", 2)
        seen: list[str] = []
        for o in org_ids:
            if o and o not in seen:
                seen.append(o)
        self.put(
            "audit_logs",
            {
                "id": eid,
                "actorLabel": self.actor_label(v),
                "actorUid": v.uid,
                "action": action,
                "entityType": entity_type,
                "entityId": entity_id,
                "occurredAt": self.now(),
                "organizationIds": seen,
                "driverIds": list(driver_ids),
            },
        )
        return eid

    def notify(self, uid: str, message: str, route: str, alert_id: str | None = None) -> str:
        nid = self.data.next_id("NTF", 2)
        self.put(
            "notifications",
            {
                "id": nid,
                "recipientUid": uid,
                "message": message,
                "targetRoute": route,
                "read": False,
                "createdAt": self.now(),
                "alertId": alert_id,
            },
        )
        return nid

    def notify_org(self, org_id, message, route):
        if not org_id:
            return
        for u in sorted(self.data.where("users", "organizationId", "==", org_id), key=lambda u: u["uid"]):
            self.notify(u["uid"], message, route)

    def notify_driver(self, driver_id, message, route):
        for u in sorted(self.data.where("users", "driverId", "==", driver_id), key=lambda u: u["uid"]):
            self.notify(u["uid"], message, route)

    def notify_regulators(self, message, route):
        for u in sorted(self.data.where("users", "role", "==", "regulator"), key=lambda u: u["uid"]):
            self.notify(u["uid"], message, route)


def require_role(v: Actor, role: str, action: str) -> None:
    if v.role != role:
        raise ApiError("forbidden", f"Only a {D.ROLE_LABELS[role].lower()} account can {action}.")


def eligibility_report(checks: list[dict]) -> dict:
    return {"policyId": POLICY_ID, "eligible": all(c["passed"] for c in checks), "checks": checks}


def _check(cid, label, passed, detail) -> dict:
    return {"id": cid, "label": label, "passed": bool(passed), "detail": detail}


# ===================================================================== idempotency


def _fingerprint(payload: dict) -> str:
    body = {k: v for k, v in payload.items() if k != "clientRequestId"}
    return json.dumps(to_wire(body), sort_keys=True, separators=(",", ":"))


def idempotency_doc_id(operation: str, uid: str, client_request_id: str) -> str:
    key = f"{operation}:{uid}:{client_request_id}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def once(ctx: Ctx, operation: str, payload: dict, body: Callable[[], dict]) -> dict:
    """Persistent idempotency (contract §7.0), inside the caller's transaction."""
    v = ctx.actor
    crid = str(payload.get("clientRequestId") or "").strip()
    if not crid:
        raise ApiError("validation_failed", "The request is missing its request ID (clientRequestId).",
                       {"clientRequestId": "Required."})
    if len(crid) > 100:
        raise ApiError("validation_failed", "clientRequestId must be at most 100 characters.",
                       {"clientRequestId": "At most 100 characters."})
    doc_id = idempotency_doc_id(operation, v.uid, crid)
    fp = _fingerprint(payload)
    hit = ctx.data.get("idempotency_keys", doc_id)
    if hit is not None and hit.get("expiresAt") and hit["expiresAt"] > ctx.clock.peek() - timedelta(0):
        if hit["fingerprint"] != fp:
            raise ApiError("idempotency_conflict", "This request ID was already used for a different request.")
        return hit["response"]
    response = body()
    ctx.data.put(
        "idempotency_keys",
        doc_id,
        {
            "id": doc_id,
            "operation": operation,
            "uid": v.uid,
            "clientRequestId": crid,
            "fingerprint": fp,
            "response": response,
            "createdAt": ctx.now(),
            "expiresAt": ctx.now() + IDEMPOTENCY_TTL,
        },
    )
    return response


# ===================================================================== batch status (§9)


def derive_batch_status(ctx: Ctx, batch: dict) -> str:
    plant = {f["id"] for f in ctx.facilities_of(batch["manufacturerId"])}
    pkgs = ctx.data.where("packages", "batchId", "==", batch["id"])
    if not pkgs:
        return batch["status"]

    def at_plant(p):
        return p["custodianType"] == "facility" and p["custodianId"] in plant

    def towards_warehouse(p):
        if p["custodianType"] != "shipment":
            return False
        s = ctx.shipment(p["custodianId"])
        return bool(s) and s["leg"] == "manufacturer_to_warehouse"

    def at_warehouse(p):
        if p["custodianType"] != "facility":
            return False
        f = ctx.facility(p["custodianId"])
        o = ctx.org(f["organizationId"]) if f else None
        return bool(o) and o["type"] == "warehouse"

    if all(at_plant(p) for p in pkgs):
        return "created"
    if any(not at_plant(p) and not towards_warehouse(p) and not at_warehouse(p) for p in pkgs):
        return "in_distribution"
    if any(at_warehouse(p) for p in pkgs):
        return "at_warehouse"
    return "dispatched"


def refresh_batch(ctx: Ctx, batch_id: str) -> dict | None:
    b = ctx.batch(batch_id)
    if b is None:
        return None
    status = derive_batch_status(ctx, b)
    if status != b["status"]:
        b = {**b, "status": status}
        ctx.put("batches", b)
    return b


# ===================================================================== A. create batch


def _document_ok(d: dict, now: datetime) -> bool:
    # demo_policy_v1: on file, not rejected (Stage 4: also "correction requested", which has
    # status rejected) and not expired. A version replaced by a newer upload no longer counts.
    return (d["status"] not in ("rejected", "expired") and d["expiresAt"] > now
            and not d.get("replacedByDocumentId"))


def _document_check(cid, label, docs, now) -> dict:
    ok = next((d for d in docs if _document_ok(d, now)), None)
    if ok:
        return _check(
            cid, label, True,
            f"{ok['number']} · {D.STATUS_LABELS.get(ok['status'], ok['status'])}. Not verified – accepted by "
            "the demo policy because it is on file and not rejected or expired.",
        )
    current = [d for d in docs if not d.get("replacedByDocumentId")]
    any_doc = current[-1] if current else (docs[0] if docs else None)
    return _check(
        cid, label, False,
        "No document on file. Upload one under Certificates." if any_doc is None
        else f"{any_doc['number']}: {_display_label(any_doc, now)}. It does not count until a valid version is on file.",
    )


def _display_label(d: dict, now: datetime) -> str:
    from .documents import DISPLAY_LABELS, display_status  # local import: documents imports this module

    return DISPLAY_LABELS[display_status(d, now)].lower()


def _doc_kind(d: dict) -> str:
    if d.get("typeCode"):
        return d["typeCode"]
    t = d["type"].lower()
    return "gmp_certificate" if "gmp" in t else "manufacturing_licence" if "manufacturing" in t else t


def batch_eligibility(ctx: Ctx, v: Actor) -> dict:
    org = ctx.org(v.organizationId)
    docs = sorted(ctx.data.where("documents", "ownerId", "==", org["id"]), key=lambda d: d["id"]) if org else []
    plants = ctx.facilities_of(org["id"] if org else None)
    return eligibility_report([
        _check(
            "organization_active", "Organisation account is active",
            bool(org) and org["status"] == "active",
            "No organisation is linked to this account." if org is None
            else f"{org['name']} · {D.STATUS_LABELS.get(org['status'], org['status'])}",
        ),
        _document_check("gmp_on_file", "GMP certificate on file",
                        [d for d in docs if _doc_kind(d) == "gmp_certificate"], ctx.today),
        _document_check("licence_on_file", "Manufacturing licence on file",
                        [d for d in docs if _doc_kind(d) == "manufacturing_licence"], ctx.today),
        _check("plant_registered", "Production facility registered", bool(plants),
               ", ".join(f["name"] for f in plants)),
    ])


def _parse_day(value) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return date_only(value)
    try:
        return date_only(parse_instant(str(value) if "T" in str(value) else f"{value}T00:00:00Z"))
    except ValueError:
        return None


def create_batch(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "manufacturer", "create batches")

    def body():
        elig = batch_eligibility(ctx, v)
        if not elig["eligible"]:
            failed = [c["label"].lower() for c in elig["checks"] if not c["passed"]]
            raise ApiError("not_eligible",
                           "Your organisation does not meet the demo eligibility policy: " + ", ".join(failed) + ".")
        product = ctx.product(req.get("productId") or None)
        if product is not None and product["manufacturerId"] != v.organizationId:
            raise ApiError("forbidden", "This product belongs to another manufacturer.",
                           {"productId": "Choose one of your own products."})
        mfg = _parse_day(req.get("manufacturedOn"))
        exp = _parse_day(req.get("expiresOn"))
        cartons = [int(x) for x in req.get("cartonUnits") or []]
        from . import catalogue as CAT

        product_spec = CAT.batch_product_rules(ctx, v, product, cartons)   # Stage 11: active + spec snapshot
        errors = D.validate_batch_fields(
            product=product, batch_number=req.get("batchNumber", ""), manufactured_on=mfg,
            expires_on=exp, total_units=req.get("totalUnits"), carton_units=cartons, today=ctx.today,
        )
        number = D.normalize_batch_number(req.get("batchNumber", ""))
        # Batch-number uniqueness (per manufacturer, case-insensitive): a key document
        # read and created in this transaction, plus a query as a second check.
        uniq_id = unique_batch_key(v.organizationId, number)
        dup_key = ctx.data.get("unique_keys", uniq_id) if number else None
        dup = None
        if number:
            dup = next((b for b in ctx.data.where("batches", "manufacturerId", "==", v.organizationId)
                        if D.normalize_batch_number(b["batchNumber"]) == number), None)
        if dup_key is not None or dup is not None:
            dup_id = dup["id"] if dup else dup_key.get("batchId")
            errors["batchNumber"] = (f"You already have a batch with number {number} ({dup_id}). Use a new number.")
        if errors:
            if dup_key is not None or dup is not None:
                code = "duplicate_batch_number"
            elif "cartonUnits" in errors and "must match" in errors["cartonUnits"]:
                code = "quantity_mismatch"
            elif product is None and req.get("productId"):
                code = "product_not_found"
            else:
                code = "validation_failed"
            raise ApiError(code, next(iter(errors.values())), errors)

        plant = ctx.facilities_of(v.organizationId)[0]
        now = ctx.now()
        batch_id = ctx.data.next_id("BAT", 2)
        packages = []
        for units in cartons:
            pid = ctx.data.next_id("PKG", 3)
            packages.append({
                "id": pid, "batchId": batch_id, "qrId": f"QR-{pid}", "initialUnits": units,
                "remainingUnits": units, "ownerOrgId": v.organizationId, "custodianType": "facility",
                "custodianId": plant["id"], "state": "available",
                "ledgerStatus": "not_integrated", "ledgerTxRef": None, "createdAt": now,
            })
        batch = {
            "id": batch_id, "productId": product["id"], "manufacturerId": v.organizationId,
            "batchNumber": number, "manufacturedAt": mfg, "expiresAt": exp,
            "totalUnits": int(req["totalUnits"]), "cartonCount": len(packages), "status": "created",
            "plannedWarehouseFacilityId": None, "qrPayload": batch_id,
            "ledgerStatus": "not_integrated", "ledgerTxRef": None, "createdAt": now, "createdBy": v.uid,
            "productSpec": product_spec,   # Stage 11: immutable specification used for this batch
        }
        ctx.put("batches", batch)
        for p in packages:
            ctx.put("packages", p)
            ctx.put("qr_registry", {"id": p["qrId"], "qrId": p["qrId"], "packageId": p["id"],
                                    "batchId": batch_id, "createdAt": now}, p["qrId"])
        ctx.put("unique_keys", {"id": uniq_id, "kind": "batch_number", "organizationId": v.organizationId,
                                "batchNumber": number, "batchId": batch_id, "createdAt": now}, uniq_id)
        event_id = ctx.event(
            v,
            f"Created batch {batch_id} ({number}): {D.format_count(batch['totalUnits'])} units of "
            f"{product['name']} in {D.plural(len(packages), 'carton')}",
            "batch", batch_id, org_ids=[v.organizationId],
        )
        L.record_batch_created(ctx, batch, packages, plant["id"], event_id)  # Stage 8 outbox (same commit)
        ctx.notify(v.uid, f"Batch {batch_id} created with {D.plural(len(packages), 'carton')}. It is ready to dispatch.",
                   f"/manufacturer/batches/{batch_id}")
        return {
            "batch": project("batches", batch),
            "packages": [project("packages", p) for p in packages],
            "productionFacilityId": plant["id"],
            "auditEventId": event_id,
        }

    return once(ctx, "create_batch", req, body)


def unique_batch_key(org_id: str | None, number: str) -> str:
    safe = number.replace("/", "%2F")
    return f"batch_number__{org_id}__{safe}"


# ===================================================================== B. dispatch


def warehouse_destinations(ctx: Ctx, manufacturer_org: str | None) -> list[dict]:
    out = []
    for link in sorted(ctx.data.where("supply_links", "sellerOrgId", "==", manufacturer_org or "-"),
                       key=lambda l: l.get("id", "")):
        if not link.get("active", True):
            continue
        buyer = ctx.org(link["buyerOrgId"])
        if buyer and buyer["type"] == "warehouse":
            # Stage 11: an organisation can mark its facility inactive – it never receives new dispatches
            out.extend(f for f in ctx.facilities_of(buyer["id"]) if f.get("status", "active") != "inactive")
    return out


def cartons_at_plant(ctx: Ctx, b: dict) -> list[dict]:
    plant = {f["id"] for f in ctx.facilities_of(b["manufacturerId"])}
    return sorted(
        (p for p in ctx.data.where("packages", "batchId", "==", b["id"])
         if p["custodianType"] == "facility" and p["custodianId"] in plant
         and p["state"] == "available" and D.is_full(p)),
        key=lambda p: p["id"],
    )


def dispatch_options(ctx: Ctx) -> dict:
    v = ctx.actor
    require_role(v, "manufacturer", "dispatch batches")
    candidates = []
    for b in ctx.data.where("batches", "manufacturerId", "==", v.organizationId or "-"):
        if D.is_expired_at(b, ctx.today):
            continue
        cartons = cartons_at_plant(ctx, b)
        if not cartons:
            continue
        candidates.append({"batch": project("batches", b), "product": project("products", ctx.product(b["productId"])),
                           "cartonsAtPlant": [project("packages", p) for p in cartons]})
    candidates.sort(key=lambda c: c["batch"]["id"], reverse=True)
    return {"batches": candidates,
            "destinations": [project("facilities", f) for f in warehouse_destinations(ctx, v.organizationId)]}


def dispatch(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "manufacturer", "dispatch batches")

    def body():
        batch = ctx.batch(req.get("batchId"))
        if batch is None:
            raise ApiError("not_found", "Batch not found.")
        if batch["manufacturerId"] != v.organizationId:
            raise ApiError("forbidden", "You can only dispatch your own batches.")
        if D.is_expired_at(batch, ctx.today):
            raise ApiError("batch_expired", "This batch has expired and cannot be dispatched.")
        destination = ctx.facility(req.get("destinationFacilityId"))
        allowed = {f["id"] for f in warehouse_destinations(ctx, v.organizationId)}
        if destination is None or destination["id"] not in allowed:
            raise ApiError("unauthorized_destination", "Choose one of your linked warehouses as the destination.",
                           {"destinationFacilityId": "Choose a linked warehouse."})
        ids = list(req.get("packageIds") or [])
        if not ids:
            raise ApiError("validation_failed", "Select at least one carton to dispatch.",
                           {"packageIds": "Select at least one carton."})
        if len(set(ids)) != len(ids):
            raise ApiError("duplicate_carton", "The same carton was selected twice.")
        at_plant = {p["id"] for p in cartons_at_plant(ctx, batch)}
        for pid in ids:
            p = ctx.package(pid)
            if p is None or p["batchId"] != batch["id"]:
                raise ApiError("unexpected_carton", f"Carton {pid} does not belong to batch {batch['id']}.")
            if pid not in at_plant:
                raise ApiError("already_dispatched",
                               f"Carton {pid} has already left your plant or is not available. "
                               "A carton can only be dispatched once.")
        now = ctx.now()
        sid = ctx.data.next_id("SHP", 2)
        source = ctx.facility(ctx.package(ids[0])["custodianId"])
        shipment = {
            "id": sid, "leg": "manufacturer_to_warehouse", "sourceFacilityId": source["id"],
            "destinationFacilityId": destination["id"], "status": "in_transit", "packageIds": sorted(ids),
            "receivedPackageIds": [], "orderId": None, "allocationId": None, "driverId": None, "truckId": None,
            "dispatchedAt": now, "expectedAt": now + timedelta(days=1), "receivedAt": None, "createdBy": v.uid,
            "ledgerStatus": "not_integrated", "ledgerTxRef": None,
            "supplyAuthorization": supply_authorization(ctx, v.organizationId, destination["organizationId"]),
        }
        ctx.put("shipments", shipment)
        units = 0
        for pid in sorted(ids):
            p = ctx.package(pid)
            units += p["remainingUnits"]
            ctx.put("packages", {**p, "custodianType": "shipment", "custodianId": sid, "state": "in_transit"})
            ctx.put("shipment_items", shipment_item(sid, p, now), f"{sid}_{pid}")
        updated_batch = refresh_batch(ctx, batch["id"])
        audit_id = ctx.event(
            v,
            f"Dispatched {D.plural(len(ids), 'carton')} of {batch['id']} ({D.format_count(units)} units) to "
            f"{destination['name']} – shipment {sid}",
            "shipment", sid, org_ids=[v.organizationId, destination["organizationId"]],
        )
        L.record_dispatch(ctx, shipment, [ctx.package(pid) for pid in sorted(ids)], v.organizationId,
                          destination["organizationId"], audit_id)
        ctx.notify_org(
            destination["organizationId"],
            f"Incoming shipment {sid} from {source['name']}: {D.plural(len(ids), 'carton')} of {batch['id']}. "
            "Scan the cartons to confirm receipt.",
            f"/warehouse/incoming/{sid}/receive",
        )
        return {"shipment": project("shipments", shipment), "batchStatus": updated_batch["status"],
                "batch": project("batches", updated_batch)}

    return once(ctx, "dispatch", req, body)


def shipment_item(shipment_id: str, p: dict, now: datetime) -> dict:
    return {"id": f"{shipment_id}_{p['id']}", "shipmentId": shipment_id, "packageId": p["id"],
            "batchId": p["batchId"], "units": p["remainingUnits"], "status": "expected",
            "addedAt": now, "receivedAt": None, "receivedBy": None}


# ===================================================================== C. scan + receipt


def receivable_shipment(ctx: Ctx, shipment_id: str) -> dict:
    v = ctx.actor
    require_role(v, "warehouse", "receive warehouse shipments")
    s = ctx.shipment(shipment_id)
    if s is None:
        raise ApiError("not_found", "Shipment not found.")
    own = {f["id"] for f in ctx.facilities_of(v.organizationId)}
    if s["destinationFacilityId"] not in own:
        raise ApiError("forbidden", "This shipment is not addressed to your warehouse.")
    if s["leg"] != "manufacturer_to_warehouse":
        raise ApiError("not_receivable", "Only manufacturer → warehouse shipments are received here in Stage 2.")
    if s["status"] == "received":
        raise ApiError("already_received", "This shipment has already been fully received. Stock was credited once.")
    if s["status"] not in D.RECEIVABLE:
        raise ApiError("not_receivable",
                       f'A shipment that is "{D.SHIPMENT_LABELS.get(s["status"], s["status"])}" cannot be received.')
    return s


def outstanding(s: dict) -> list[str]:
    """Manifest cartons still owed: not received and (Stage 11) without an authorised loss disposition."""
    done = set(s.get("receivedPackageIds") or []) | set(s.get("writtenOffPackageIds") or [])
    return [pid for pid in s["packageIds"] if pid not in done]


def _session(ctx: Ctx, s: dict) -> dict:
    return ctx.data.get("scan_sessions", s["id"]) or {
        "shipmentId": s["id"], "facilityId": s["destinationFacilityId"], "sessionId": None,
        "scannedPackageIds": [],
    }


def session_json(ctx: Ctx, sess: dict) -> dict:
    attempts = []
    if sess.get("sessionId"):
        events = sorted(ctx.data.where("scan_events", "sessionId", "==", sess["sessionId"]), key=lambda e: e["id"])
        attempts = [{k: e.get(k) for k in ("code", "outcome", "message", "at", "packageId")} for e in events]
    return {"shipmentId": sess["shipmentId"], "facilityId": sess["facilityId"],
            "scannedPackageIds": list(sess.get("scannedPackageIds") or []), "attempts": attempts}


def receipt_view(ctx: Ctx, shipment_id: str) -> dict | None:
    v = ctx.actor
    s = ctx.shipment(shipment_id)
    if s is None:
        return None
    own = {f["id"] for f in ctx.facilities_of(v.organizationId)}
    if not v.is_regulator and s["destinationFacilityId"] not in own:
        return None
    reason = None
    if v.is_regulator:
        reason = "The regulator can view receipts but not confirm them."
    else:
        try:
            receivable_shipment(ctx, shipment_id)
        except ApiError as e:
            reason = e.message
    sess = _session(ctx, s)
    scanned = set(sess.get("scannedPackageIds") or [])
    expected = []
    for pid in outstanding(s):
        p = ctx.package(pid)
        expected.append({"package": project("packages", p), "batch": project("batches", ctx.batch(p["batchId"])),
                         "scanned": pid in scanned})
    return {
        "shipment": project("shipments", s),
        "source": project("facilities", ctx.facility(s["sourceFacilityId"])),
        "destination": project("facilities", ctx.facility(s["destinationFacilityId"])),
        "expected": expected,
        "alreadyReceived": list(s.get("receivedPackageIds") or []),
        "session": session_json(ctx, sess),
        "receivable": reason is None,
        "notReceivableReason": reason,
    }


def find_package_by_code(ctx: Ctx, code: str) -> dict | None:
    qr = ctx.data.get("qr_registry", code)
    if qr is not None:
        return ctx.package(qr["packageId"])
    return ctx.package(code)


def record_scan(ctx: Ctx, req: dict) -> dict:
    """Scanning needs no idempotency key: it is naturally de-duplicated (§7.3)."""
    s = receivable_shipment(ctx, req.get("shipmentId"))
    code = str(req.get("code") or "").strip().upper()
    if not code:
        raise ApiError("validation_failed", "Type or scan a carton code first.",
                       {"code": "Enter a carton code, e.g. QR-PKG-013."})
    pkg = find_package_by_code(ctx, code)
    sess = _session(ctx, s)
    scanned = list(sess.get("scannedPackageIds") or [])
    if pkg is None:
        outcome, msg = "unknown_code", f'"{code}" is not a known carton code. Check the label and try again.'
    elif pkg["id"] in (s.get("receivedPackageIds") or []):
        outcome, msg = "already_received", f"{pkg['id']} was already received in an earlier confirmation."
    elif pkg["id"] not in s["packageIds"]:
        outcome, msg = ("unexpected_carton",
                        f"{pkg['id']} is not part of shipment {s['id']}. Put it aside – it belongs to a different "
                        "shipment or location.")
    elif pkg["id"] in scanned:
        outcome, msg = "duplicate_scan", f"{pkg['id']} was already scanned. Each carton is counted once."
    else:
        outcome, msg = "accepted", f"{pkg['id']} matched."
    now = ctx.now()
    if not sess.get("sessionId"):
        sess = {**sess, "sessionId": ctx.data.next_id("SCS", 3), "startedAt": now, "startedBy": ctx.actor.uid}
    if outcome == "accepted":
        scanned.append(pkg["id"])
    sess = {**sess, "scannedPackageIds": scanned, "updatedAt": now}
    ctx.data.put("scan_sessions", s["id"], {**sess, "id": s["id"]})
    eid = ctx.data.next_id("SCN", 4)
    attempt = {"code": code, "outcome": outcome, "message": msg, "at": now, "packageId": pkg["id"] if pkg else None}
    ctx.data.put("scan_events", eid, {**attempt, "id": eid, "sessionId": sess["sessionId"], "shipmentId": s["id"],
                                      "facilityId": s["destinationFacilityId"], "scannedBy": ctx.actor.uid})
    session = session_json(ctx, sess)
    # The new event is in the overlay (transaction) or memory store, so it is included.
    return {"attempt": attempt, "session": session}


def clear_scans(ctx: Ctx, shipment_id: str) -> dict:
    s = receivable_shipment(ctx, shipment_id)
    ctx.data.delete("scan_sessions", s["id"])
    return session_json(ctx, {"shipmentId": s["id"], "facilityId": s["destinationFacilityId"],
                              "sessionId": None, "scannedPackageIds": []})


def confirm_receipt(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "warehouse", "receive warehouse shipments")

    def body():
        s = receivable_shipment(ctx, req.get("shipmentId"))
        sess = _session(ctx, s)
        out = outstanding(s)
        scanned_set = set(sess.get("scannedPackageIds") or [])
        scanned = [pid for pid in out if pid in scanned_set]
        if not scanned:
            raise ApiError("nothing_scanned", "Scan at least one carton before confirming the receipt.")
        missing = [pid for pid in out if pid not in scanned]
        if missing and not req.get("acceptPartial"):
            raise ApiError("partial_not_confirmed",
                           f"{D.plural(len(missing), 'carton')} not scanned yet. Scan them, or confirm a partial receipt.")
        now = ctx.now()
        destination = ctx.facility(s["destinationFacilityId"])
        units = 0
        batch_ids: list[str] = []
        for pid in scanned:
            p = ctx.package(pid)
            b = ctx.batch(p["batchId"])
            units += p["remainingUnits"]
            if b["id"] not in batch_ids:
                batch_ids.append(b["id"])
            # Custody AND ownership pass to the warehouse on confirmed receipt.
            ctx.put("packages", {**p, "ownerOrgId": destination["organizationId"], "custodianType": "facility",
                                 "custodianId": destination["id"],
                                 "state": "expired" if D.is_expired_at(b, now) else "available"})
            item = ctx.data.get("shipment_items", f"{s['id']}_{pid}") or shipment_item(s["id"], p, now)
            ctx.data.put("shipment_items", f"{s['id']}_{pid}",
                         {**item, "status": "received", "receivedAt": now, "receivedBy": v.uid})
        received = list(s.get("receivedPackageIds") or []) + scanned
        updated = {**s, "status": "received" if not missing else "partially_received",
                   "receivedAt": now, "receivedPackageIds": received}
        ctx.put("shipments", updated)
        ctx.data.delete("scan_sessions", s["id"])
        for bid in batch_ids:
            refresh_batch(ctx, bid)
        source = ctx.facility(s["sourceFacilityId"])
        alert_id = None
        if missing:
            alert_id = ctx.data.next_id("ALT", 2)
            ctx.put("alerts", {
                "id": alert_id,
                "title": f"Partial receipt: {D.plural(len(missing), 'carton')} missing from {s['id']}",
                "description": (f"{destination['name']} confirmed {len(scanned)} of {len(out)} expected cartons. "
                                f"Not scanned: {', '.join(missing)}. They remain recorded as in transit until "
                                "found or investigated."),
                "category": "scan_mismatch", "severity": "medium", "status": "open", "entityType": "shipment",
                "entityId": s["id"], "organizationIds": [source["organizationId"], destination["organizationId"]],
                "driverIds": [], "stateCode": destination["stateCode"], "raisedAt": now,
                "dedupeKey": f"scan_mismatch:{s['id']}:{len(received)}",
            })
        note = str(req.get("note") or "").strip()
        suffix = "" if not note else f" – note: {note}"
        audit_id = ctx.event(
            v,
            (f"Received {s['id']}: {D.plural(len(scanned), 'carton')} ({D.format_count(units)} units) scanned and "
             f"credited to inventory{suffix}") if not missing else
            (f"Partially received {s['id']}: {len(scanned)} of {len(out)} cartons credited, "
             f"{len(missing)} missing{suffix}"),
            "shipment", s["id"], org_ids=[source["organizationId"], destination["organizationId"]],
        )
        L.record_warehouse_receipt(ctx, updated, [ctx.package(pid) for pid in scanned], missing,
                                   destination["organizationId"], destination["id"], source["organizationId"], audit_id)
        ctx.notify_org(
            source["organizationId"],
            f"{destination['name']} received shipment {s['id']} ({D.plural(len(scanned), 'carton')})." if not missing
            else (f"{destination['name']} received only {len(scanned)} of {len(out)} cartons of {s['id']}. "
                  f"{D.plural(len(missing), 'carton')} reported missing."),
            "/manufacturer/transport",
        )
        if missing:
            ctx.notify_regulators(f"Scan mismatch: {s['id']} was partially received at {destination['name']}.",
                                  "/regulator/alerts")
        from . import jobs as J

        J.add_in_txn(ctx, "graph", s_id_for_job(req), "warehouse_receipt")   # Stage 10: durable graph refresh
        return {"shipment": project("shipments", updated), "receivedPackageIds": scanned,
                "missingPackageIds": missing, "creditedUnits": units, "alertId": alert_id}

    return once(ctx, "confirm_receipt", req, body)


# ===================================================================== D. purchase request


def candidates_at(ctx: Ctx, facility_id: str, product_id: str) -> list[D.Candidate]:
    out = []
    for p in ctx.data.where("packages", "custodianId", "==", facility_id):
        if p["custodianType"] != "facility":
            continue
        b = ctx.batch(p["batchId"])
        if b and b["productId"] == product_id:
            out.append(D.Candidate(p, b))
    return out


def fefo(ctx: Ctx, facility_id: str, product_id: str, units: int) -> D.FefoSelection:
    return D.select_fefo(candidates_at(ctx, facility_id, product_id), units, ctx.today, ctx.committed_package_ids())


def seller_facility(ctx: Ctx, org_id: str) -> dict | None:
    f = ctx.facilities_of(org_id)
    return f[0] if f else None


# Stage 7: who buys from whom (one generic purchase/review flow for both legs).
BUYER_SELLER = {"distributor": "warehouse", "pharmacy": "distributor"}
SELLER_LEG = {"warehouse": "warehouse_to_distributor", "distributor": "distributor_to_pharmacy"}


def require_buyer(v: Actor) -> str:
    if v.role not in BUYER_SELLER:
        raise ApiError("forbidden", "Only distributors and pharmacies place purchase requests.")
    return BUYER_SELLER[v.role]


def s_id_for_job(req: dict) -> str:
    return str(req.get("shipmentId") or "unknown").strip().upper()


def supply_authorization(ctx: Ctx, seller_org: str, buyer_org: str) -> dict | None:
    """Stage 10 (Module U): which ACTIVE supply link authorised this transfer at the time of the operation."""
    for link in ctx.data.where("supply_links", "sellerOrgId", "==", seller_org or "-"):
        if link.get("buyerOrgId") == buyer_org and link.get("active", True):
            return {"linkId": link.get("id") or f"{seller_org}__{buyer_org}", "sellerOrgId": seller_org,
                    "buyerOrgId": buyer_org, "basis": "active_supply_link_at_operation", "checkedAt": ctx.now(),
                    "version": "auth-1"}
    return None


def require_supplier(ctx: Ctx, seller_org_id: str) -> dict:
    v = ctx.actor
    seller_type = require_buyer(v)
    seller = ctx.org(seller_org_id)
    linked = any(l.get("active", True) and l["buyerOrgId"] == v.organizationId
                 for l in ctx.data.where("supply_links", "sellerOrgId", "==", seller_org_id or "-"))
    if seller is None or seller["type"] != seller_type or not linked:
        raise ApiError("unauthorized_supplier",
                       f"You are not set up to order from this supplier. Choose one of your linked {seller_type}s.",
                       {"sellerOrgId": f"Choose a linked {seller_type}."})
    return seller


def supplier_options(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    seller_type = require_buyer(v)
    out = []
    links = sorted(ctx.data.where("supply_links", "buyerOrgId", "==", v.organizationId or "-"),
                   key=lambda l: l.get("id", ""))
    for link in links:
        if not link.get("active", True):
            continue
        seller = ctx.org(link["sellerOrgId"])
        if seller is None or seller["type"] != seller_type:
            continue
        facility = seller_facility(ctx, seller["id"])
        if facility is None:
            continue
        products = []
        for product in sorted(ctx.data.all("products"), key=lambda p: p["id"]):
            sel = fefo(ctx, facility["id"], product["id"], 0)
            if not sel.eligible:
                continue
            products.append({"product": project("products", product), "availableUnits": sel.eligible_units,
                             "availableCartons": len(sel.eligible),
                             "cartonSizes": sorted({c.package["remainingUnits"] for c in sel.eligible})})
        out.append({"organization": project("organizations", seller), "facility": project("facilities", facility),
                    "products": products})
    return out


def quote(ctx: Ctx, seller_org_id: str, product_id: str, units: int) -> dict:
    require_supplier(ctx, seller_org_id)
    facility = seller_facility(ctx, seller_org_id)
    sel = fefo(ctx, facility["id"], product_id, units)
    opts = D.whole_carton_options(sel.eligible, units)
    q = {"productId": product_id, "requestedUnits": units, "availableUnits": sel.eligible_units, **opts}
    q["exact"] = units > 0 and q["lowerUnits"] == units
    q["exceedsStock"] = units > q["availableUnits"]
    return q


def create_purchase_request(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_buyer(v)

    def body():
        seller = require_supplier(ctx, req.get("sellerOrgId"))
        items = req.get("items") or []
        if len(items) != 1:
            raise ApiError("validation_failed", "Stage 2 supports exactly one product per request.")
        item = items[0]
        product = ctx.product(item.get("productId"))
        if product is None:
            raise ApiError("product_not_found", "Choose a product from the list.", {"productId": "Choose a product."})
        units = int(item.get("requestedUnits") or 0)
        if units <= 0:
            raise ApiError("validation_failed", "Enter a quantity greater than zero.",
                           {"requestedUnits": "Must be greater than zero."})
        if units > D.MAX_UNITS:
            raise ApiError("validation_failed", f"Demo limit: at most {D.MAX_UNITS} units per request.",
                           {"requestedUnits": "Too large for the demo."})
        q = quote(ctx, seller["id"], product["id"], units)
        if q["availableUnits"] == 0:
            raise ApiError("insufficient_stock",
                           f"{seller['name']} has no available stock of {product['name']} right now.")
        if q["exceedsStock"]:
            raise ApiError("insufficient_stock",
                           f"Only {D.format_count(q['availableUnits'])} units of {product['name']} are available. "
                           "Request that amount or less.",
                           {"requestedUnits": f"At most {D.format_count(q['availableUnits'])} units."})
        if not q["exact"]:
            options = []
            if q["lowerUnits"] > 0:
                options.append(f"{D.format_count(q['lowerUnits'])} units ({D.plural(q['lowerCartons'], 'carton')})")
            if q["higherUnits"] is not None:
                options.append(f"{D.format_count(q['higherUnits'])} units ({D.plural(q['higherCartons'], 'carton')})")
            choice = " or ".join(options)
            raise ApiError("quantity_not_whole_cartons",
                           f"Cartons are shipped whole and never split, so {D.format_count(units)} units cannot be "
                           f"supplied exactly. Choose {choice}.",
                           {"requestedUnits": f"Choose {choice}."})
        dest = [f for f in ctx.facilities_of(v.organizationId) if f.get("status", "active") != "inactive"]  # Stage 11
        if not dest:
            raise ApiError("validation_failed", "Your organisation has no active delivery facility.")
        now = ctx.now()
        oid = ctx.data.next_id("ORD", 2)
        order = {"id": oid, "buyerOrgId": v.organizationId, "sellerOrgId": seller["id"],
                 "destinationFacilityId": dest[0]["id"], "status": "pending", "requestedAt": now,
                 "acceptedAt": None, "requestedBy": v.uid, "decidedBy": None, "decisionNote": None,
                 "reservationId": None, "itemCount": 1, "ledgerStatus": "not_integrated", "ledgerTxRef": None,
                 "supplyAuthorization": supply_authorization(ctx, seller["id"], v.organizationId)}
        line = {"id": f"{oid}-1", "orderId": oid, "lineNo": 1, "productId": product["id"],
                "requestedUnits": units, "approvedUnits": 0, "receivedUnits": 0}
        ctx.put("orders", order)
        ctx.put("order_items", line)
        ctx.event(v, f"Requested {D.format_count(units)} units of {product['name']} from {seller['name']} ({oid})",
                  "order", oid, org_ids=[v.organizationId, seller["id"]])
        ctx.notify_org(seller["id"],
                       f"New purchase request {oid} from {ctx.org(v.organizationId)['name']}: "
                       f"{D.format_count(units)} units of {product['name']}.",
                       f"/warehouse/orders/{oid}" if seller["type"] == "warehouse" else f"/distributor/sales/{oid}")
        from . import jobs as J

        J.add_in_txn(ctx, "order", oid, "purchase_request")          # Stage 10: durable, same transaction
        out = project("orders", order)
        out["items"] = [project("order_items", line)]
        return {"order": out}

    return once(ctx, "create_order", req, body)


def order_view(ctx: Ctx, order_id: str) -> dict | None:
    v = ctx.actor
    o = ctx.order(order_id)
    if o is None:
        return None
    if not v.is_regulator and v.organizationId not in (o["buyerOrgId"], o["sellerOrgId"]):
        return None
    return {"order": ctx.order_json(o), "buyer": project("organizations", ctx.org(o["buyerOrgId"])),
            "seller": project("organizations", ctx.org(o["sellerOrgId"])),
            "destination": project("facilities", ctx.facility(o["destinationFacilityId"]))}


# ===================================================================== E. FEFO reservation


def seller_order(ctx: Ctx, order_id: str) -> dict:
    v = ctx.actor
    o = ctx.order(order_id)
    if o is None:
        raise ApiError("not_found", "Request not found.")
    if not v.is_regulator and o["sellerOrgId"] != v.organizationId:
        raise ApiError("forbidden", "Only the supplier of this request can review it.")
    return o


def _planned(ctx: Ctx, p: dict) -> dict:
    b = ctx.batch(p["batchId"])
    return {"packageId": p["id"], "batchId": b["id"], "batchNumber": b["batchNumber"], "expiresAt": b["expiresAt"],
            "units": p["initialUnits"]}


def _plan_json(o_id, item, facility_id, cartons, eligible_units, excluded) -> dict:
    planned_units = sum(c["units"] for c in cartons)
    requested = item["requestedUnits"]
    outcome = "none" if planned_units == 0 else ("full" if planned_units == requested else "partial")
    return {"orderId": o_id, "productId": item["productId"], "facilityId": facility_id, "requestedUnits": requested,
            "plannedUnits": planned_units, "outcome": outcome, "cartons": cartons, "eligibleUnits": eligible_units,
            "excluded": excluded}


def reservation_plan(ctx: Ctx, order_id: str) -> dict:
    o = seller_order(ctx, order_id)
    item = ctx.order_items(o["id"])[0]
    facility = seller_facility(ctx, o["sellerOrgId"])
    if o["status"] != "pending":
        rsv = ctx.get("reservations", o.get("reservationId"))
        cartons = [_planned(ctx, ctx.package(pid)) for pid in (rsv or {}).get("packageIds", [])]
        return _plan_json(o["id"], item, facility["id"], cartons, 0, [])
    sel = fefo(ctx, facility["id"], item["productId"], item["requestedUnits"])
    return _plan_json(
        o["id"], item, facility["id"], [_planned(ctx, c.package) for c in sel.selected], sel.eligible_units,
        [{"packageId": c.package["id"], "batchId": c.batch["id"], "reason": r} for c, r in sel.excluded],
    )


def review_order(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    if v.role not in SELLER_LEG:
        raise ApiError("forbidden", "Only warehouses and distributors review purchase requests.")

    def body():
        o = seller_order(ctx, req.get("orderId"))
        if o["status"] != "pending":
            raise ApiError("already_reviewed",
                           f"This request has already been reviewed (status: {D.ORDER_LABELS.get(o['status'])}). "
                           "Nothing was changed.")
        item = ctx.order_items(o["id"])[0]
        product = ctx.product(item["productId"])
        buyer, seller = ctx.org(o["buyerOrgId"]), ctx.org(o["sellerOrgId"])
        if req.get("decision") == "reject":
            reason = str(req.get("reason") or "").strip()
            if len(reason) < 5:
                raise ApiError("validation_failed",
                               "Tell the buyer why the request is rejected (at least 5 characters).",
                               {"reason": "At least 5 characters."})
            updated = {**o, "status": "rejected", "decidedBy": v.uid, "decisionNote": reason, "decidedAt": ctx.now()}
            ctx.put("orders", updated)
            ctx.event(v, f"Rejected request {o['id']} from {buyer['name']}: {reason}", "order", o["id"],
                      org_ids=[o["sellerOrgId"], o["buyerOrgId"]])
            ctx.notify_org(o["buyerOrgId"], f"Your request {o['id']} was rejected by {seller['name']}: {reason}",
                           f"/{buyer['type']}/orders")
            return {"order": ctx.order_json(updated), "reservationId": None, "transportRequestId": None,
                    "reservation": None, "transportRequest": None}
        if req.get("decision") != "accept":
            raise ApiError("validation_failed", "decision must be accept or reject.", {"decision": "accept or reject"})

        # The plan is recomputed here, inside the transaction, from locked reads.
        plan = reservation_plan(ctx, o["id"])
        planned_ids = [c["packageId"] for c in plan["cartons"]]
        if plan["outcome"] == "none":
            raise ApiError("insufficient_stock",
                           "There is no eligible stock for this request. Reject it with a reason instead.")
        if planned_ids != list(req.get("plannedPackageIds") or []):
            raise ApiError("plan_changed",
                           "Stock changed since you opened this request. Please check the updated recommendation.")
        if plan["outcome"] == "partial" and not req.get("acceptPartial"):
            raise ApiError("partial_not_confirmed",
                           f"Only {D.format_count(plan['plannedUnits'])} of {D.format_count(plan['requestedUnits'])} "
                           "units can be supplied. Confirm the partial acceptance or reject the request.")
        committed = ctx.committed_package_ids()
        if any(pid in committed for pid in planned_ids):
            raise ApiError("already_reserved", "One of these cartons is already reserved. Nothing was changed.")

        now = ctx.now()
        facility = ctx.facility(plan["facilityId"])
        cold = False
        for pid in planned_ids:
            p = ctx.package(pid)
            ctx.put("packages", {**p, "state": "reserved"})
            b = ctx.batch(p["batchId"])
            # Stage 11: the batch's recorded specification wins (product edits never change existing stock)
            if ((b.get("productSpec") or {}).get("storageProfileId")
                    or (ctx.product(b["productId"]) or {}).get("storageProfileId")) == D.COLD_PROFILE:
                cold = True
        rsv = {"id": ctx.data.next_id("RSV", 2), "orderId": o["id"], "facilityId": facility["id"],
               "packageIds": planned_ids, "units": plan["plannedUnits"], "status": "active", "createdAt": now,
               "createdBy": v.uid, "ledgerStatus": "not_integrated", "ledgerTxRef": None}
        ctx.put("reservations", rsv)
        partial = plan["outcome"] == "partial"
        updated = {**o, "status": "accepted", "acceptedAt": now, "decidedBy": v.uid, "reservationId": rsv["id"],
                   "decisionNote": (f"Partially accepted: {D.format_count(plan['plannedUnits'])} of "
                                    f"{D.format_count(plan['requestedUnits'])} units (whole cartons, FEFO order).")
                   if partial else None}
        ctx.put("orders", updated)
        ctx.put("order_items", {**item, "approvedUnits": plan["plannedUnits"]})
        dest = ctx.facility(o["destinationFacilityId"])
        request = {"id": ctx.data.next_id("TRQ", 2), "orderId": o["id"], "sourceFacilityId": facility["id"],
                   "destinationFacilityId": o["destinationFacilityId"], "totalCartons": len(planned_ids),
                   "remainingCartons": len(planned_ids), "status": "open", "createdAt": now,
                   "packageIds": planned_ids, "requiresColdChain": cold, "leg": SELLER_LEG[seller["type"]],
                   "reservationId": rsv["id"], "ledgerStatus": "not_integrated", "ledgerTxRef": None}
        ctx.put("transport_requests", request)
        ctx.event(v, f"Accepted {o['id']}: reserved {D.plural(len(planned_ids), 'carton')} "
                     f"({D.format_count(plan['plannedUnits'])} units of {product['name']}) in FEFO order"
                     f"{' – partial' if partial else ''}",
                  "order", o["id"], org_ids=[o["sellerOrgId"], o["buyerOrgId"]])
        ctx.event(v, f"Opened transport request {request['id']}: {D.plural(request['totalCartons'], 'carton')} from "
                     f"{facility['name']} to {dest['name']}",
                  "transport_request", request["id"], org_ids=[o["sellerOrgId"], o["buyerOrgId"]])
        ctx.notify_org(
            o["buyerOrgId"],
            (f"Your request {o['id']} was partly accepted: {D.format_count(plan['plannedUnits'])} of "
             f"{D.format_count(plan['requestedUnits'])} units reserved.") if partial else
            (f"Your request {o['id']} was accepted: {D.format_count(plan['plannedUnits'])} units reserved. "
             "A driver will be assigned next."),
            f"/{buyer['type']}/orders",
        )
        for d in sorted(ctx.data.all("drivers"), key=lambda d: d["id"]):
            if driver_eligibility(ctx, d, request)["eligible"]:
                ctx.notify_driver(d["id"],
                                  f"New transport request {request['id']}: {D.plural(request['totalCartons'], 'carton')} "
                                  f"from {facility['city']} to {dest['city']}. First come, first served.",
                                  f"/driver/requests/{request['id']}")
        return {"order": ctx.order_json(updated), "reservationId": rsv["id"], "transportRequestId": request["id"],
                "reservation": project("reservations", rsv), "transportRequest": project("transport_requests", request)}

    return once(ctx, "review_order", req, body)


# ===================================================================== F. driver allocation


def open_allocation_of(ctx: Ctx, driver_id: str) -> dict | None:
    mine = [a for a in ctx.data.where("allocations", "driverId", "==", driver_id) if a["status"] in D.ALLOCATION_OPEN]
    return sorted(mine, key=lambda a: a["id"])[0] if mine else None


def driver_eligibility(ctx: Ctx, d: dict, request: dict | None = None) -> dict:
    users = ctx.data.where("users", "driverId", "==", d["id"])
    user = sorted(users, key=lambda u: u["uid"])[0] if users else None
    truck = ctx.truck(d.get("truckId"))
    open_alloc = open_allocation_of(ctx, d["id"])
    busy = open_alloc is not None or (truck is not None and truck.get("activeShipmentId") is not None)
    licence_ok = d["verificationStatus"] not in ("rejected", "expired")
    status_label = D.STATUS_LABELS.get(d["verificationStatus"], d["verificationStatus"])
    checks = [
        _check("account_active", "Driver account is active", bool(user) and user["status"] == "active",
               "No login is linked." if user is None else D.STATUS_LABELS.get(user["status"], user["status"])),
        _check("licence_on_file", "Driving licence on file", licence_ok,
               f"{d['demoLicenseRef']} · {status_label}. Not verified – accepted by the demo policy." if licence_ok
               else f"{d['demoLicenseRef']} is {status_label.lower()}."),
        _check("truck_free", "Truck has no active job", bool(truck) and truck["available"] and not busy,
               "No truck is linked to you." if truck is None else
               (f"Truck {truck['registrationNo']} already has an active job "
                f"({truck.get('activeShipmentId') or open_alloc['id']}). One active job per driver and truck."
                if busy else f"Truck {truck['registrationNo']} is free ({truck['capacityCartons']} cartons).")),
        _check("on_duty", "Available for work", d["available"],
               "You are marked as available." if d["available"]
               else 'You are marked as off duty. Turn on "Available for new requests" in My truck.'),
    ]
    if request is not None:
        refrigerated = bool(truck and truck.get("refrigerated"))
        cold = bool(request.get("requiresColdChain"))
        checks.append(_check(
            "truck_compatible", "Truck suits this load", not cold or refrigerated,
            ("Cold-chain load; your truck is refrigerated." if refrigerated
             else "Cold-chain load (2–8 °C) needs a refrigerated truck.") if cold else "Standard (ambient) load.",
        ))
    return eligibility_report(checks)


def _accepts(r: dict) -> bool:
    return r["status"] in D.REQUEST_ACCEPTS


def visible_requests_for(ctx: Ctx, v: Actor) -> list[dict]:
    d = ctx.driver(v.driverId)
    if d is None or not driver_eligibility(ctx, d)["eligible"]:
        return []
    out = [r for r in ctx.data.all("transport_requests")
           if _accepts(r) and r["remainingCartons"] > 0 and driver_eligibility(ctx, d, r)["eligible"]]
    return sorted(out, key=lambda r: (r["createdAt"], r["id"]))


def request_view(ctx: Ctx, r: dict, viewer_driver: dict | None = None) -> dict:
    truck = ctx.truck(viewer_driver.get("truckId")) if viewer_driver else None
    allocations = []
    for a in sorted(ctx.data.where("allocations", "requestId", "==", r["id"]), key=lambda a: (a["acceptedAt"], a["id"])):
        d = ctx.driver(a["driverId"])
        allocations.append({"allocation": project("allocations", a),
                            "driverName": d["displayName"] if d else a["driverId"],
                            "truck": project("trucks", ctx.truck(a["truckId"]))})
    return {
        "request": project("transport_requests", r),
        "source": project("facilities", ctx.facility(r["sourceFacilityId"])),
        "destination": project("facilities", ctx.facility(r["destinationFacilityId"])),
        "allocations": allocations,
        "eligibility": driver_eligibility(ctx, viewer_driver, r) if viewer_driver else None,
        "offerCartons": D.allocation_size(truck["capacityCartons"], r["remainingCartons"]) if truck else None,
    }


def transport_board(ctx: Ctx) -> list[dict]:
    v = ctx.actor
    requests = ctx.data.all("transport_requests")
    if v.role == "driver":
        d = ctx.driver(v.driverId)
        if d is None:
            return []
        visible = {r["id"] for r in visible_requests_for(ctx, v)}
        mine = {a["requestId"] for a in ctx.data.where("allocations", "driverId", "==", d["id"])}
        return [request_view(ctx, r, d) for r in sorted(requests, key=lambda r: r["id"])
                if r["id"] in visible or r["id"] in mine]
    own = {f["id"] for f in ctx.facilities_of(v.organizationId)}
    out = [request_view(ctx, r) for r in requests if v.is_regulator or r["sourceFacilityId"] in own]
    return sorted(out, key=lambda x: (x["request"]["createdAt"], x["request"]["id"]), reverse=True)


def transport_request_detail(ctx: Ctx, request_id: str) -> dict | None:
    v = ctx.actor
    r = ctx.get("transport_requests", request_id)
    if r is None:
        return None
    if v.role == "driver":
        d = ctx.driver(v.driverId)
        if d is None:
            return None
        mine = any(a["requestId"] == r["id"] for a in ctx.data.where("allocations", "driverId", "==", d["id"]))
        if not mine and not _accepts(r):
            return None  # A closed request someone else filled is not shown to other drivers.
        return request_view(ctx, r, d)
    own = {f["id"] for f in ctx.facilities_of(v.organizationId)}
    if not v.is_regulator and r["sourceFacilityId"] not in own and r["destinationFacilityId"] not in own:
        return None
    return request_view(ctx, r)


_ELIGIBILITY_CODES = {
    "account_active": "forbidden",
    "licence_on_file": "driver_not_eligible",
    "on_duty": "driver_unavailable",
    "truck_free": "active_allocation_exists",
    "truck_compatible": "incompatible_truck",
}


def accept_transport_request(ctx: Ctx, req: dict) -> dict:
    """FIFO allocation in ONE transaction (contract §7.7).

    Reads (all transactional, so Firestore serialises competing acceptances):
    the transport request, the allocations of this request, the driver, the
    driver's user + open allocations, the truck and the pool cartons. Writes:
    allocation, shipment, request, truck, order, audit, notifications.
    The first acceptance to commit wins; a competing one is retried by
    Firestore against the new state and gets the reduced remainder or
    ``request_closed``.
    """
    v = ctx.actor
    require_role(v, "driver", "accept transport requests")
    d = ctx.driver(v.driverId)
    if d is None:
        raise ApiError("forbidden", "This account is not linked to a driver record.")

    def body():
        request = ctx.get("transport_requests", req.get("requestId"))
        if request is None:
            raise ApiError("not_found", "Transport request not found.")
        allocs = ctx.data.where("allocations", "requestId", "==", request["id"])
        previous = next((a for a in allocs if a["driverId"] == d["id"] and a["status"] in D.ALLOCATION_OPEN), None)
        if previous is not None:
            raise ApiError("already_accepted",
                           f"You already accepted this request ({D.plural(len(previous['packageIds']), 'carton')}, "
                           f"allocation {previous['id']}).")
        if not _accepts(request) or request["remainingCartons"] <= 0:
            raise ApiError("request_closed",
                           "All cartons in this request have already been allocated to other drivers. "
                           "Nothing was assigned to you.")
        elig = driver_eligibility(ctx, d, request)
        if not elig["eligible"]:
            first = next(c for c in elig["checks"] if not c["passed"])
            raise ApiError(_ELIGIBILITY_CODES.get(first["id"], "driver_not_eligible"),
                           f"{first['label']}: {first['detail']}")
        truck = ctx.truck(d["truckId"])
        count = D.allocation_size(truck["capacityCartons"], request["remainingCartons"])
        already = {pid for a in allocs if a["status"] in D.ALLOCATION_OPEN for pid in a["packageIds"]}
        cartons = D.next_cartons(request["packageIds"], already, count)
        source = ctx.facility(request["sourceFacilityId"])
        intact = len(cartons) == count and count > 0
        pool = ctx.data.get_many("packages", cartons) if intact else {}
        for pid in cartons if intact else []:
            p = pool[pid]
            if not (p and p["state"] == "reserved" and p["custodianType"] == "facility"
                    and p["custodianId"] == source["id"]):
                intact = False
                break
        if not intact:
            raise ApiError("allocation_inconsistent",
                           "The reserved cartons for this request do not match the records. Nothing was assigned; "
                           "the warehouse must review the request.")
        now = ctx.now()
        alc_id = ctx.data.next_id("ALC", 2)
        shp_id = ctx.data.next_id("SHP", 2)
        allocation = {"id": alc_id, "requestId": request["id"], "driverId": d["id"], "truckId": truck["id"],
                      "packageIds": cartons, "acceptedAt": now, "idempotencyKey": req["clientRequestId"],
                      "status": "assigned", "ledgerStatus": "not_integrated", "ledgerTxRef": None}
        shipment = {"id": shp_id, "leg": request.get("leg") or "warehouse_to_distributor",
                    "sourceFacilityId": request["sourceFacilityId"],
                    "destinationFacilityId": request["destinationFacilityId"], "status": "assigned",
                    "packageIds": cartons, "receivedPackageIds": [], "orderId": request["orderId"],
                    "allocationId": alc_id, "driverId": d["id"], "truckId": truck["id"], "dispatchedAt": None,
                    "expectedAt": None, "receivedAt": None, "createdBy": v.uid,
                    "ledgerStatus": "not_integrated", "ledgerTxRef": None,
                    "supplyAuthorization": (ctx.order(request.get("orderId")) or {}).get("supplyAuthorization")}
        remaining = request["remainingCartons"] - count
        updated_request = {**request, "remainingCartons": remaining,
                           "status": "filled" if remaining == 0 else "partially_allocated"}
        ctx.put("allocations", allocation)
        ctx.put("shipments", shipment)
        for pid in cartons:
            ctx.put("shipment_items", shipment_item(shp_id, ctx.package(pid), now), f"{shp_id}_{pid}")
        ctx.put("transport_requests", updated_request)
        ctx.put("trucks", {**truck, "available": False, "activeShipmentId": shp_id})
        order = ctx.order(request["orderId"])
        if order is not None and order["status"] in ("accepted", "partially_allocated"):
            ctx.put("orders", {**order, "status": "allocated" if remaining == 0 else "partially_allocated"})
        dest = ctx.facility(request["destinationFacilityId"])
        ctx.event(v, f"Accepted {request['id']}: {D.plural(count, 'carton')} allocated to truck "
                     f"{truck['registrationNo']} ({alc_id}); {D.plural(remaining, 'carton')} still open",
                  "transport_request", request["id"], org_ids=[source["organizationId"], dest["organizationId"]],
                  driver_ids=[d["id"]])
        ctx.notify_org(source["organizationId"],
                       f"{d['displayName']} accepted {request['id']}: {D.plural(count, 'carton')} on "
                       f"{truck['registrationNo']}. "
                       + ("All cartons are now allocated." if remaining == 0
                          else f"{D.plural(remaining, 'carton')} still need a driver."),
                       f"/{(ctx.org(source['organizationId']) or {}).get('type', 'warehouse')}/transport")
        ctx.notify_org(dest["organizationId"],
                       f"Order {request['orderId']}: {D.plural(count, 'carton')} assigned to {d['displayName']} "
                       f"({truck['registrationNo']}).",
                       f"/{(ctx.org(dest['organizationId']) or {}).get('type', 'distributor')}/orders")
        ctx.notify(v.uid, f"You were assigned {D.plural(count, 'carton')} for {request['id']}. Open your manifest to "
                          "see the carton list.", "/driver/assignments")
        return {"allocation": project("allocations", allocation), "shipmentId": shp_id, "allocatedCartons": count,
                "remainingCartons": remaining, "requestStatus": updated_request["status"],
                "shipment": project("shipments", shipment), "request": project("transport_requests", updated_request)}

    return once(ctx, "accept_transport", req, body)


def set_driver_availability(ctx: Ctx, available: bool) -> dict:
    v = ctx.actor
    require_role(v, "driver", "change driver availability")
    d = ctx.driver(v.driverId)
    if d is None:
        raise ApiError("forbidden", "No driver record is linked.")
    truck = ctx.truck(d.get("truckId"))
    if open_allocation_of(ctx, d["id"]) is not None or (truck and truck.get("activeShipmentId")):
        raise ApiError("active_allocation_exists", "You cannot change availability while you have an active job.")
    if d["available"] == available:
        return project("drivers", d)
    updated = {**d, "available": bool(available)}
    ctx.put("drivers", updated)
    ctx.event(v, "Marked as available for work" if available else "Marked as off duty", "driver", d["id"],
              org_ids=[], driver_ids=[d["id"]])
    return project("drivers", updated)


# ===================================================================== alerts / notifications


def update_alert_status(ctx: Ctx, alert_id: str, nxt: str) -> dict:
    v = ctx.actor
    if not v.is_regulator:
        raise ApiError("forbidden", "Only the regulator can change alert review status.")
    a = ctx.get("alerts", alert_id)
    if a is None:
        raise ApiError("not_found", "Alert not found.")
    if nxt not in D.ALERT_NEXT.get(a["status"], set()):
        raise ApiError("conflict", f'An alert that is "{D.ALERT_LABELS.get(a["status"], a["status"])}" cannot '
                                   f'become "{D.ALERT_LABELS.get(nxt, nxt)}".')
    updated = {**a, "status": nxt, "statusChangedAt": ctx.now(), "statusChangedBy": v.uid}
    ctx.put("alerts", updated)
    ctx.event(v, f"Changed alert {a['id']} to {D.ALERT_LABELS.get(nxt, nxt)}", "alert", a["id"],
              org_ids=a.get("organizationIds", []), driver_ids=a.get("driverIds", []))
    return project("alerts", updated)


def mark_notification_read(ctx: Ctx, notification_id: str) -> None:
    n = ctx.get("notifications", notification_id)
    if n is None or n["recipientUid"] != ctx.actor.uid:
        return  # Same as the mock: other users' notifications are silently ignored.
    if not n.get("read"):
        ctx.put("notifications", {**n, "read": True})


def mark_all_notifications_read(ctx: Ctx) -> int:
    count = 0
    for n in ctx.data.where("notifications", "recipientUid", "==", ctx.actor.uid):
        if not n.get("read"):
            ctx.put("notifications", {**n, "read": True})
            count += 1
    return count


def json_ready(value: Any) -> Any:
    return to_wire(value)
