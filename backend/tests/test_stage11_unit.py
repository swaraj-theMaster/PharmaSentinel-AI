"""Stage 11 unit tests (no emulator): compliance policy 1.1 adjustments, quantity conservation with write-offs in
the verifier, companion-contract event routing, product specification validation rules, trading-pair rules,
canonical state list, settings for the companion manifest and the withdrawn-registry OCR outcome."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from analytics import compliance as CP
from app import admin as AD
from app import domain as D
from app.chain import canonical as C
from app.chain import events as E
from app.chain import verify as V
from app.chain.config import LedgerSettings
from tests.test_stage9_unit import _assess, _facts, _spec, ocr_ready


def _ts(res):
    c = next(x for x in res["components"] if x["component"] == "transport_storage")
    return {r for d in c["deductions"] for r in d["refs"]}, c


# ------------------------------------------------------------------ compliance 1.1
def test_policy_11_keeps_weights_and_10_results_unchanged():
    f = _facts(storageAlerts=[{"id": "ALT-1", "title": "Excursion", "classification": None, "correlationKey": None}])
    r10, r11 = CP.score(f), CP.score_v11(f)
    assert r10["policyVersion"] == "demo-compliance-1.0" and r11["policyVersion"] == "demo-compliance-1.1"
    assert {c["component"]: c["weight"] for c in r10["components"]} == \
        {c["component"]: c["weight"] for c in r11["components"]} == CP.WEIGHTS
    assert r10["overallScore"] == r11["overallScore"], "without review classifications both policies agree"


def test_policy_11_false_alarm_duplicate_correlation_and_no_action():
    alerts = [
        {"id": "ALT-1", "title": "Excursion A", "classification": None, "correlationKey": "storage:SHP-1"},
        {"id": "ALT-2", "title": "Excursion A again", "classification": None, "correlationKey": "storage:SHP-1"},
        {"id": "ALT-3", "title": "Excursion B", "classification": "false_alarm", "correlationKey": "storage:SHP-2"},
        {"id": "ALT-4", "title": "Excursion C", "classification": "duplicate_incident", "duplicateOf": "ALT-1",
         "correlationKey": "storage:SHP-3"},
        {"id": "ALT-5", "title": "Excursion D", "classification": None, "reviewStatus": "resolved",
         "correlationKey": "storage:SHP-4"},
        {"id": "ALT-6", "title": "Excursion E", "classification": "confirmed_violation_corrected",
         "correlationKey": "storage:SHP-5"},
        {"id": "ALT-7", "title": "Excursion F", "classification": "duplicate_incident", "duplicateOf": "ALT-99",
         "correlationKey": "storage:SHP-6"},
    ]
    r10 = CP.score(_facts(storageAlerts=alerts))
    r11 = CP.score_v11(_facts(storageAlerts=alerts))
    refs10, _ = _ts(r10)
    refs11, ts11 = _ts(r11)
    assert refs10 == {f"ALT-{i}" for i in range(1, 8)}, "policy 1.0 unchanged: every alert counts"
    assert refs11 == {"ALT-1", "ALT-5", "ALT-6", "ALT-7"}
    acts = {n["alertId"]: n["action"] for n in r11["reviewAdjustments"]}
    assert acts["ALT-2"] == "correlated_duplicate" and acts["ALT-3"] == "deduction_removed"
    assert acts["ALT-4"] == "deduction_removed" and acts["ALT-5"] == "kept" and acts["ALT-6"] == "kept"
    assert acts["ALT-7"] == "kept", "a duplicate of something not counted keeps its deduction"
    assert r11["overallScore"] > r10["overallScore"]


def test_policy_11_infrastructure_only_for_sensor_alerts_and_flags_stay():
    f = _facts(deviceAlerts=[{"id": "ALT-D", "classification": "infrastructure_interruption"}],
               storageAlerts=[{"id": "ALT-S", "title": "x", "classification": "infrastructure_interruption"}],
               integrityAlertsOpen=[{"id": "ALT-I", "entityId": "PKG-9"}])
    r = CP.score_v11(f)
    refs, _ = _ts(r)
    assert "ALT-D" not in refs and "ALT-S" in refs
    assert r["priorityReview"] and any(x["flag"] == "confirmed_integrity_mismatch" for x in r["priorityFlags"]), \
        "a critical integrity mismatch stays a priority flag regardless of the score"


def test_policy_11_missing_evidence_is_never_100_and_compare_explains():
    r = CP.score_v11(_facts(role="pharmacy", cartonsHeld=[], receiptsInPeriod=0, journeysAsSender=0,
                            journeysAsReceiver=0, facilitySensors=0,
                            roleSpecific={"dispensings": 0, "blockedDispensing": []},
                            ledger={"confirmed": 0, "pending": 0, "failed": 0, "mismatch": 0, "pendingOld": 0},
                            requiredDocTypes=["retail_licence"], documents=[]))
    assert r["overallScore"] is None and r["reliability"] == "insufficient"
    a = CP.score(_facts(storageAlerts=[{"id": "ALT-1", "title": "x"}]))
    b = CP.score_v11(_facts(storageAlerts=[{"id": "ALT-1", "title": "x", "classification": "false_alarm"}]))
    diff = CP.compare(a, b)
    assert any("Different policy" in d for d in diff) and any("ALT-1" in d for d in diff)
    assert CP.compare(None, b) == ["First assessment of this organisation with this policy."]


# ------------------------------------------------------------------ quantity conservation + verifier
def _loss_event(pid="PKG-1", before=100):
    t = datetime(2026, 12, 2, tzinfo=UTC)
    ev = E.build_event(event_type="CARTON_LOSS_DISPOSITION", event_key=f"CARTON_LOSS_DISPOSITION|{pid}|RDC-1",
                       operation_time=t, created_at=t, entity_type="PACKAGE", entity_id=pid, refs=[pid],
                       org_ids=["ORG-W01"], carton_ids=[pid],
                       payload={"caseId": "CASE-1", "decisionId": "RDC-1", "packageId": pid, "qrId": f"QR-{pid}",
                                "batchId": "BAT-1", "shipmentId": "SHP-1", "unitsBefore": before,
                                "writtenOffUnits": before, "remainingAfter": 0, "initialUnits": before,
                                "lastKnownCustody": {"type": "driver", "id": "DRV-1"},
                                "lastKnownOwnerOrgId": "ORG-W01", "policy": "demo-loss-disposition-1.0",
                                "official": False})
    return ev


def test_loss_event_goes_to_the_companion_contract_and_carries_no_free_text():
    ev = _loss_event()
    assert ev["contract"] == "reconciliation" and ev["eventTypeCode"] == 1
    assert E.contract_of("BATCH_CREATED") == "ledger" and E.build_event is not None
    assert ev["payloadHash"] == C.payload_hash(ev["snapshot"])
    with pytest.raises(ValueError):
        E.build_event(event_type="CARTON_LOSS_DISPOSITION", event_key="x", operation_time=datetime.now(UTC),
                      created_at=datetime.now(UTC), entity_type="PACKAGE", entity_id="P", refs=[], org_ids=[],
                      payload={"remarks": "free text is forbidden on-chain"})


def test_verifier_state_and_conservation_include_written_off_units():
    state = V._blank()
    state.update({"known": True, "initialUnits": 100, "remainingUnits": 100, "dispensedUnits": 0})
    assert V.apply_event(state, _loss_event(), "PKG-1") == []
    assert state["remainingUnits"] == 0 and state["writtenOffUnits"] == 100
    rec = V.recorded_state({"initialUnits": 100, "remainingUnits": 0, "dispensedUnits": 0, "writtenOffUnits": 100,
                            "state": "written_off"})
    assert rec["initialUnits"] == rec["remainingUnits"] + rec["dispensedUnits"] + rec["writtenOffUnits"]
    in_transit = V.recorded_state({"initialUnits": 100, "remainingUnits": 0, "writtenOffUnits": 100,
                                   "state": "written_off"})        # never opened: no dispensedUnits field at all
    assert in_transit["dispensedUnits"] == 0 and in_transit["writtenOffUnits"] == 100
    legacy = V.recorded_state({"initialUnits": 100, "remainingUnits": 90, "dispensedUnits": 10, "state": "available"})
    assert legacy["writtenOffUnits"] == 0, "records before Stage 11 had no write-off operation at all"
    wrong = V._blank()
    wrong.update({"known": True, "initialUnits": 100, "remainingUnits": 80, "dispensedUnits": 20})
    assert V.apply_event(wrong, _loss_event(before=100), "PKG-1"), "a disposition must match the earlier evidence"


def test_companion_manifest_path_and_validation(tmp_path):
    s = LedgerSettings(mode="anvil", network="anvil-test", chain_id=31337, consensus="Anvil", rpc_urls=("x",),
                       manifest_path=tmp_path / "anvil-test.json", key_file=None)
    assert s.recon_path == tmp_path / "anvil-test-reconciliation.json" and s.recon_manifest() is None
    s.recon_path.write_text('{"chainId": 31337, "network": "anvil-test", "contract": "PharmaSentinelLedger"}')
    with pytest.raises(Exception):
        s.recon_manifest()
    s.recon_path.write_text('{"chainId": 1, "network": "anvil-test", "contract": "PharmaSentinelReconciliation"}')
    with pytest.raises(Exception):
        s.recon_manifest()


def test_original_contract_artifact_is_unchanged():
    import hashlib

    art = Path(__file__).resolve().parents[2] / "blockchain" / "artifacts" / "PharmaSentinelLedger.json"
    assert hashlib.sha256(art.read_bytes()).hexdigest() == \
        "b23f2bc4ad332148300b713b40a6f6b2cb5f9b8a986a7379f866cb4ee192a771"


# ------------------------------------------------------------------ catalogue / admin rules
class _Ctx:
    def get(self, col, doc_id):
        if col == "storage_profiles":
            return {"SP-AMB": {"id": "SP-AMB", "minTempC": 15, "maxTempC": 25, "minHumidityPct": 30,
                               "maxHumidityPct": 60}}.get(doc_id)
        return None


def test_product_specification_validation():
    from app import catalogue as CAT
    from app.errors import ApiError

    ok = CAT.validate_spec(_Ctx(), {"name": "Demo tablets", "strength": "5 mg", "form": "Tablet",
                                    "category": "Analgesic", "unitsPerCarton": 100, "storageProfileId": "SP-AMB",
                                    "shelfLifeDays": 365})
    assert ok["unitsPerCarton"] == 100
    for bad in ({"unitsPerCarton": 0}, {"unitsPerCarton": True}, {"storageProfileId": "SP-NONE"},
                {"form": "Potion"}, {"shelfLifeDays": 10}):
        with pytest.raises(ApiError):
            CAT.validate_spec(_Ctx(), {**ok, **bad})
    assert "dosage" not in " ".join(CAT.SPEC_FIELDS).lower(), "no dosage recommendation is stored"


def test_trading_pairs_states_and_registry_types():
    assert AD.FORWARD == {("manufacturer", "warehouse"), ("warehouse", "distributor"), ("distributor", "pharmacy")}
    assert len(D.STATE_NAMES) == 36 and D.STATE_NAMES["TG"] == "Telangana" and "TS" not in D.STATE_NAMES
    assert "driving_licence" in AD.REGISTRY_TYPES and "registry_out" in dir(AD)
    out = AD.registry_out({"id": "R", "groundTruth": {"x": 1}, "expectedOutcome": "match"})
    assert "groundTruth" not in out and "expectedOutcome" not in out
    assert "completed_with_loss" in D.ORDER_CLOSED and D.SHIPMENT_LABELS["received_with_loss"]


@ocr_ready
def test_withdrawn_registry_entry_is_never_a_match():
    reg = {"DEMO-GMP-0777": {"id": "REG-T", "referenceNumber": "DEMO-GMP-0777", "holderName": "Unit Test Labs (demo)",
                             "typeCode": "gmp_certificate", "issuedAt": datetime(2026, 1, 10, tzinfo=UTC),
                             "expiresAt": datetime(2029, 1, 9, tzinfo=UTC), "registryStatus": "withdrawn"}}
    _o, _f, a = _assess(_spec(), registry=reg)
    assert a["outcome"] == "registry_mismatch" and "withdrawn" in " ".join(a["reasons"])
