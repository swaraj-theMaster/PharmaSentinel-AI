"""Stage 11 endpoints – tag "T. administration and reconciliation". Contracts: docs/DATA_API_CONTRACTS.md §18.

Roles are always taken from the server-side account (``active_actor``): pending or suspended accounts are refused
before any of these routes run. Writes need a ``clientRequestId`` and are idempotent.
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel, ConfigDict, Field

from . import admin as AD
from . import catalogue as CAT
from . import geo
from .auth import active_actor
from .errors import ApiError
from .operations import Actor
from .records import to_wire


class Req(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clientRequestId: str = Field(min_length=1, max_length=100)


class ProductCreate(Req):
    productCode: str = Field(min_length=3, max_length=24)
    name: str = Field(min_length=1, max_length=80)
    strength: str = Field(min_length=1, max_length=40)
    form: str = Field(min_length=1, max_length=40)
    category: str = Field(min_length=1, max_length=80)
    unitsPerCarton: int
    storageProfileId: str = Field(min_length=1, max_length=20)
    shelfLifeDays: int
    prescriptionRequired: bool = True


class ProductUpdate(Req):
    reason: str = Field(min_length=1, max_length=300)
    name: Optional[str] = Field(default=None, max_length=80)
    strength: Optional[str] = Field(default=None, max_length=40)
    form: Optional[str] = Field(default=None, max_length=40)
    category: Optional[str] = Field(default=None, max_length=80)
    unitsPerCarton: Optional[int] = None
    storageProfileId: Optional[str] = Field(default=None, max_length=20)
    shelfLifeDays: Optional[int] = None
    prescriptionRequired: Optional[bool] = None


class ProductStatus(Req):
    status: Literal["active", "retired"]
    reason: Optional[str] = Field(default=None, max_length=300)


class FacilityUpdate(Req):
    name: Optional[str] = Field(default=None, max_length=80)
    city: Optional[str] = Field(default=None, max_length=60)
    stateCode: Optional[str] = Field(default=None, max_length=40)
    capacityCartons: Optional[int] = None
    coldStorage: Optional[bool] = None
    status: Optional[Literal["active", "inactive"]] = None


class TruckUpdate(Req):
    vehicleType: Optional[str] = Field(default=None, max_length=40)
    registrationNo: Optional[str] = Field(default=None, max_length=20)
    capacityCartons: Optional[int] = None
    refrigerated: Optional[bool] = None


class LinkRequest(Req):
    counterpartyOrgId: str = Field(min_length=3, max_length=30)
    note: Optional[str] = Field(default=None, max_length=300)


class LinkRespond(Req):
    decision: Literal["accept", "decline"]
    note: Optional[str] = Field(default=None, max_length=300)


class LinkAuthorize(Req):
    decision: Literal["authorize", "reject"]
    reason: str = Field(min_length=1, max_length=500)


class LinkDeactivate(Req):
    reason: str = Field(min_length=1, max_length=500)


class RegistryEntry(Req):
    typeCode: Optional[str] = Field(default=None, max_length=40)
    referenceNumber: Optional[str] = Field(default=None, max_length=40)
    holderName: Optional[str] = Field(default=None, max_length=100)
    holderReference: Optional[str] = Field(default=None, max_length=30)
    issuingAuthority: Optional[str] = Field(default=None, max_length=100)
    issuedAt: Optional[str] = Field(default=None, max_length=10)
    expiresAt: Optional[str] = Field(default=None, max_length=10)
    registryStatus: Optional[Literal["listed", "expired", "withdrawn"]] = None
    reason: Optional[str] = Field(default=None, max_length=500)


def build_router(service) -> APIRouter:
    r = APIRouter(tags=["T. administration and reconciliation"])
    A = Depends(active_actor)

    def db():
        from .firebase import db as _db

        return _db()

    def write(v: Actor, fn, *args):
        return to_wire(service.write(v, fn, *args))

    def read(v: Actor, fn, *args):
        return to_wire(service.read(v, lambda ctx: fn(ctx, *args)))

    # ------------------------------------------------------------------ setup checklist (B)
    @r.get("/setup/checklist")
    def checklist(v: Actor = A):
        return read(v, AD.setup_checklist)

    # ------------------------------------------------------------------ product catalogue (D / E)
    @r.get("/catalogue/products")
    def products(status: Optional[str] = Query(None, pattern="^(draft|active|retired)$"),
                 q: Optional[str] = Query(None, max_length=60), v: Actor = A):
        return read(v, CAT.list_products, status, q)

    @r.get("/catalogue/products/{product_id}")
    def product(product_id: str, v: Actor = A):
        return read(v, CAT.product_detail, product_id)

    @r.post("/catalogue/products", status_code=201)
    def create_product(body: ProductCreate, v: Actor = A):
        return write(v, CAT.create_product, body.model_dump())

    @r.patch("/catalogue/products/{product_id}")
    def update_product(product_id: str, body: ProductUpdate, v: Actor = A):
        return write(v, CAT.update_product, product_id.upper(), body.model_dump(exclude_none=True))

    @r.post("/catalogue/products/{product_id}/status")
    def product_status(product_id: str, body: ProductStatus, v: Actor = A):
        return write(v, CAT.set_product_status, product_id.upper(), body.model_dump())

    # ------------------------------------------------------------------ facilities and trucks (F)
    @r.get("/facilities/mine")
    def my_facilities(v: Actor = A):
        if v.role not in AD.ORG_ROLES:
            raise ApiError("forbidden", "Only organisation accounts have facilities.")
        rows = [s.to_dict() for s in db().collection("facilities")
                .where(filter=FieldFilter("organizationId", "==", v.organizationId or "-")).stream()]
        return {"items": to_wire([{**x, "status": x.get("status", "active")} for x in rows]),
                "states": [{"code": c, "name": n} for c, n, _k in geo.REGIONS]}

    @r.patch("/facilities/{facility_id}")
    def update_facility(facility_id: str, body: FacilityUpdate, v: Actor = A):
        return write(v, AD.update_facility, facility_id.upper(), body.model_dump(exclude_none=True))

    @r.patch("/trucks/me")
    def update_truck(body: TruckUpdate, v: Actor = A):
        return write(v, AD.update_my_truck, body.model_dump(exclude_none=True))

    # ------------------------------------------------------------------ trading relationships (G / H)
    @r.get("/supply-links")
    def links(v: Actor = A):
        return read(v, AD.trading_overview)

    @r.get("/supply-links/candidates")
    def candidates(type: str = Query(..., pattern="^(manufacturer|warehouse|distributor|pharmacy)$"), v: Actor = A):
        return {"items": read(v, AD.partner_candidates, type)}

    @r.post("/supply-links/requests", status_code=201)
    def link_request(body: LinkRequest, v: Actor = A):
        return write(v, AD.request_link, body.model_dump())

    @r.post("/supply-links/requests/{request_id}/respond")
    def link_respond(request_id: str, body: LinkRespond, v: Actor = A):
        return write(v, AD.respond_link, request_id.upper(), body.model_dump())

    @r.post("/supply-links/requests/{request_id}/withdraw")
    def link_withdraw(request_id: str, body: Req, v: Actor = A):
        return write(v, AD.withdraw_link_request, request_id.upper(), body.model_dump())

    @r.post("/supply-links/requests/{request_id}/authorize")
    def link_authorize(request_id: str, body: LinkAuthorize, v: Actor = A):
        return write(v, AD.authorize_link, request_id.upper(), body.model_dump())

    @r.post("/supply-links/{link_id}/deactivate")
    def link_deactivate(link_id: str, body: LinkDeactivate, v: Actor = A):
        return write(v, AD.deactivate_link, link_id.upper(), body.model_dump())

    # ------------------------------------------------------------------ synthetic registry (C)
    @r.get("/registry")
    def registry(q: Optional[str] = Query(None, max_length=60), v: Actor = A):
        return read(v, AD.list_registry, q)

    @r.post("/registry", status_code=201)
    def registry_create(body: RegistryEntry, v: Actor = A):
        return write(v, AD.create_registry_entry, body.model_dump(exclude_none=True))

    @r.patch("/registry/{entry_id}")
    def registry_update(entry_id: str, body: RegistryEntry, v: Actor = A):
        return write(v, AD.update_registry_entry, entry_id, body.model_dump(exclude_none=True))

    @r.get("/registry/{entry_id}/sample-document")
    def registry_sample(entry_id: str, format: str = Query("pdf", pattern="^(pdf|png)$"), v: Actor = A):
        data, mime, name = service.read(v, lambda ctx: AD.sample_document(ctx, entry_id, format))
        return Response(content=data, media_type=mime,
                        headers={"Content-Disposition": f'attachment; filename="{name}"',
                                 "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    # ------------------------------------------------------------------ compliance comparison (O / P)
    @r.get("/compliance/{org_id}/compare")
    def compliance_compare(org_id: str, v: Actor = A):
        from analytics import compliance as CP

        org_id = org_id.upper()
        if not v.is_regulator and v.organizationId != org_id:
            raise ApiError("forbidden", "You can only see your own organisation's compliance.")
        rows = [s.to_dict() for s in db().collection("compliance_assessments")
                .where(filter=FieldFilter("organizationId", "==", org_id)).limit(300).stream()]
        rows.sort(key=lambda x: x.get("assessedAt"))
        latest = {p: next((x for x in reversed(rows) if x.get("policyVersion") == p), None) for p in CP.POLICIES}
        a, b = latest.get(CP.POLICY), latest.get(CP.POLICY_11)
        return to_wire({"organizationId": org_id, "policies": list(CP.POLICIES), "latest": latest,
                        "differences": CP.compare(a, b) if a and b else [],
                        "history": [{k: x.get(k) for k in ("id", "policyVersion", "assessedAt", "overallScore", "band",
                                                          "reliability", "evidenceCoverage", "priorityReview",
                                                          "trigger", "differencesFromPrevious")} for x in rows][-30:],
                        "classifications": {k: v2["label"] for k, v2 in CP.CLASSIFICATIONS.items()}})

    return r
