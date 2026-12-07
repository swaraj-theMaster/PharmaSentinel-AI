"""Records real API responses for the Flutter contract test.

Runs against the TEST emulators (ports 18080/19099/19000/19199 – start them
with scripts/run-tests.ps1 -KeepEmulators or firebase.test.json), wipes them,
loads the baseline, walks the Stage 2 workflow through the real FastAPI app
and writes every response body to frontend/test/api_fixtures/<name>.json.
frontend/test/api_contract_test.dart then parses each file with the Dart
JSON codec, proving the Python output and the Flutter models agree.

    .venv\\Scripts\\python tools\\capture_api_fixtures.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
for k, v in {"FIRESTORE_EMULATOR_HOST": "127.0.0.1:18080", "FIREBASE_AUTH_EMULATOR_HOST": "127.0.0.1:19099",
             "FIREBASE_DATABASE_EMULATOR_HOST": "127.0.0.1:19000",
             "FIREBASE_STORAGE_EMULATOR_HOST": "127.0.0.1:19199"}.items():
    os.environ[k] = v
os.environ["PHARMA_SIM_AUTOSTART"] = "0"  # Stage 6: the engine is ticked explicitly (fake clock)
# Stage 8: an isolated Anvil chain (never the development Besu network); worker driven explicitly.
os.environ["PHARMA_LEDGER_MODE"] = "anvil"
os.environ["PHARMA_LEDGER_NETWORK"] = "anvil-test"
os.environ["PHARMA_LEDGER_AUTOSTART"] = "0"
# Stage 9: no background intel worker; models are trained on a SMALL synthetic dataset into a temporary folder
# (never the trusted development model store).
import tempfile  # noqa: E402

os.environ["PHARMA_INTEL_AUTOSTART"] = "0"
_ML_TMP = Path(tempfile.mkdtemp(prefix="fx-ml-"))
os.environ["PHARMA_ML_MODELS_DIR"] = str(_ML_TMP / "models")
os.environ["PHARMA_ML_REPORTS_DIR"] = str(_ML_TMP / "reports")

from app.clock import DEMO_NOW, FixedClock  # noqa: E402
from app.main import create_app  # noqa: E402
from seed import loader  # noqa: E402
from seed.baseline import auth_accounts, build_baseline  # noqa: E402
from tests.conftest import Api, LiveServer, _free_port  # noqa: E402

OUT = BACKEND.parent / "frontend" / "test" / "api_fixtures"
M, W, D, P, R, DR = ("manufacturer@demo.example", "warehouse@demo.example", "distributor@demo.example",
                     "pharmacy@demo.example", "regulator@demo.example", "driver@demo.example")


def main() -> None:
    loader.reset_all()
    col = build_baseline()
    loader.write_collections(col)
    loader.create_auth_accounts(auth_accounts(col))
    loader.upload_seed_files(col)  # Stage 4 document files
    from app.sim.engine import SimulationEngine

    ft = _FakeTime()
    engine = SimulationEngine(FixedClock(DEMO_NOW), monotonic=ft, controller_timeout_s=1e9)
    server = LiveServer(create_app(clock=FixedClock(DEMO_NOW), simulation=engine), _free_port()).start()
    api = Api(server.base)
    OUT.mkdir(parents=True, exist_ok=True)
    written = []

    def save(name, response, status=None):
        assert status is None or response.status_code == status, (name, response.status_code, response.text)
        (OUT / f"{name}.json").write_text(json.dumps(response.json(), indent=1, ensure_ascii=False), encoding="utf-8")
        written.append(name)
        return response.json()

    try:
        save("system_status", api.get("/system/status"), 200)
        save("me_manufacturer", api.get("/me", M), 200)
        save("reference_data", api.get("/reference-data", M), 200)
        for who, email in [("manufacturer", M), ("warehouse", W), ("distributor", D), ("pharmacy", P),
                           ("regulator", R), ("driver", DR)]:
            save(f"dashboard_{who}", api.get("/dashboard", email), 200)
        save("alerts_regulator", api.get("/alerts", R), 200)
        save("audit_regulator", api.get("/audit", R), 200)
        save("notifications_warehouse", api.get("/notifications", W), 200)
        save("batches_regulator", api.get("/batches", R), 200)
        save("batch_trace_bat01", api.get("/batches/BAT-01", M), 200)
        save("inventory_warehouse", api.get("/inventory", W), 200)
        save("orders_sales_warehouse", api.get("/orders?direction=sales", W), 200)
        save("shipments_all", api.get("/shipments?scope=all", R), 200)
        save("transport_records_warehouse", api.get("/transport-requests?shape=records", W), 200)
        save("driver_work_busy", api.get("/drivers/me/work", DR), 200)
        save("documents_regulator", api.get("/documents", R), 200)
        save("telemetry_regulator", api.get("/telemetry", R), 200)
        save("dispensing_pharmacy", api.get("/dispensing", P), 200)
        save("heatmap_regulator", api.get("/heatmap", R), 200)
        save("organizations_regulator", api.get("/organizations", R), 200)
        save("batch_eligibility", api.get("/batches/eligibility", M), 200)
        created = save("create_batch", api.post("/batches", M, json={
            "clientRequestId": "fx-1", "productId": "PRD-01", "batchNumber": "TRM-2611-D",
            "manufacturedOn": "2026-11-28", "expiresOn": "2028-11-27", "totalUnits": 1000,
            "cartonUnits": [100] * 10}), 201)
        save("error_duplicate_batch", api.post("/batches", M, json={
            "clientRequestId": "fx-2", "productId": "PRD-01", "batchNumber": "TRM-2611-D",
            "manufacturedOn": "2026-11-28", "expiresOn": "2028-11-27", "totalUnits": 1000,
            "cartonUnits": [100] * 10}), 409)
        save("dispatch_options", api.get("/shipments/dispatch-options", M), 200)
        pkgs = [p["id"] for p in created["packages"]]
        save("dispatch", api.post("/shipments/dispatch", M, json={
            "clientRequestId": "fx-3", "batchId": "BAT-05", "destinationFacilityId": "FAC-W01",
            "packageIds": pkgs}), 201)
        save("scan_accepted", api.post("/shipments/SHP-07/scans", W, json={"code": "QR-PKG-028"}), 200)
        save("scan_duplicate", api.post("/shipments/SHP-07/scans", W, json={"code": "PKG-028"}), 200)
        for p in pkgs[1:]:
            api.post("/shipments/SHP-07/scans", W, json={"code": p})
        save("receipt_view", api.get("/shipments/SHP-07/receipt", W), 200)
        save("confirm_receipt", api.post("/shipments/SHP-07/receipt", W, json={"clientRequestId": "fx-4"}), 200)
        save("clear_scans", api.delete("/shipments/SHP-02/scans", W), 200)
        save("suppliers", api.get("/suppliers", D), 200)
        save("quote_750", api.get("/suppliers/ORG-W01/quote?productId=PRD-01&units=750", D), 200)
        save("error_not_whole_cartons", api.post("/orders", D, json={
            "clientRequestId": "fx-5", "sellerOrgId": "ORG-W01",
            "items": [{"productId": "PRD-01", "requestedUnits": 750}]}), 400)
        save("create_order", api.post("/orders", D, json={
            "clientRequestId": "fx-6", "sellerOrgId": "ORG-W01",
            "items": [{"productId": "PRD-01", "requestedUnits": 800}]}), 201)
        save("order_view", api.get("/orders/ORD-06", W), 200)
        plan = save("reservation_plan", api.get("/orders/ORD-06/reservation-plan", W), 200)
        save("review_accept", api.post("/orders/ORD-06/review", W, json={
            "clientRequestId": "fx-7", "decision": "accept",
            "plannedPackageIds": [c["packageId"] for c in plan["cartons"]]}), 200)
        save("review_reject", api.post("/orders/ORD-05/review", W, json={
            "clientRequestId": "fx-8", "decision": "reject", "reason": "Fixture rejection"}), 200)
        save("transport_detail_driver", api.get("/transport-requests/TRQ-04", "driver3@demo.example"), 200)
        save("accept", api.post("/transport-requests/TRQ-04/accept", "driver3@demo.example",
                                json={"clientRequestId": "fx-9"}), 201)
        save("transport_board_warehouse", api.get("/transport-requests", W), 200)
        save("transport_board_driver", api.get("/transport-requests", "driver2@demo.example"), 200)
        save("driver_work_assigned", api.get("/drivers/me/work", "driver3@demo.example"), 200)
        save("availability", api.patch("/drivers/me/availability", "driver4@demo.example",
                                       json={"available": False}), 200)
        save("alert_update", api.patch("/alerts/ALT-02", R, json={"status": "acknowledged"}), 200)
        save("error_unauthenticated", api.get("/dashboard"), 401)
        stage4(api, save)
        stage5(api, save)
        stage6(api, save, engine, ft)
        stage7(api, save)
        stage8(api, save)
        stage9(api, save)
        stage10(api, save)
        stage11(api, save)
        save("error_request_closed_like", api.post("/transport-requests/TRQ-02/accept", "driver5@demo.example",
                                                   json={"clientRequestId": "fx-10"}), 409)
    finally:
        server.stop()
        engine.release_lease()
    print(f"Wrote {len(written)} fixtures to {OUT}")


class _FakeTime:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def stage6(api, save, engine, ft) -> None:
    """Stage 6: driver3's journey from the Stage 5 fixtures – network, controls, observers, sensors, arrival."""
    D3 = "driver3@demo.example"

    def run(seconds):
        for _ in range(int(seconds)):
            ft.t += 1
            engine.tick(ft.t)

    jid = api.get("/drivers/me/work", D3).json()["active"]["journey"]["id"]
    save("sim_network", api.get("/simulation/network", D3), 200)
    save("sim_journey_driver_ready", api.get(f"/simulation/journeys/{jid}", D3), 200)
    save("error_sim_forbidden", api.post(f"/simulation/journeys/{jid}/commands", D, json={
        "command": "play", "clientRequestId": "fx-s6-0"}), 403)
    save("error_sim_invalid_transition", api.post(f"/simulation/journeys/{jid}/commands", D3, json={
        "command": "resume", "clientRequestId": "fx-s6-1"}), 409)
    save("sim_command_play", api.post(f"/simulation/journeys/{jid}/commands", D3, json={
        "command": "play", "clientRequestId": "fx-s6-2"}), 200)
    run(30)
    save("sim_live_moving", api.get(f"/simulation/journeys/{jid}/live", D3), 200)
    save("sim_journey_observer", api.get(f"/simulation/journeys/{jid}", D), 200)
    save("sim_journeys_regulator", api.get("/simulation/journeys", R), 200)
    save("sim_sensors_regulator", api.get("/simulation/sensors?history=true", R), 200)
    save("sim_scenario", api.post(f"/simulation/sensors/DEV-{jid}/scenario", R, json={
        "scenario": "temperature_excursion", "clientRequestId": "fx-s6-3"}), 200)
    save("sim_command_pause", api.post(f"/simulation/journeys/{jid}/commands", D3, json={
        "command": "pause", "clientRequestId": "fx-s6-4"}), 200)
    save("sim_issue", api.post(f"/simulation/journeys/{jid}/issues", D3, json={
        "kind": "traffic", "note": "Fixture: road works ahead.", "clientRequestId": "fx-s6-5"}), 201)
    for i, (c, v) in enumerate((("resume", None), ("set_speed", 80), ("set_time_multiplier", 20))):
        api.post(f"/simulation/journeys/{jid}/commands", D3, json={
            "command": c, "value": v, "clientRequestId": f"fx-s6-r{i}"})
    for _ in range(200):
        run(1)
        if api.get(f"/simulation/journeys/{jid}/live", D3).json()["status"] == "arrived":
            break
    save("sim_live_arrived", api.get(f"/simulation/journeys/{jid}/live", D3), 200)
    save("sim_journey_arrived", api.get(f"/simulation/journeys/{jid}", D3), 200)
    save("sim_journey_legacy", api.get("/simulation/journeys/JRN-01", R), 200)


def stage7(api, save) -> None:
    """Stage 7: receipt of the arrived Stage 6 truck, patients, prescriptions, identity, dispensing, trace."""
    jr = api.get("/simulation/journeys?includeFinished=true", R).json()
    sid = next(j["shipment"]["id"] for j in jr if j["live"] and j["live"]["status"] == "arrived")
    view = save("delivery_view_arrived", api.get(f"/deliveries/{sid}", D), 200)
    save("delivery_scan_batch_code", api.post(f"/deliveries/{sid}/scans", D, json={"code": "BAT-01"}), 200)
    for line in view["manifest"]:
        last = api.post(f"/deliveries/{sid}/scans", D, json={"code": line["package"]["qrId"]})
    save("delivery_scan_accepted", last, 200)
    save("delivery_confirm", api.post(f"/deliveries/{sid}/confirm", D, json={"clientRequestId": "fx-s7-1"}), 200)
    save("delivery_view_received", api.get(f"/deliveries/{sid}", D), 200)
    save("error_delivery_already_received", api.post(f"/deliveries/{sid}/confirm", D,
                                                     json={"clientRequestId": "fx-s7-2"}), 409)
    save("quality_holds_regulator", api.get("/quality-holds", R), 200)
    save("patients_pharmacy", api.get("/patients", P), 200)
    save("patient_detail", api.get("/patients/PAT-0001", P), 200)
    save("patient_create", api.post("/patients", P, json={"displayName": "Fixture Person",
                                                          "clientRequestId": "fx-s7-3"}), 201)
    save("rx_check_valid", api.post("/prescriptions/check", P, json={
        "prescriptionId": "RX-01", "patientId": "PAT-0001", "referralId": "REF-0001", "productId": "PRD-01"}), 200)
    save("rx_check_expired", api.post("/prescriptions/check", P, json={
        "prescriptionId": "RX-04", "patientId": "PAT-0001"}), 200)
    idc = save("identity_confirmation", api.post("/identity-confirmations", P, json={
        "patientId": "PAT-0001", "referralId": "REF-0001", "prescriptionId": "RX-01", "clientRequestId": "fx-s7-4"}), 201)
    save("dispensing_stock", api.get("/dispensing/stock?productId=PRD-01", P), 200)
    req = {"patientId": "PAT-0001", "referralId": "REF-0001", "prescriptionId": "RX-01",
           "identityConfirmationId": idc["confirmation"]["id"], "packageId": "PKG-024", "units": 5}
    save("dispensing_preview", api.post("/dispensing/preview", P, json={**req, "clientRequestId": "pv"}), 200)
    save("dispensing_confirm", api.post("/dispensing", P, json={**req, "clientRequestId": "fx-s7-5"}), 201)
    save("error_identity_used", api.post("/dispensing", P, json={**req, "units": 1, "clientRequestId": "fx-s7-6"}), 409)
    save("dispensing_pharmacy_after", api.get("/dispensing", P), 200)
    save("dispensing_regulator_after", api.get("/dispensing", R), 200)
    save("carton_inventory_pharmacy", api.get("/inventory/cartons", P), 200)
    save("carton_inventory_distributor", api.get("/inventory/cartons", D), 200)
    save("trace_pkg024", api.get("/packages/PKG-024/trace", P), 200)


def stage5(api, save) -> None:
    """Stage 5: driver3's job from the 'accept' fixture – pickup scans, problems, confirmation, journey."""
    D3 = "driver3@demo.example"
    sid = api.get("/drivers/me/work", D3).json()["active"]["shipment"]["id"]
    view = save("pickup_view_start", api.get(f"/pickups/{sid}", D3), 200)
    codes = [line["package"]["qrId"] for line in view["manifest"]]
    save("pickup_scan_accepted", api.post(f"/pickups/{sid}/scans", D3, json={"code": codes[0]}), 200)
    save("pickup_scan_duplicate", api.post(f"/pickups/{sid}/scans", D3, json={"code": codes[0]}), 200)
    save("pickup_scan_batch_code", api.post(f"/pickups/{sid}/scans", D3, json={"code": "BAT-01"}), 200)
    save("pickup_scan_unknown", api.post(f"/pickups/{sid}/scans", D3, json={"code": "QR-NOPE-1"}), 200)
    save("error_pickup_incomplete", api.post(f"/pickups/{sid}/confirm", D3, json={"clientRequestId": "fx-p0"}), 409)
    save("pickup_discrepancy", api.post(f"/pickups/{sid}/discrepancies", D3, json={
        "kind": "damaged", "note": "Fixture: one box corner is crushed.", "packageIds": [codes[-1][3:]],
        "clientRequestId": "fx-p1"}), 201)
    for c in codes[1:]:
        api.post(f"/pickups/{sid}/scans", D3, json={"code": c})
    save("pickup_view_ready", api.get(f"/pickups/{sid}", D3), 200)
    done = save("pickup_confirm", api.post(f"/pickups/{sid}/confirm", D3, json={"clientRequestId": "fx-p2"}), 200)
    save("pickup_view_done", api.get(f"/pickups/{sid}", D3), 200)
    save("journey_detail", api.get(f"/journeys/{done['journey']['id']}", D3), 200)
    save("driver_work_after_pickup", api.get("/drivers/me/work", D3), 200)
    save("shipments_incoming_after_pickup", api.get("/shipments?scope=incoming", D), 200)


def stage4(api, save) -> None:
    """Stage 4: documents, review, onboarding / applications, labels."""
    import httpx

    from tests.test_stage4_unit import pdf_bytes

    def form(crid, **over):
        f = {"typeCode": "gmp_certificate", "number": "DEMO-GMP-0901", "clientRequestId": crid,
             "issuingAuthority": "Academic GMP Inspection Office (fictional)", "issuedOn": "2026-01-10",
             "expiresOn": "2029-01-09"}
        f.update(over)
        return f

    save("documents_types_manufacturer", api.get("/documents/types", M), 200)
    save("documents_manufacturer", api.get("/documents", M), 200)
    save("document_detail_doc01", api.get("/documents/DOC-01", M), 200)
    save("document_upload", api.post("/documents", M, data=form("fx-s4-1"),
                                      files={"file": ("gmp.pdf", pdf_bytes("fixture"), "application/pdf")}), 201)
    save("error_unsupported_file", api.post("/documents", M, data=form("fx-s4-2"),
                                            files={"file": ("x.pdf", b"<html></html>", "application/pdf")}), 415)
    save("document_start_review", api.post("/documents/DOC-02/start-review", R), 200)
    save("document_review", api.post("/documents/DOC-02/review", R, json={
        "decision": "request_correction", "remarks": "Fixture: number blank.", "clientRequestId": "fx-s4-3"}), 200)
    save("documents_regulator_filtered", api.get("/documents?status=correction_requested", R), 200)
    save("expiry_check", api.post("/documents/expiry-check", R), 200)
    save("labels_bat01", api.get("/batches/BAT-01/labels", M), 200)
    # onboarding of a new fictional manufacturer
    auth = os.environ["FIREBASE_AUTH_EMULATOR_HOST"]
    tok = httpx.post(f"http://{auth}/identitytoolkit.googleapis.com/v1/accounts:signUp", params={"key": "x"},
                     json={"email": "fixture.maker@demo.example", "password": "DemoOnly123!",
                           "returnSecureToken": True}).json()["idToken"]
    h = {"Authorization": f"Bearer {tok}"}
    uid = save("register_pending", api.post("/users/register", headers=h, json={
        "displayName": "Fixture Applicant (demo)", "role": "manufacturer",
        "details": {"organization": "Fixture Demo Labs", "location": "Nashik, MH"}}), 201)["uid"]
    save("onboarding_draft", api.get("/onboarding", headers=h), 200)
    save("onboarding_profile", api.put("/onboarding/profile", headers=h, json={
        "organizationName": "Fixture Demo Labs", "registrationRef": "DEMO-MFG-0901", "stateCode": "MH",
        "city": "Nashik", "facilityName": "Nashik Plant", "capacityCartons": 300}), 200)
    for crid, code, number in (("fx-s4-4", "gmp_certificate", "DEMO-GMP-0902"),
                               ("fx-s4-5", "manufacturing_licence", "DEMO-MFG-LIC-0902")):
        api.post("/documents", headers=h, data=form(crid, typeCode=code, number=number),
                 files={"file": ("doc.pdf", pdf_bytes(number), "application/pdf")})
    save("application_submit", api.post("/onboarding/submit", headers=h, json={"clientRequestId": "fx-s4-6"}), 200)
    save("applications_regulator", api.get("/account-applications", R), 200)
    save("application_detail", api.get(f"/account-applications/{uid}", R), 200)
    save("application_decision", api.post(f"/account-applications/{uid}/decision", R, json={
        "decision": "request_correction", "remarks": "Fixture: upload a clearer licence.",
        "clientRequestId": "fx-s4-7"}), 200)
    save("onboarding_correction", api.get("/onboarding", headers=h), 200)



def stage8(api, save) -> None:
    """Stage 8: real ledger responses – a fresh contract on an isolated Anvil chain, real transactions."""
    import socket
    import subprocess
    import tempfile
    import time

    from eth_account import Account

    from app.chain import api as chain_api
    from app.chain.deploy import deploy
    from app.chain.worker import LedgerWorker
    from app.firebase import db

    anvil = BACKEND.parent / "tools" / "foundry" / "anvil.exe"
    port = _free_port()
    proc = subprocess.Popen([str(anvil), "--port", str(port), "--chain-id", "31337", "--gas-price", "0",
                             "--base-fee", "0", "--accounts", "1", "--silent"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as sk:
                if sk.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        url = f"http://127.0.0.1:{port}"
        tmp = Path(tempfile.mkdtemp())
        admin, writer = Account.create(), Account.create()
        deploy(url, admin.key.hex(), writer.address, network="anvil-test", expected_chain_id=31337,
               manifest_path=tmp / "anvil-test.json")
        (tmp / "writer.key").write_text("0x" + writer.key.hex().removeprefix("0x"), encoding="utf-8")
        os.environ.update(PHARMA_LEDGER_RPC_URLS=url, PHARMA_LEDGER_MANIFEST=str(tmp / "anvil-test.json"),
                          PHARMA_LEDGER_KEY_FILE=str(tmp / "writer.key"))
        chain_api.reset_ledger()
        # The Stage 4 fixtures above left the demo manufacturer without a valid licence: upload a fresh
        # (fictional) one first, exactly as a manufacturer would in the app.
        from tests.test_stage4_unit import pdf_bytes

        api.post("/documents", M, data={"typeCode": "manufacturing_licence", "number": "DEMO-MFG-LIC-0980",
                                         "clientRequestId": "fx-s8-lic", "issuedOn": "2026-01-10",
                                         "expiresOn": "2029-01-09",
                                         "issuingAuthority": "Academic Licensing Office (fictional)"},
                 files={"file": ("licence.pdf", pdf_bytes("DEMO-MFG-LIC-0980"), "application/pdf")})
        b = api.post("/batches", M, json={"clientRequestId": "fx-s8-1", "productId": "PRD-01",
                                          "batchNumber": "FX-S8-01", "manufacturedOn": "2026-11-01",
                                          "expiresOn": "2027-06-30", "totalUnits": 200, "cartonUnits": [100, 100]})
        assert b.status_code == 201, b.text
        b = b.json()
        bid, pid = b["batch"]["id"], b["packages"][0]["id"]
        save("ledger_evidence_pending", api.get(f"/ledger/evidence?ref={bid}", M), 200)
        w = LedgerWorker(db(), chain_api.get_ledger().settings, chain_api.get_ledger(), worker_id="fixtures")
        for _ in range(5):
            w.run_cycle()
        save("ledger_status_regulator", api.get("/ledger/status", R), 200)
        events = save("ledger_events_regulator", api.get("/ledger/events?limit=10", R), 200)
        eid = events["items"][0]["id"]
        detail = save("ledger_event_detail", api.get(f"/ledger/events/{eid}", R), 200)
        txh = detail["event"]["tx"]["hash"]
        save("ledger_evidence_manufacturer", api.get(f"/ledger/evidence?ref={bid}", M), 200)
        save("ledger_tx_detail", api.get(f"/ledger/tx/{txh}", R), 200)
        save("ledger_block_detail", api.get(f"/ledger/blocks/{detail['event']['tx']['blockNumber']}", R), 200)
        save("ledger_timeline_carton", api.get(f"/ledger/timeline/QR-{pid}", R), 200)
        save("ledger_verify_ok", api.post("/ledger/verify", R, json={"scope": "batch", "id": bid}), 200)
        # isolated TEST database only: an unauthorised change to the remaining units
        db().collection("packages").document(pid).update({"remainingUnits": 95})
        save("ledger_verify_mismatch", api.post("/ledger/verify", R, json={"scope": "carton", "id": pid}), 200)
        save("error_ledger_forbidden", api.post("/ledger/verify", P, json={"scope": "carton", "id": pid}), 403)
    finally:
        proc.terminate()
        for k in ("PHARMA_LEDGER_RPC_URLS", "PHARMA_LEDGER_MANIFEST", "PHARMA_LEDGER_KEY_FILE"):
            os.environ.pop(k, None)


def stage9(api, save) -> None:
    """Stage 9: real intelligent-surveillance responses (small synthetic training set, real Tesseract OCR)."""
    from dataclasses import replace

    from app import intel
    from app.firebase import db
    from ml.generator import generate
    from ml.train import train_all
    from seed.documents import render, upload_sample_specs

    generate("small", 21, _ML_TMP / "ds")
    train_all(_ML_TMP / "ds", activate=True)
    specs = {x.key: x for x in upload_sample_specs()}

    def up(spec, crid, replaces=None):
        data, mime = render(spec)
        form = {"typeCode": "gmp_certificate", "number": "DEMO-GMP-0103", "clientRequestId": crid,
                "issuingAuthority": "Academic GMP Inspection Office (fictional)", "issuedOn": "2026-01-15",
                "expiresOn": "2029-01-14"}
        r = api.post(f"/documents/{replaces}/replace" if replaces else "/documents", M, data=form,
                     files={"file": (f"{spec.key}.{'png' if mime == 'image/png' else 'pdf'}", data, mime)})
        assert r.status_code == 201, r.text
        return r.json()["document"]

    doc = up(specs["manufacturer-gmp-valid"], "fx-s9-1")
    intel.run_ocr(intel.queue_ocr(doc["id"]))
    save("intel_ocr_match", api.get(f"/intel/ocr?documentId={doc['id']}", M), 200)
    doc2 = up(replace(specs["manufacturer-gmp-valid"], key="wrong", number="DEMO-GMP-0193"), "fx-s9-2", doc["id"])
    intel.run_ocr(intel.queue_ocr(doc2["id"]))
    save("intel_ocr_mismatch", api.get(f"/intel/ocr?documentId={doc2['id']}", M), 200)
    # ML assessments of real received truck shipments + the demo pharmacy's activity
    for snap in db().collection("shipments").stream():
        x = snap.to_dict()
        if x.get("journeyId") and x.get("receivedPackageIds"):
            intel.assess("shipment", snap.id, "fixtures")
    intel.assess("pharmacy_week", "ORG-P01", "fixtures")
    save("intel_assessments_regulator", api.get("/intel/assessments", R), 200)
    save("intel_graph_research", api.get("/intel/graph?scope=research", R), 200)
    save("intel_graph_operational", api.post("/intel/graph/recompute", R), 200)
    save("intel_compliance_distributor", api.post("/intel/compliance/ORG-D01/assess", D), 200)
    save("intel_compliance_manufacturer", api.post("/intel/compliance/ORG-M01/assess", M), 200)
    save("intel_compliance_list", api.get("/intel/compliance", R), 200)
    save("intel_overview", api.get("/intel/overview", R), 200)
    save("intel_models_regulator", api.get("/intel/models", R), 200)
    save("intel_models_distributor", api.get("/intel/models", D), 200)
    findings = save("intel_findings_regulator", api.get("/intel/findings", R), 200)
    ocr_f = next(f for f in findings["items"] if f["kind"] == "ocr_registry")
    save("intel_finding_ocr", api.get(f"/intel/findings/{ocr_f['id']}", R), 200)
    ml_f = next((f for f in findings["items"] if f["kind"] == "ml_anomaly"), None)
    if ml_f:
        save("intel_finding_ml", api.get(f"/intel/findings/{ml_f['id']}", R), 200)
    save("intel_review", api.patch(f"/intel/findings/{ocr_f['id']}", R,
                                   json={"reviewStatus": "acknowledged", "note": "fixture"}), 200)
    save("error_intel_forbidden", api.get("/intel/overview", M), 403)


def stage10(api, save) -> None:
    """Stage 10: surveillance centre, India map (operational + research), state drill-down, triage, an
    investigation with clarification, response, review and a shared decision, the organisation inbox, a report."""
    save("s10_summary", api.get("/surveillance/summary", R), 200)
    save("s10_regions", api.get("/surveillance/regions", D), 200)
    save("s10_map_findings", api.get("/surveillance/map?layer=findings&period=all", R), 200)
    save("s10_map_transport", api.get("/surveillance/map?layer=transport&period=all", R), 200)
    save("s10_map_compliance", api.get("/surveillance/map?layer=compliance&period=all", R), 200)
    save("s10_map_research", api.get("/surveillance/map?mode=research&layer=ml", R), 200)
    save("s10_state_ka", api.get("/surveillance/states/KA?period=all", R), 200)
    save("s10_triage", api.get("/triage?size=25", R), 200)
    save("s10_triage_ack", api.post("/triage/action", R, json={"clientRequestId": "fx-t1", "source": "alert",
                                                               "id": "ALT-05", "action": "start_review"}), 200)
    save("s10_triage_history", api.get("/triage/alert/ALT-05/history", R), 200)
    save("s10_escalated", api.get("/triage/escalated", R), 200)
    case = save("s10_case_create", api.post("/investigations", R, json={
        "clientRequestId": "fx-c1", "title": "Stale depot sensor review", "summary": "Fixture case",
        "priority": "medium", "alertIds": ["ALT-05"]}), 201)["case"]
    cid = case["id"]
    clr = save("s10_clarification", api.post(f"/investigations/{cid}/clarifications", R, json={
        "clientRequestId": "fx-c2", "recipientType": "organization", "recipientId": "ORG-D01",
        "question": "Please explain why the depot sensor stopped reporting.", "refs": ["DEV-D01-AMB"], "dueDays": 5}),
        201)["clarification"]["id"]
    save("s10_mine_before", api.get("/clarifications/mine", D), 200)
    save("s10_respond", api.post(f"/clarifications/{clr}/respond", D, json={
        "clientRequestId": "fx-c3", "text": "The sensor battery was replaced; readings resumed."}), 200)
    api.post(f"/clarifications/{clr}/review", R, json={"clientRequestId": "fx-c4", "outcome": "accepted",
                                                       "remarks": "Thank you – accepted."})
    api.post(f"/investigations/{cid}/notes", R, json={"clientRequestId": "fx-c5", "text": "Internal fixture note"})
    save("s10_decision", api.post(f"/investigations/{cid}/decisions", R, json={
        "clientRequestId": "fx-c6", "type": "no_further_action", "reason": "Sensor fixed, explanation accepted",
        "confirm": True, "communicate": True, "targetOrgId": "ORG-D01"}), 201)
    save("s10_case_detail", api.get(f"/investigations/{cid}", R), 200)
    save("s10_cases", api.get("/investigations?status=all", R), 200)
    save("s10_mine_after", api.get("/clarifications/mine", D), 200)
    save("s10_report_state", api.get("/reports/state_summary?format=json&period=all", R), 200)
    save("error_s10_forbidden", api.get("/surveillance/summary", D), 403)


def stage11(api, save) -> None:
    """Stage 11: setup checklist, product catalogue with a draft product, facilities, trading relationships with a
    pending request, the synthetic registry and the compliance policy comparison."""
    save("s11_checklist_manufacturer", api.get("/setup/checklist", M), 200)
    save("s11_checklist_driver", api.get("/setup/checklist", DR), 200)
    created = save("s11_product_create", api.post("/catalogue/products", M, json={
        "clientRequestId": "fx-p1", "productCode": "DEMO-PRD-901", "name": "Demo Analgesic 25 mg tablets",
        "strength": "25 mg", "form": "Tablet", "category": "Analgesic (fictional)", "unitsPerCarton": 50,
        "storageProfileId": "SP-AMB", "shelfLifeDays": 720}), 201)["product"]
    save("s11_products", api.get("/catalogue/products", M), 200)
    save("s11_product_detail", api.get(f"/catalogue/products/{created['id']}", M), 200)
    save("s11_facilities_distributor", api.get("/facilities/mine", D), 200)
    save("s11_link_request", api.post("/supply-links/requests", P, json={
        "clientRequestId": "fx-l1", "counterpartyOrgId": "ORG-D02", "note": "Second supplier (fixture)"}), 201)
    save("s11_links_pharmacy", api.get("/supply-links", P), 200)
    save("s11_links_regulator", api.get("/supply-links", R), 200)
    save("s11_candidates", api.get("/supply-links/candidates?type=distributor", P), 200)
    save("s11_registry", api.get("/registry", R), 200)
    save("s11_registry_create", api.post("/registry", R, json={
        "clientRequestId": "fx-g1", "typeCode": "retail_licence", "referenceNumber": "DEMO-RT-LIC-0901",
        "holderName": "Fixture Demo Pharmacy", "holderReference": "ORG-P01",
        "issuingAuthority": "Demo Retail Licensing Cell (fictional)", "issuedAt": "2025-01-01",
        "expiresAt": "2030-01-01"}), 201)
    api.post("/intel/compliance/ORG-W01/assess?policy=1.0", R)
    save("s11_compliance_v11", api.post("/intel/compliance/ORG-W01/assess", R), 200)
    save("s11_compliance_compare", api.get("/compliance/ORG-W01/compare", R), 200)
    save("error_s11_registry_forbidden", api.get("/registry", D), 403)


if __name__ == "__main__":
    main()
