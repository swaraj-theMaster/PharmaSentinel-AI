"""Stage 11 (Modules D/E): manufacturer product catalogue with immutable specification versions.

Rules (docs/PRODUCT_CATALOGUE_RULES.md):
* only a manufacturer manages ITS OWN products; the server derives the organisation from the account;
* a new product starts as ``draft``; activating it (and creating batches) needs the existing manufacturing
  eligibility (active organisation, GMP certificate + manufacturing licence on file, plant) – creating a product can
  never bypass the document rules;
* every specification change creates a new immutable version ``product_specs/{PRD}__v{n}``; a batch stores the
  snapshot it was made with (``batch.productSpec``), so later edits never change historical cartons, storage or
  transport requirements or blockchain evidence;
* retired products cannot be used for new batches; existing stock stays traceable and usable (policy documented);
* products referenced by any record are never deleted (there is no delete operation at all);
* no dosage text or recommendation is stored or generated.
"""
from __future__ import annotations

import re

from .documents import fresh_id
from .errors import ApiError
from .operations import Actor, Ctx, batch_eligibility, once, require_role
from .records import project

SPEC_FIELDS = ("name", "strength", "form", "category", "unitsPerCarton", "storageProfileId", "shelfLifeDays",
               "prescriptionRequired")
STATUSES = ("draft", "active", "retired")
FORMS = ("Tablet", "Capsule", "Injection vial", "Oral solution", "Syrup", "Inhaler", "Patch", "Other")
MAX_UNITS_PER_CARTON = 10_000
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{2,23}$")


def _clean(req: dict, key: str, errors: dict, lo: int, hi: int) -> str:
    v = " ".join(str(req.get(key) or "").split())
    if not lo <= len(v) <= hi:
        errors[key] = f"{lo}–{hi} characters."
    return v


def validate_spec(ctx: Ctx, req: dict, current: dict | None = None) -> dict:
    """Validated specification fields (partial updates allowed when ``current`` is given)."""
    base = dict(current or {})
    merged = {**base, **{k: req[k] for k in SPEC_FIELDS if k in req and req[k] is not None}}
    errors: dict = {}
    spec = {
        "name": _clean(merged, "name", errors, 3, 80),
        "strength": _clean(merged, "strength", errors, 1, 40),
        "form": str(merged.get("form") or ""),
        "category": _clean(merged, "category", errors, 3, 80),
        "storageProfileId": str(merged.get("storageProfileId") or ""),
        "prescriptionRequired": bool(merged.get("prescriptionRequired", True)),
    }
    if spec["form"] not in FORMS:
        errors["form"] = "Choose a form from the list."
    upc = merged.get("unitsPerCarton")
    if not isinstance(upc, int) or isinstance(upc, bool) or not 1 <= upc <= MAX_UNITS_PER_CARTON:
        errors["unitsPerCarton"] = f"A whole number from 1 to {MAX_UNITS_PER_CARTON:,}."
    spec["unitsPerCarton"] = upc
    shelf = merged.get("shelfLifeDays")
    if not isinstance(shelf, int) or isinstance(shelf, bool) or not 30 <= shelf <= 3650:
        errors["shelfLifeDays"] = "A whole number of days from 30 to 3650."
    spec["shelfLifeDays"] = shelf
    profile = ctx.get("storage_profiles", spec["storageProfileId"]) if spec["storageProfileId"] else None
    if profile is None:
        errors["storageProfileId"] = "Choose one of the storage profiles."
    elif not (profile["minTempC"] < profile["maxTempC"] and profile["minHumidityPct"] < profile["maxHumidityPct"]):
        errors["storageProfileId"] = "The storage profile has an invalid range."
    if errors:
        raise ApiError("validation_failed", next(iter(errors.values())), errors)
    return spec


def spec_snapshot(ctx: Ctx, product: dict) -> dict:
    """The immutable specification a NEW batch is made with (stored on the batch)."""
    prof = ctx.get("storage_profiles", product.get("storageProfileId")) or {}
    return {"productId": product["id"], "specVersion": int(product.get("specVersion") or 0),
            "name": product.get("name"), "strength": product.get("strength"), "form": product.get("form"),
            "unitsPerCarton": product.get("unitsPerCarton"), "shelfLifeDays": product.get("shelfLifeDays"),
            "storageProfileId": product.get("storageProfileId"),
            "storage": {k: prof.get(k) for k in ("label", "minTempC", "maxTempC", "minHumidityPct",
                                                 "maxHumidityPct")},
            "requiresColdChain": product.get("storageProfileId") == "SP-COLD",
            "legacy": product.get("specVersion") is None}


def _own(ctx: Ctx, pid: str) -> dict:
    v = ctx.actor
    p = ctx.product(str(pid or "").strip().upper())
    if p is None:
        raise ApiError("not_found", "Product not found.")
    if v.role == "manufacturer" and p["manufacturerId"] != v.organizationId:
        raise ApiError("forbidden", "This product belongs to another manufacturer.")
    if v.role not in ("manufacturer", "regulator"):
        raise ApiError("forbidden", "Only the manufacturer can manage its products.")
    return p


def product_out(ctx: Ctx, p: dict, with_history: bool = False) -> dict:
    out = {**project("products", p), "status": p.get("status", "active"), "productCode": p.get("productCode"),
           "unitsPerCarton": p.get("unitsPerCarton"), "specVersion": p.get("specVersion"),
           "createdAt": p.get("createdAt"), "updatedAt": p.get("updatedAt"), "retiredAt": p.get("retiredAt"),
           "legacy": p.get("specVersion") is None}
    batches = [b for b in ctx.data.where("batches", "productId", "==", p["id"])]
    out["batchCount"] = len(batches)
    if with_history:
        out["versions"] = sorted((ctx.data.where("product_specs", "productId", "==", p["id"])),
                                 key=lambda x: x["version"])
        out["history"] = p.get("history") or []
        out["batches"] = [{"id": b["id"], "batchNumber": b["batchNumber"], "status": b.get("status"),
                           "createdAt": b.get("createdAt"), "specVersion": (b.get("productSpec") or {}).get("specVersion"),
                           "totalUnits": b.get("totalUnits"), "cartonCount": b.get("cartonCount")}
                          for b in sorted(batches, key=lambda b: b["id"])]
    return out


def list_products(ctx: Ctx, status: str | None = None, q: str | None = None) -> dict:
    v = ctx.actor
    if v.role == "manufacturer":
        rows = ctx.data.where("products", "manufacturerId", "==", v.organizationId or "-")
    elif v.role == "regulator":
        rows = ctx.data.all("products")
    else:
        raise ApiError("forbidden", "Only manufacturers manage a product catalogue.")
    rows = [r for r in rows if not status or r.get("status", "active") == status]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r["id"] + " " + r["name"] + " " + str(r.get("productCode") or "")).lower()]
    profiles = sorted(ctx.data.all("storage_profiles"), key=lambda x: x["id"])
    return {"items": [product_out(ctx, r) for r in sorted(rows, key=lambda r: r["id"])],
            "storageProfiles": [{k: p.get(k) for k in ("id", "label", "minTempC", "maxTempC", "minHumidityPct",
                                                       "maxHumidityPct")} for p in profiles],
            "forms": list(FORMS), "eligibility": batch_eligibility(ctx, v) if v.role == "manufacturer" else None}


def product_detail(ctx: Ctx, pid: str) -> dict:
    return product_out(ctx, _own(ctx, pid), with_history=True)


def _write_version(ctx: Ctx, p: dict, spec: dict, reason: str) -> int:
    n = int(p.get("specVersion") or 0) + 1
    ctx.put("product_specs", {"id": f"{p['id']}__v{n}", "productId": p["id"], "version": n, **spec,
                              "createdAt": ctx.now(), "createdBy": ctx.actor.uid, "reason": reason,
                              "immutable": True}, f"{p['id']}__v{n}")
    return n


def create_product(ctx: Ctx, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "manufacturer", "create products")

    def body():
        org = ctx.org(v.organizationId)
        if org is None or org.get("status") != "active":
            raise ApiError("not_eligible", "Your organisation must be approved before it can create products.")
        code = str(req.get("productCode") or "").strip().upper()
        if not CODE_RE.match(code):
            raise ApiError("validation_failed", "Product code: 3–24 letters, digits or '-' (fictional code).",
                           {"productCode": "e.g. DEMO-PRD-101"})
        spec = validate_spec(ctx, req)
        key = f"product_code__{code}"
        if ctx.data.get("unique_keys", key) is not None:
            raise ApiError("duplicate_product_code", f"The product code {code} is already used.",
                           {"productCode": "Choose another code."})
        now = ctx.now()
        pid = fresh_id(ctx, "products", "PRD", "PRD-", 2)
        p = {"id": pid, "manufacturerId": v.organizationId, "productCode": code, **spec, "status": "draft",
             "specVersion": 0, "createdAt": now, "updatedAt": now, "createdBy": v.uid, "fictional": True,
             "history": [{"at": now, "by": v.uid, "action": "created", "status": "draft"}]}
        p["specVersion"] = _write_version(ctx, p, spec, "initial specification")
        ctx.put("products", p)
        ctx.put("unique_keys", {"id": key, "kind": "product_code", "productId": pid, "organizationId": v.organizationId},
                key)
        eid = ctx.event(v, f"Product {pid} ({code}, {spec['name']}) created as draft – specification v1",
                        "product", pid, org_ids=[v.organizationId])
        return {"product": product_out(ctx, p, True), "auditEventId": eid}

    return once(ctx, "create_product", req, body)


def update_product(ctx: Ctx, pid: str, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "manufacturer", "edit products")

    def body():
        p = _own(ctx, pid)
        if p.get("status") == "retired":
            raise ApiError("product_retired", "A retired product cannot be edited.")
        reason = " ".join(str(req.get("reason") or "").split())
        if len(reason) < 5:
            raise ApiError("validation_failed", "Say why the specification changes (at least 5 characters).",
                           {"reason": "Required."})
        spec = validate_spec(ctx, req, {k: p.get(k) for k in SPEC_FIELDS})
        changed = [k for k in SPEC_FIELDS if spec.get(k) != p.get(k)]
        if not changed:
            raise ApiError("no_change", "Nothing changed.")
        now = ctx.now()
        upd = {**p, **spec, "updatedAt": now}
        upd["specVersion"] = _write_version(ctx, p, spec, reason)
        upd["history"] = list(p.get("history") or []) + [{"at": now, "by": v.uid, "action": "specification_changed",
                                                         "fields": changed, "version": upd["specVersion"],
                                                         "reason": reason}]
        ctx.put("products", upd)
        eid = ctx.event(v, f"Product {p['id']}: specification v{upd['specVersion']} ({', '.join(changed)}) – {reason}. "
                           "Existing batches keep their recorded specification.", "product", p["id"],
                        org_ids=[p["manufacturerId"]])
        return {"product": product_out(ctx, upd, True), "auditEventId": eid}

    return once(ctx, "update_product", {**req, "productId": pid}, body)


def set_product_status(ctx: Ctx, pid: str, req: dict) -> dict:
    v = ctx.actor
    require_role(v, "manufacturer", "activate or retire products")

    def body():
        p = _own(ctx, pid)
        status = req.get("status")
        if status not in ("active", "retired"):
            raise ApiError("validation_failed", "Choose active or retired.", {"status": "active | retired"})
        cur = p.get("status", "active")
        if cur == status:
            raise ApiError("no_change", f"The product is already {status}.")
        if cur == "retired":
            raise ApiError("product_retired", "A retired product stays retired (create a new product instead).")
        reason = " ".join(str(req.get("reason") or "").split())
        if status == "retired" and len(reason) < 5:
            raise ApiError("validation_failed", "Say why the product is retired (at least 5 characters).",
                           {"reason": "Required."})
        if status == "active":
            elig = batch_eligibility(ctx, v)
            if not elig["eligible"]:
                failed = [c["label"].lower() for c in elig["checks"] if not c["passed"]]
                raise ApiError("not_eligible", "Activation needs the manufacturing eligibility: " + ", ".join(failed)
                               + ".")
        now = ctx.now()
        upd = {**p, "status": status, "updatedAt": now, **({"retiredAt": now} if status == "retired" else
                                                          {"activatedAt": now}),
               "history": list(p.get("history") or []) + [{"at": now, "by": v.uid, "action": status,
                                                          "reason": reason or None}]}
        ctx.put("products", upd)
        eid = ctx.event(v, f"Product {p['id']} {'activated' if status == 'active' else 'retired'}"
                           + (f" – {reason}" if reason else "") +
                           (". Existing stock stays traceable and usable; no new batches." if status == "retired"
                            else ""), "product", p["id"], org_ids=[p["manufacturerId"]])
        return {"product": product_out(ctx, upd, True), "auditEventId": eid}

    return once(ctx, "product_status", {**req, "productId": pid}, body)


def batch_product_rules(ctx: Ctx, v: Actor, product: dict | None, carton_units: list[int]) -> dict | None:
    """Called by create_batch: active product + packaging of the CURRENT specification. Returns the snapshot."""
    if product is None:
        return None
    status = product.get("status", "active")          # seeded products (before Stage 11) are active
    if status != "active":
        raise ApiError("product_not_active", f"{product['name']} is {status} – only active products can be "
                                             "manufactured.", {"productId": "Choose an active product."})
    upc = product.get("unitsPerCarton")
    if upc and carton_units and any(int(u) != int(upc) for u in carton_units):
        raise ApiError("packaging_mismatch", f"The current specification (v{product.get('specVersion')}) packs "
                                             f"{upc} units per carton.",
                       {"cartonUnits": f"Every carton must contain {upc} units."})
    return spec_snapshot(ctx, product)
