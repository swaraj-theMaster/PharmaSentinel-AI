"""Stage 11 (Module W): MEASURES Firestore document reads / writes and Realtime Database writes of representative
operations, on the ISOLATED test emulators (run it with firebase.test.json, e.g. via emulators:exec – it wipes and
re-seeds that test instance; it never touches the development data).

Counting happens at the lowest client level: every document returned by batch_get / run_query / get_document is one
read; every aggregation (count) query is counted as one read (Firestore bills 1 read per up to 1,000 index entries);
every write inside a commit / batch_write is one write. RTDB: every set / update / push call and its JSON size.

    backend\\.venv\\Scripts\\python backend\\tools\\measure_firestore_ops.py  (inside emulators:exec)
Output: docs/research/stage11/firestore_ops_measured.json
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
for k, v in {"FIRESTORE_EMULATOR_HOST": "127.0.0.1:18080", "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:19099",
             "FIREBASE_DATABASE_EMULATOR_HOST": "127.0.0.1:19000",
             "FIREBASE_STORAGE_EMULATOR_HOST": "127.0.0.1:19199"}.items():
    os.environ[k] = v
os.environ.update({"PHARMA_SIM_AUTOSTART": "0", "PHARMA_LEDGER_MODE": "disabled", "PHARMA_LEDGER_AUTOSTART": "0",
                   "PHARMA_INTEL_AUTOSTART": "0"})

COUNTS = {"reads": 0, "writes": 0, "rtdb_writes": 0, "rtdb_bytes": 0}


def _install_meter() -> None:
    from google.cloud.firestore_v1.services.firestore import client as G

    def stream_counter(orig, field):
        def wrapper(self, *a, **kw):
            for resp in orig(self, *a, **kw):
                if field == "found" and getattr(resp, "found", None) and resp.found.name:
                    COUNTS["reads"] += 1
                elif field == "document" and getattr(resp, "document", None) and resp.document.name:
                    COUNTS["reads"] += 1
                yield resp
        return wrapper

    def agg(orig):
        def wrapper(self, *a, **kw):
            COUNTS["reads"] += 1
            return orig(self, *a, **kw)
        return wrapper

    def writes(orig):
        def wrapper(self, *a, **kw):
            req = kw.get("request") or (a[0] if a else None)
            n = len(getattr(req, "writes", None) or (req or {}).get("writes", []) if req is not None else [])
            COUNTS["writes"] += n
            return orig(self, *a, **kw)
        return wrapper

    def one_read(orig):
        def wrapper(self, *a, **kw):
            COUNTS["reads"] += 1
            return orig(self, *a, **kw)
        return wrapper

    C = G.FirestoreClient
    C.batch_get_documents = stream_counter(C.batch_get_documents, "found")
    C.run_query = stream_counter(C.run_query, "document")
    C.run_aggregation_query = agg(C.run_aggregation_query)
    C.get_document = one_read(C.get_document)
    C.commit = writes(C.commit)
    C.batch_write = writes(C.batch_write)
    from firebase_admin import db as rtdb

    def rt(orig):
        def wrapper(self, value=None, *a, **kw):
            COUNTS["rtdb_writes"] += 1
            COUNTS["rtdb_bytes"] += len(json.dumps(value, default=str)) if value is not None else 0
            return orig(self, value, *a, **kw)
        return wrapper

    rtdb.Reference.set = rt(rtdb.Reference.set)
    rtdb.Reference.update = rt(rtdb.Reference.update)


def main() -> None:
    _install_meter()
    from app.clock import DEMO_NOW, FixedClock
    from app.main import create_app
    from app.sim.engine import SimulationEngine
    from seed import loader
    from seed.baseline import auth_accounts, build_baseline
    from tests.conftest import Api, LiveServer, _free_port
    from tests.test_stage7_api import FakeTime, picked_up, run, scan

    loader.reset_all()
    col = build_baseline()
    loader.write_collections(col)
    loader.create_auth_accounts(auth_accounts(col))
    loader.upload_seed_files(col)

    class Mem:                     # minimal stand-in for the tests' fresh_db fixture (add / get via Firestore)
        def __init__(self):
            from app.firebase import db
            self.c = db()

        def add(self, cols):          # exactly like tests.conftest.fresh_db().add
            from tests.scenarios import accounts_for

            loader.write_collections(cols)
            if cols.get("users"):
                loader.create_auth_accounts(accounts_for(cols))

        def get(self, name, doc_id):
            s = self.c.collection(name).document(doc_id).get()
            return s.to_dict() if s.exists else None

    ft = FakeTime()
    engine = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft, controller_timeout_s=1e9)
    server = LiveServer(create_app(FixedClock(DEMO_NOW), simulation=engine), _free_port()).start()
    api = Api(server.base)
    users = {"manufacturer": "manufacturer@demo.example", "warehouse": "warehouse@demo.example",
             "distributor": "distributor@demo.example", "pharmacy": "pharmacy@demo.example",
             "regulator": "regulator@demo.example", "driver": "driver@demo.example"}
    for e in users.values():
        api.token(e)                   # sign-in is an Auth-emulator call, not a Firestore operation
    results = []

    def measure(label, fn, repeat=1):
        before = dict(COUNTS)
        t0 = time.perf_counter()
        for _ in range(repeat):
            fn()
        dt = (time.perf_counter() - t0) / repeat
        row = {"operation": label, "repeat": repeat, **{k: round((COUNTS[k] - before[k]) / repeat, 1) for k in COUNTS},
               "ms": round(dt * 1000)}
        results.append(row)
        print(row)

    # page loads (what the app requests when a role opens its home page)
    for role, e in users.items():
        measure(f"home page – {role} (/me + /dashboard + /notifications)",
                lambda e=e: [api.get("/me", e), api.get("/dashboard", e), api.get("/notifications", e)])
    R = users["regulator"]
    measure("surveillance summary (cold: bounded load of all collections)", lambda: api.get("/surveillance/summary", R))
    measure("surveillance summary (warm, within the 20 s cache)", lambda: api.get("/surveillance/summary", R))
    measure("India map layer (warm cache)", lambda: api.get("/surveillance/map?layer=transport&period=all", R))
    measure("triage page (25 items, warm cache)", lambda: api.get("/triage?size=25", R))
    measure("ledger status (explorer)", lambda: api.get("/ledger/status", R))
    measure("catalogue page (manufacturer)", lambda: api.get("/catalogue/products", users["manufacturer"]))
    measure("trading partners page (pharmacy)", lambda: api.get("/supply-links", users["pharmacy"]))
    measure("setup checklist", lambda: api.get("/setup/checklist", users["pharmacy"]))
    measure("purchase request (write transaction + durable job)",
            lambda: api.post("/orders", users["distributor"], json={
                "clientRequestId": f"m-{time.time()}", "sellerOrgId": "ORG-W01",
                "items": [{"productId": "PRD-01", "requestedUnits": 100}]}))
    mem = Mem()
    (who, sid, jid), = picked_up(api, mem)
    from tests.test_stage6_api import cmd

    cmd(api, who, jid, "play")
    cmd(api, who, jid, "set_speed", 80)
    measure("simulation – one engine tick (1 s, 1 moving truck: position, sensor, RTDB projection)",
            lambda: run(engine, ft, 1), repeat=20)
    cmd(api, who, jid, "set_time_multiplier", 20)        # already playing: continue to arrival
    for _ in range(300):
        run(engine, ft, 2)
        if api.get(f"/simulation/journeys/{jid}/live", who).json()["status"] == "arrived":
            break
    for p in mem.get("shipments", sid)["packageIds"]:
        scan(api, users["distributor"], sid, f"QR-{p}")
    measure("delivery receipt confirmation (4 cartons, full)",
            lambda: api.post(f"/deliveries/{sid}/confirm", users["distributor"],
                             json={"clientRequestId": "m-conf", "acceptPartial": False}))
    from app import jobs

    measure("durable job worker – idle scan", lambda: jobs.process_due(limit=0))
    measure("durable job worker – processing the receipt's jobs (shipment, graph, compliance)",
            lambda: jobs.process_due(limit=50))
    measure("graph recompute (operational)", lambda: api.post("/intel/graph/recompute", R))
    measure("compliance assessment (policy 1.1)", lambda: api.post("/intel/compliance/ORG-D01/assess", R))
    server.stop()
    engine.release_lease()
    out = BACKEND.parent / "docs" / "research" / "stage11" / "firestore_ops_measured.json"
    out.write_text(json.dumps({"measuredAt": time.strftime("%Y-%m-%d %H:%M"), "environment":
                               "isolated test emulators, baseline seed (small fictional data set), fake simulation clock",
                               "method": __doc__.split("\n\n")[1], "results": results}, indent=1), encoding="utf-8")
    print("written", out)


if __name__ == "__main__":
    main()
