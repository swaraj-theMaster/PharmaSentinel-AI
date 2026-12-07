"""Stage 13 Phase E: measured Firestore / RTDB operations per workload, counted at the Stage 13 choke point.

Runs only on the TEST emulators (fake simulation clock, no real waits). Writes
backend/exports/stage13-quota-workload.json. The numbers are per-scenario deltas of the quota tracker, i.e. exactly
what would be charged against the Spark quota for the same calls on the real project.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.quota import quota
from tests.test_stage6_api import cmd, ready_journeys, run, sim  # noqa: F401  (fixture re-export)
from tests.test_stage8_ledger import anvil_url, chain, sim8  # noqa: F401  (fixture re-export)

pytestmark = pytest.mark.emulator

OUT = Path(__file__).resolve().parents[1] / "exports" / "stage13-quota-workload.json"
MAIN = ("manufacturer@demo.example", "warehouse@demo.example", "distributor@demo.example", "pharmacy@demo.example",
        "regulator@demo.example", "driver2@demo.example")


def counts() -> dict[str, int]:
    return dict(quota.snapshot()["estimated"])


def delta(before: dict[str, int]) -> dict[str, int]:
    now = counts()
    return {k: now.get(k, 0) - before.get(k, 0) for k in sorted(set(now) | set(before)) if now.get(k, 0) != before.get(k, 0)}


def test_measure_workloads(sim):  # noqa: F811
    api, engine, ft, db = sim
    res: dict[str, dict] = {}
    for who in MAIN:          # sign in first: Auth emulator calls are not Firestore operations
        api.token(who)

    b = counts()
    run(engine, ft, 60)
    res["idle_60s_incl_stationary_sensors"] = delta(b)

    for n in (6, 12):
        b = counts()
        for i in range(n):
            who = MAIN[i % len(MAIN)]
            api.get("/me", who)
            api.get("/dashboard", who)
        res[f"{n}_sessions_open_dashboard"] = delta(b)

    b = counts()
    r = api.post("/orders", "distributor@demo.example",
                 json={"clientRequestId": "wl-1", "sellerOrgId": "ORG-W01",
                       "items": [{"productId": "PRD-01", "requestedUnits": 100}]})
    assert r.status_code in (200, 201), r.text
    res["create_order"] = delta(b)

    b = counts()
    jids = ready_journeys(api, db, caps=(4, 2), count=6)
    res["prepare_2_trucks_accept_scan_pickup"] = delta(b)

    b = counts()
    cmd(api, "driver91@demo.example", jids[0], "play", crid="wl-p1")
    run(engine, ft, 60)
    res["1_truck_moving_60s"] = delta(b)

    b = counts()
    cmd(api, "driver92@demo.example", jids[1], "play", crid="wl-p2")
    run(engine, ft, 60)
    res["2_trucks_moving_60s"] = delta(b)

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"note": "Stage 13 measured deltas on TEST emulators (fake sim clock, 1 s ticks)",
                               "scenarios": res,
                               "notMeasuredHere": ["receipt", "document upload", "OCR", "ledger outbox", "jobs"]},
                              indent=2), encoding="utf-8")
    # sanity: the counting really works, and an idle minute stays cheap
    assert res["create_order"].get("writes", 0) > 0
    assert res["idle_60s_incl_stationary_sensors"].get("writes", 0) <= 60


OUT2 = OUT.with_name("stage13-quota-workload-2.json")


def test_measure_receipt_outbox_jobs_upload_ocr_cache_sustained(sim8):  # noqa: F811
    """Receipt, ledger outbox (isolated Anvil chain), durable jobs, upload, OCR, cache expiry, sustained users."""
    import time as _t

    from app import intel, jobs
    from app import quota as Q
    from app.firebase import db as fdb
    from tests.test_stage4_unit import png_bytes
    from tests.test_stage7_api import DIST, confirm, drive_to_arrival, picked_up, scan

    api, engine, ft, db, chain = sim8
    res: dict[str, dict] = {}
    for who in MAIN:
        api.token(who)

    (who, sid, jid), = picked_up(api, db)
    drive_to_arrival(api, engine, ft, who, jid)
    pkgs = db.get("shipments", sid)["packageIds"]
    b = counts()
    for p in pkgs:
        scan(api, DIST, sid, f"QR-{p}")
    r = confirm(api, DIST, sid, "wl-rc")
    assert r.status_code == 200, r.text
    res[f"receipt_{len(pkgs)}_cartons_scans_plus_confirm"] = delta(b)

    b = counts()
    n_jobs = jobs.process_due(limit=50)
    res[f"durable_jobs_processed_{n_jobs}"] = delta(b)

    from tests.test_stage8_ledger import open_events
    n_open = len(open_events())
    b = counts()
    chain.drain()
    res[f"ledger_outbox_drain_{n_open}_events"] = delta(b)

    b = counts()
    up = api.post("/documents", "manufacturer@demo.example",
                  data={"typeCode": "gmp_certificate", "number": "DEMO-GMP-0777",
                        "issuingAuthority": "Academic GMP Office (fictional)", "issuedOn": "2026-01-10",
                        "expiresOn": "2029-01-09", "clientRequestId": "wl-up"},
                  files={"file": ("gmp.png", png_bytes((600, 200)), "image/png")})
    assert up.status_code == 201, up.text
    doc_id = up.json()["document"]["id"]
    res["document_upload_png"] = delta(b)

    b = counts()
    ocr_jid = intel.queue_ocr(doc_id)
    try:
        intel.run_ocr(ocr_jid)
        state = (fdb().collection("ocr_assessments").document(ocr_jid).get().to_dict() or {}).get("state")
    except Exception as exc:  # noqa: BLE001  (Tesseract missing etc. is reported, not hidden)
        state = f"error: {type(exc).__name__}"
    res[f"ocr_assessment_state_{state}"] = delta(b)

    # dashboard cache: warm, then expire (TTL) and refresh
    for who in MAIN:
        api.get("/dashboard", who)
    b = counts()
    for who in MAIN:
        api.get("/dashboard", who)
    res["6_dashboards_within_cache_ttl"] = delta(b)
    Q.dashboard_cache.ttl_s, ttl = 0.0, Q.dashboard_cache.ttl_s
    try:
        b = counts()
        for who in MAIN:
            api.get("/dashboard", who)
        res["6_dashboards_after_cache_expiry"] = delta(b)
    finally:
        Q.dashboard_cache.ttl_s = ttl

    # sustained multi-user: 6 users each refresh /me + dashboard + notifications every 30 s for 5 "minutes"
    b = counts()
    for _ in range(10):
        Q.dashboard_cache.invalidate_all()     # a real 30 s refresh is >= the 30 s TTL: every round reloads
        for who in MAIN:
            api.get("/me", who)
            api.get("/dashboard", who)
            api.get("/notifications", who)
        run(engine, ft, 30)
    res["sustained_6_users_5min_30s_refresh_cache_cleared_each_round"] = delta(b)
    _t.sleep(0)

    OUT2.write_text(json.dumps({"note": "Stage 13 Phase E part 2, TEST emulators + isolated Anvil chain",
                                "scenarios": res}, indent=2), encoding="utf-8")
    assert any(k.startswith("receipt_") and v.get("writes", 0) > 0 for k, v in res.items())
