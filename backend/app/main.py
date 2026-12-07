"""PharmaSentinel AI – Stage 3/4 FastAPI backend (local emulator mode only).

Run: ``scripts/start-backend.ps1`` (or ``uvicorn app.main:app --host 127.0.0.1 --port 8000``)
Docs: http://127.0.0.1:8000/docs (Swagger UI) and /redoc.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional, Union

from fastapi import APIRouter, Depends, FastAPI, Query, Request  # noqa: F401 (Request: string annotations)
from fastapi.middleware.cors import CORSMiddleware
from google.api_core import exceptions as gexc

from . import operations as ops
from . import reads
from . import schemas as S
from .auth import active_actor, current_profile, verified_identity, verify_token  # noqa: F401
from .clock import Clock, clock_from_setting
from .config import load_settings
from .errors import ApiError, install_error_handlers
from .firebase import db, settings
from .operations import Actor, Ctx
from .quota import dashboard_cache, quota
from .records import project
from .stage4_api import build_router
from .stage5_api import build_router as build_stage5_router
from .stage6_api import build_router as build_stage6_router
from .stage7_api import build_router as build_stage7_router
from .storage import StorageBackend, get_storage_client
from .store import TransactionContention, firestore_snapshot, run_transaction

log = logging.getLogger("pharmasentinel")

API = "/api/v1"
LIVE_UPDATES = ("periodic: the Flutter app re-fetches every 10 s (and after every action / on demand); "
                "no push streams in Stage 3")


class Service:
    """Runs reads on a snapshot and mutations inside one Firestore transaction each."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    def read(self, actor: Actor | None, fn: Callable[..., Any], *args) -> Any:
        try:
            return fn(Ctx(firestore_snapshot(db()), self.clock, actor), *args)
        except gexc.ResourceExhausted:
            raise ApiError("quota_exceeded", "Daily Firebase Spark read quota reached. Please try again later.")
        except (gexc.ServiceUnavailable, gexc.DeadlineExceeded) as exc:
            raise ApiError("service_unavailable", f"Firestore is not reachable ({type(exc).__name__}).")

    def write(self, actor: Actor, fn: Callable[..., Any], *args) -> Any:
        s = settings()
        try:
            # A fresh Ctx per attempt: on a retry nothing from the failed attempt survives.
            res = run_transaction(db(), lambda data: fn(Ctx(data, self.clock, actor), *args),
                                  s.max_transaction_attempts)
            dashboard_cache.invalidate_all()
            return res
        except gexc.ResourceExhausted:
            raise ApiError("quota_exceeded", "Daily Firebase Spark write quota reached. Please try again later.")
        except (gexc.ServiceUnavailable, gexc.DeadlineExceeded) as exc:
            raise ApiError("service_unavailable", f"Firestore is not reachable ({type(exc).__name__}).")
        except TransactionContention:
            raise ApiError("contention", "Too many people changed the same records at once. Nothing was changed; "
                                         "please try again.", status=503)


def create_app(clock: Clock | None = None, storage=None, simulation=None, ledger_worker=None) -> FastAPI:
    s = load_settings()  # fails fast (ConfigError) when the emulator configuration is missing/unsafe
    service = Service(clock or clock_from_setting(s.clock))
    # Stage 13: interactive docs / schema are development-only (never served by a production or public API).
    import os as _os

    _docs = not s.is_production and _os.environ.get("PHARMA_DISABLE_DOCS", "0") != "1"
    app = FastAPI(
        docs_url="/docs" if _docs else None,
        redoc_url="/redoc" if _docs else None,
        openapi_url="/openapi.json" if _docs else None,
        title="PharmaSentinel AI API (Stage 9, local emulator + local blockchain + local ML/OCR)",
        version="11.0.0",
        description=(
            "Local development API for the PharmaSentinel AI prototype. Every request is authorised from the "
            "Firebase ID token (Auth **emulator**) and the server-side profile. All data is synthetic. "
            "Stage 8: committed lifecycle events are anchored on a local Hyperledger Besu QBFT network through a transactional outbox (`ledger_events`, `/ledger/*`); the old per-record `ledgerStatus`/`ledgerTxRef` fields stay `not_integrated`/`null` (retired placeholders). Documents are never verified (demo_policy_v1). "
            "Stage 4 adds document upload (Storage emulator, files only through this API), demo document "
            "review, account onboarding / approval and real QR codes + printable carton labels. Stage 5 adds driver "
            "pickup: manifest, server-validated pickup scans, discrepancy reports, full-pickup confirmation in one "
            "transaction and the (simulated) journey initialisation."
        ),
        openapi_tags=[{"name": n} for n in ["system", "auth", "portal", "A. batches", "B. dispatch", "C. receipt",
                                             "D. purchase", "E. review", "F. allocation", "G. onboarding",
                                             "H. documents", "I. document review", "J. account review",
                                             "K. QR labels", "L. pickup", "M. simulation", "N. delivery receipt",
                                             "O. patients & dispensing", "P. traceability",
                                             "Q. blockchain ledger", "R. intelligent surveillance",
                                             "S. regulatory surveillance"]],
    )
    app.state.service = service
    # Storage backend (EmulatorStorage in dev, PrivateFileStorage in production/filesystem).
    app.state.storage = storage or get_storage_client(s)
    # Stage 6: ONE simulation engine per process (+ a Firestore lease across processes).
    import os

    from .sim.engine import get_engine

    app.state.sim_engine = simulation or get_engine(service.clock)
    autostart = simulation is None and os.environ.get("PHARMA_SIM_AUTOSTART", "1") != "0"

    @app.on_event("startup")
    def _start_simulation():
        if autostart:
            app.state.sim_engine.start()

    @app.on_event("shutdown")
    def _stop_simulation():
        if autostart:
            app.state.sim_engine.stop()  # final checkpoints, lease released

    # Stage 8: ONE ledger outbox worker per process (+ a Firestore lease across processes).
    from .chain.worker import get_worker

    ledger_autostart = ledger_worker is None and os.environ.get("PHARMA_LEDGER_AUTOSTART", "1") != "0"
    app.state.ledger_worker = ledger_worker

    def _worker():
        if app.state.ledger_worker is None and ledger_autostart:
            try:
                app.state.ledger_worker = get_worker()
            except Exception as exc:  # noqa: BLE001 – the API works without the ledger (events stay pending)
                log.warning("ledger worker not available: %s", exc)
        return app.state.ledger_worker

    intel_autostart = os.environ.get("PHARMA_INTEL_AUTOSTART", "1") != "0"

    @app.on_event("startup")
    def _start_intel():
        if intel_autostart:
            from . import intel

            intel.start()   # Stage 9 bounded background worker (OCR, assessments, graph); recovers OCR jobs
            from . import jobs

            jobs.start()    # Stage 10: durable assessment jobs (recovers pending / abandoned jobs)

    @app.on_event("shutdown")
    def _stop_intel():
        if intel_autostart:
            from . import intel

            intel.stop()
            from . import jobs

            jobs.stop()

    @app.on_event("startup")
    def _start_ledger():
        if ledger_autostart:
            w = _worker()
            if w is not None:
                w.start()

    @app.on_event("shutdown")
    def _stop_ledger():
        w = app.state.ledger_worker
        if ledger_autostart and w is not None:
            w.stop()  # drains the transaction in flight; pending events stay pending
    install_error_handlers(app)

    # Stage 8: coordinated shutdown. scripts\stop-all.ps1 calls /internal/quiesce with a random
    # per-run token (file readable only on this machine) BEFORE saving: new writes are refused,
    # the simulation stops writing and the ledger worker finishes its transaction in flight.
    import secrets as _secrets
    from pathlib import Path as _Path

    from fastapi import Header, Request
    from fastapi.responses import JSONResponse

    app.state.quiescing = False
    token_file = _Path(__file__).resolve().parent.parent / ".runtime" / "quiesce.token"
    app.state.quiesce_token = _secrets.token_hex(24)

    @app.on_event("startup")
    def _write_token():
        if autostart or ledger_autostart:
            token_file.parent.mkdir(parents=True, exist_ok=True)
            token_file.write_text(app.state.quiesce_token, encoding="utf-8")

    @app.middleware("http")
    async def _refuse_when_quiescing(request: Request, call_next):
        if app.state.quiescing and request.method in ("POST", "PUT", "PATCH", "DELETE")                 and not request.url.path.startswith("/internal/"):
            return JSONResponse(status_code=503, content={"error": {
                "code": "service_unavailable", "message": "The server is shutting down for a safe save. Nothing was "
                                                          "changed; try again after the restart."}})
        return await call_next(request)

    @app.post("/internal/quiesce", include_in_schema=False)
    def quiesce(request: Request, x_quiesce_token: str = Header(default="")):
        # Stage 13: never through a tunnel / gateway – only a DIRECT loopback call without proxy headers + token.
        from .security import is_direct_local

        if not is_direct_local(request.scope):
            raise ApiError("not_found", "Not found.")
        if not _secrets.compare_digest(x_quiesce_token, app.state.quiesce_token):
            raise ApiError("forbidden", "Invalid shutdown token.")
        app.state.quiescing = True
        out = {"writesRefused": True, "simulationStopped": False, "ledger": None}
        try:
            app.state.sim_engine.stop()
            out["simulationStopped"] = True
        except Exception as exc:  # noqa: BLE001
            out["simulationError"] = str(exc)
        w = app.state.ledger_worker
        if w is not None:
            out["ledger"] = w.stop(drain_s=20)
        from . import intel

        intel.stop()            # Stage 9: no new OCR / assessment work; unfinished OCR jobs resume after restart
        from . import jobs

        jobs.stop()             # Stage 10: durable jobs stay in Firestore and resume after the restart
        out["intelStopped"] = True
        return out

    # Stage 13: rate limits, body limits, timeout, security headers, per-request quota priority (inside CORS so that
    # 429 / 413 responses still carry CORS headers for the browser).
    from .security import SecurityMiddleware

    app.add_middleware(SecurityMiddleware, max_upload_bytes=s.max_upload_bytes, production=s.is_production)
    app.add_middleware(CORSMiddleware, allow_origin_regex=s.cors_origin_regex, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type", "X-Correlation-Id"],
                       expose_headers=["X-Correlation-Id", "Content-Disposition"])
    r = APIRouter(prefix=API)

    def read(actor, fn, *args):
        return service.read(actor, fn, *args)

    def write(actor, fn, *args):
        return service.write(actor, fn, *args)

    def found(value, what="Record"):
        if value is None:
            raise ApiError("not_found", f"{what} not found.")
        return value

    def same_id(body_id: Optional[str], path_id: str, field: str) -> str:
        if body_id not in (None, "", path_id):
            raise ApiError("validation_failed", f"{field} in the body does not match the URL.", {field: "Must match the URL."})
        return path_id

    # ------------------------------------------------------------------ system
    @app.get("/healthz", tags=["system"])
    def healthz():
        return {"ok": True}

    @r.get("/system/status", response_model=S.SystemStatusOut, tags=["system"])
    def system_status():
        if s.is_production:
            # Stage 13: unauthenticated -> no Firestore read (cannot be used to drain the read quota), no config details.
            return {"service": "pharmasentinel-api", "mode": "cloud", "projectId": None,
                    "serverTime": service.clock.peek(),
                    "clock": service.clock.description, "seedVersion": None, "seedLoadedAt": None,
                    "emulators": {}, "liveUpdates": LIVE_UPDATES}
        try:
            snap = db().collection("system").document("seed").get()
            info = snap.to_dict() if snap.exists else {}
        except Exception as exc:  # noqa: BLE001
            target = "Cloud Firestore" if s.is_production else "The Firestore emulator"
            raise ApiError("service_unavailable", f"{target} is not reachable ({type(exc).__name__}).")
        return {"service": "pharmasentinel-api", "projectId": s.project_id, "serverTime": service.clock.peek(),
                "clock": service.clock.description, "seedVersion": info.get("seedVersion"),
                "seedLoadedAt": info.get("loadedAt"), "emulators": s.emulator_hosts, "liveUpdates": LIVE_UPDATES}

    # ------------------------------------------------------------------ auth / profile
    @r.get("/auth/demo-accounts", response_model=list[S.DemoAccountOut], tags=["auth"])
    def demo_accounts():
        """The seeded demo identities for the sign-in picker (disabled in production)."""
        if s.is_production:
            return []
        users = [u.to_dict() for u in db().collection("users").where("isDemoAccount", "==", True).stream()]
        users.sort(key=lambda u: (u.get("seq", 10**9), u["uid"]))
        return [{**u, "group": "main" if u.get("demoGroup", "main") == "main" else "extra"} for u in users]

    @r.get("/me", response_model=S.UserOut, tags=["auth"])
    def me(profile: dict = Depends(current_profile)):
        return project("users", profile)

    @r.patch("/me", response_model=S.UserOut, tags=["auth"])
    def update_me(body: S.UpdateProfileRequest, profile: dict = Depends(current_profile)):
        if profile["status"] == "suspended":
            raise ApiError("account_suspended", "This account is suspended.")

        def op(ctx: Ctx):
            p = ctx.data.get("users", profile["uid"])
            phone = (body.phone or "").strip() or None
            updated = {**p, "displayName": body.displayName.strip(), "phone": phone, "updatedAt": ctx.now()}
            ctx.data.put("users", p["uid"], updated)
            return project("users", updated)

        return write(_actor(profile), op)

    @r.post("/users/register", response_model=S.UserOut, status_code=201, tags=["auth"])
    def register(body: S.RegisterRequest, identity: dict = Depends(verified_identity)):
        # Stage 13: only a VERIFIED email may create an application profile (no write for unverified sign-ups).
        from .domain import PUBLIC_ROLES

        if body.role == "regulator":
            raise ApiError("forbidden", "Regulator accounts cannot be created through public registration.")
        if body.role not in PUBLIC_ROLES:
            raise ApiError("validation_failed", "Choose one of the listed roles.", {"role": "Unknown role."})

        def op(ctx: Ctx):
            existing = ctx.data.get("users", identity["uid"])
            if existing is not None:
                raise ApiError("conflict", "This login already has a profile.", {"email": "Already registered."})
            details = {str(k)[:40]: str(v)[:200] for k, v in body.details.items()}
            profile = {"uid": identity["uid"], "role": body.role, "displayName": body.displayName.strip(),
                       "email": (identity.get("email") or "").lower(), "status": "pending", "organizationId": None,
                       "driverId": None, "phone": (body.phone or "").strip() or None, "isDemoAccount": False,
                       "registration": details, "createdAt": ctx.now(), "createdBy": "self_registration"}
            ctx.data.put("users", identity["uid"], profile)
            from .onboarding import ensure_application

            ensure_application(ctx, profile)  # Stage 4: the (draft) account application
            ev = ctx.data.next_id("EVT", 2)
            ctx.data.put("audit_logs", ev, {
                "id": ev, "actorLabel": profile["displayName"], "actorUid": profile["uid"],
                "action": f"Registered a new {body.role} account (pending review)", "entityType": "user",
                "entityId": profile["uid"], "occurredAt": ctx.now(), "organizationIds": [], "driverIds": []})
            return project("users", profile)

        pseudo = Actor(uid=identity["uid"], role="unregistered", status="pending")
        return write(pseudo, op)

    # ------------------------------------------------------------------ portal reads
    A = Depends(active_actor)

    @r.get("/reference-data", response_model=S.ReferenceDataOut, tags=["portal"])
    def reference_data(actor: Actor = A):
        return read(actor, reads.reference_data)

    @r.get("/dashboard", response_model=S.DashboardOut, tags=["portal"])
    def dashboard(actor: Actor = A):
        key = ("dashboard", actor.uid, actor.role, actor.organizationId, actor.driverId)
        return dashboard_cache.get_or_load(key, lambda: read(actor, reads.dashboard))

    @r.get("/system/quota", tags=["system"])
    def system_quota(actor: Actor = A):
        if actor.role != "regulator":
            raise ApiError("forbidden", "Only the regulator can view quota diagnostics.")
        return quota.snapshot()

    @r.get("/alerts", response_model=list[S.AlertOut], tags=["portal"])
    def alerts(actor: Actor = A):
        return read(actor, reads.alerts)

    @r.patch("/alerts/{alert_id}", response_model=S.AlertOut, tags=["portal"])
    def update_alert(alert_id: str, body: S.UpdateAlertRequest, actor: Actor = A):
        return write(actor, ops.update_alert_status, alert_id, body.status)

    @r.get("/audit", response_model=list[S.ActivityEventOut], tags=["portal"])
    def audit(actor: Actor = A):
        return read(actor, reads.activity)

    @r.get("/notifications", response_model=list[S.NotificationOut], tags=["portal"])
    def notifications(actor: Actor = A):
        return read(actor, reads.notifications)

    @r.patch("/notifications/{notification_id}", response_model=S.OkOut, tags=["portal"])
    def mark_read(notification_id: str, actor: Actor = A):
        write(actor, ops.mark_notification_read, notification_id)
        return {"ok": True}

    @r.post("/notifications/read-all", response_model=S.OkOut, tags=["portal"])
    def mark_all_read(actor: Actor = A):
        return {"ok": True, "count": write(actor, ops.mark_all_notifications_read)}

    @r.get("/batches", response_model=list[S.BatchOut], tags=["portal"])
    def batches(actor: Actor = A):
        return read(actor, reads.batches)

    @r.get("/batches/eligibility", response_model=S.EligibilityReportOut, tags=["A. batches"])
    def batch_eligibility(actor: Actor = A):
        return read(actor, lambda ctx: ops.batch_eligibility(ctx, actor))

    @r.post("/batches", response_model=S.CreateBatchResponse, status_code=201, tags=["A. batches"])
    def create_batch(body: S.CreateBatchRequest, actor: Actor = A):
        return write(actor, ops.create_batch, body.model_dump(mode="json"))

    @r.get("/batches/{batch_id}", response_model=S.BatchTraceOut, tags=["portal"])
    def batch_trace(batch_id: str, actor: Actor = A):
        return found(read(actor, reads.batch_trace, batch_id), "Batch")

    @r.get("/inventory", response_model=list[S.InventoryLineOut], tags=["portal"])
    def inventory(actor: Actor = A):
        return read(actor, reads.inventory)

    @r.get("/orders", response_model=list[S.OrderViewOut], tags=["portal"])
    def orders(direction: str = Query("purchases", pattern="^(purchases|sales)$"), actor: Actor = A):
        return read(actor, reads.orders, direction)

    @r.post("/orders", response_model=S.CreatePurchaseResponse, status_code=201, tags=["D. purchase"])
    def create_order(body: S.CreatePurchaseRequest, actor: Actor = A):
        res = write(actor, ops.create_purchase_request, body.model_dump(mode="json"))
        from . import jobs

        jobs.wake()        # Stage 10: the assessment job was written in the same transaction
        return res

    @r.get("/orders/{order_id}", response_model=S.OrderViewOut, tags=["D. purchase"])
    def order(order_id: str, actor: Actor = A):
        return found(read(actor, ops.order_view, order_id), "Order")

    @r.get("/orders/{order_id}/reservation-plan", response_model=S.ReservationPlanOut, tags=["E. review"])
    def reservation_plan(order_id: str, actor: Actor = A):
        return read(actor, ops.reservation_plan, order_id)

    @r.post("/orders/{order_id}/review", response_model=S.ReviewOrderResponse, tags=["E. review"])
    def review(order_id: str, body: S.ReviewOrderRequest, actor: Actor = A):
        payload = body.model_dump(mode="json")
        payload["orderId"] = same_id(body.orderId, order_id, "orderId")
        return write(actor, ops.review_order, payload)

    @r.get("/suppliers", response_model=list[S.SupplierOptionOut], tags=["D. purchase"])
    def suppliers(actor: Actor = A):
        return read(actor, ops.supplier_options)

    @r.get("/suppliers/{org_id}/quote", response_model=S.OrderQuoteOut, tags=["D. purchase"])
    def quote(org_id: str, productId: str, units: int = Query(ge=0, le=1_000_000), actor: Actor = A):
        return read(actor, ops.quote, org_id, productId, units)

    @r.get("/shipments", response_model=list[S.ShipmentViewOut], tags=["portal"])
    def shipments(scope: str = Query("incoming", pattern="^(incoming|outgoing|ownProducts|ownJourneys|all)$"),
                  actor: Actor = A):
        return read(actor, reads.shipments, scope)

    @r.get("/shipments/dispatch-options", response_model=S.DispatchOptionsOut, tags=["B. dispatch"])
    def dispatch_options(actor: Actor = A):
        return read(actor, ops.dispatch_options)

    @r.post("/shipments/dispatch", response_model=S.DispatchResponse, status_code=201, tags=["B. dispatch"])
    def dispatch(body: S.DispatchRequest, actor: Actor = A):
        return write(actor, ops.dispatch, body.model_dump(mode="json"))

    @r.get("/shipments/{shipment_id}/receipt", response_model=S.ReceiptViewOut, tags=["C. receipt"])
    def receipt(shipment_id: str, actor: Actor = A):
        return found(read(actor, ops.receipt_view, shipment_id), "Shipment")

    @r.post("/shipments/{shipment_id}/scans", response_model=S.ScanResultOut, tags=["C. receipt"])
    def scan(shipment_id: str, body: S.RecordScanRequest, actor: Actor = A):
        payload = {"shipmentId": same_id(body.shipmentId, shipment_id, "shipmentId"), "code": body.code}
        return write(actor, ops.record_scan, payload)

    @r.delete("/shipments/{shipment_id}/scans", response_model=S.ScanSessionOut, tags=["C. receipt"])
    def clear_scans(shipment_id: str, actor: Actor = A):
        return write(actor, ops.clear_scans, shipment_id)

    @r.post("/shipments/{shipment_id}/receipt", response_model=S.ConfirmReceiptResponse, tags=["C. receipt"])
    def confirm_receipt(shipment_id: str, body: S.ConfirmReceiptRequest, actor: Actor = A):
        payload = body.model_dump(mode="json")
        payload["shipmentId"] = same_id(body.shipmentId, shipment_id, "shipmentId")
        res = write(actor, ops.confirm_receipt, payload)
        from . import jobs

        jobs.wake()        # Stage 10: durable graph job written in the receipt transaction
        return res

    @r.get("/transport-requests", tags=["F. allocation"],
           response_model=Union[list[S.TransportRequestViewOut], list[S.TransportRequestOut]])
    def transport_requests(shape: str = Query("board", pattern="^(board|records)$"), actor: Actor = A):
        """`shape=board` (default): requests with allocations and, for drivers, eligibility.
        `shape=records`: the plain request records (driver: only visible open requests)."""
        if shape == "records":
            return read(actor, reads.transport_requests)
        return read(actor, ops.transport_board)

    @r.get("/transport-requests/{request_id}", response_model=S.TransportRequestViewOut, tags=["F. allocation"])
    def transport_request(request_id: str, actor: Actor = A):
        return found(read(actor, ops.transport_request_detail, request_id), "Transport request")

    @r.post("/transport-requests/{request_id}/accept", response_model=S.AcceptTransportResponse, status_code=201,
            tags=["F. allocation"])
    def accept(request_id: str, body: S.AcceptTransportRequest, actor: Actor = A):
        payload = body.model_dump(mode="json")
        payload["requestId"] = same_id(body.requestId, request_id, "requestId")
        return write(actor, ops.accept_transport_request, payload)

    @r.get("/drivers/me/work", response_model=S.DriverWorkOut, tags=["F. allocation"])
    def driver_work(actor: Actor = A):
        return found(read(actor, reads.driver_work), "Driver record")

    @r.patch("/drivers/me/availability", response_model=S.DriverOut, tags=["F. allocation"])
    def availability(body: S.SetAvailabilityRequest, actor: Actor = A):
        return write(actor, ops.set_driver_availability, body.available)

    @r.get("/telemetry", response_model=list[S.SensorViewOut], tags=["portal"])
    def telemetry(actor: Actor = A):
        return read(actor, reads.sensors)

    @r.get("/dispensing", response_model=list[S.DispensingOut], tags=["portal"])
    def dispensing(actor: Actor = A):
        return read(actor, reads.dispensing)

    @r.get("/heatmap", response_model=list[S.StateActivityOut], tags=["portal"])
    def heatmap(actor: Actor = A):
        return read(actor, reads.state_activity)

    @r.get("/organizations", response_model=list[S.OrganizationOut], tags=["portal"])
    def organizations(actor: Actor = A):
        return read(actor, reads.organizations)

    r.include_router(build_router(service, lambda: app.state.storage))
    r.include_router(build_stage5_router(service))
    r.include_router(build_stage6_router(service, lambda: app.state.sim_engine))
    r.include_router(build_stage7_router(service, lambda: app.state.sim_engine))
    from .chain.api import build_router as build_ledger_router

    r.include_router(build_ledger_router(db, _worker))
    from .stage9_api import build_router as build_stage9_router

    r.include_router(build_stage9_router())
    from .stage10_api import build_router as build_stage10_router

    r.include_router(build_stage10_router(service))
    from .stage11_api import build_router as build_stage11_router

    r.include_router(build_stage11_router(service))     # Stage 11: administration + reconciliation
    app.include_router(r)
    return app


def _actor(profile: dict) -> Actor:
    from .auth import actor_from_profile

    return actor_from_profile(profile)


def __getattr__(name: str):  # lazily build the ASGI app for `uvicorn app.main:app`
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
