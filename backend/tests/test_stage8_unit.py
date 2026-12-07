"""Stage 8 unit tests (no emulator, no blockchain): canonical hashing test vectors, the
transactional outbox on the in-memory store, patient privacy, migration planning and the
evidence-based state reconstruction used by integrity verification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.chain import canonical as C
from app.chain import events as E
from app.chain import migration as M
from app.chain import verify as V
from app.errors import ApiError
from app import operations as ops

UTC = timezone.utc
T0 = datetime(2026, 11, 30, 12, 0, 0, 123456, tzinfo=UTC)


# ------------------------------------------------------------------ canonical serialization (Module F)

def test_keccak_is_ethereum_keccak_not_sha3():
    # Known Keccak-256 of the empty string (differs from SHA3-256 a7ffc6f8…).
    assert C.keccak_hex(b"") == "0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"


def test_canonical_vector_bytes_and_hash():
    env = C.envelope(event_type="DISPENSING", event_key="DISPENSING|DSP-90", origin="native", operation_time=T0,
                     payload={"units": 10, "packageId": "PKG-900", "qrId": "QR-PKG-900", "note": None,
                              "cartons": ["PKG-2", "PKG-1"], "ok": True})
    b = C.canonical_bytes(env)
    assert b == (b'{"eventKey":"DISPENSING|DSP-90","eventType":"DISPENSING","operationTime":"2026-11-30T12:00:00.123Z",'
                 b'"origin":"native","payload":{"cartons":["PKG-2","PKG-1"],"note":null,"ok":true,'
                 b'"packageId":"PKG-900","qrId":"QR-PKG-900","units":10},"schema":"pharmasentinel.ledger/1",'
                 b'"schemaVersion":1}')
    # Deterministic test vectors (also in docs/BLOCKCHAIN_INTEGRITY_RULES.md §2.3).
    assert C.payload_hash(env) == C.keccak_hex(b) == VECTOR_HASH
    assert C.event_id("DISPENSING|DSP-90") == "0xf9c1bc61788cc30efea6cfbaf7872fa2ce186a3e3276a104dba1f49d17c1b4aa"
    assert C.entity_ref("CARTON", "PKG-900") == "0x257997167eae9b74c044b1693e9b2c8a204476f32688bab377b3dec73fbb02fe"


VECTOR_HASH = "0x853a9065d8b9648bbd89b942f6e9e8bdd56005c9c480950398c422ae12b21af6"


def test_vector_documented():
    from pathlib import Path

    doc = Path(__file__).resolve().parents[2] / "docs" / "BLOCKCHAIN_INTEGRITY_RULES.md"
    assert VECTOR_HASH in doc.read_text(encoding="utf-8"), "the documented test vector must equal the implementation"


def test_key_order_and_unicode_normalisation_do_not_change_the_hash():
    a = {"b": 1, "a": {"y": "é", "x": [3, 2]}}
    b = {"a": {"x": [3, 2], "y": "é"}, "b": 1}  # decomposed é
    assert C.canonical_bytes(a) == C.canonical_bytes(b)
    assert C.canonical_bytes({"x": [1, 2]}) != C.canonical_bytes({"x": [2, 1]})  # array order is significant


@pytest.mark.parametrize("bad", [{"x": 1.5}, {"x": datetime(2026, 1, 1)}, {1: "a"}, {"x": object()}])
def test_canonical_refuses_ambiguous_values(bad):
    with pytest.raises(C.CanonicalError):
        C.canonical_bytes(bad)


def test_ids_are_deterministic_and_distinct():
    assert C.event_id("BATCH_CREATED|BAT-11") == C.event_id("BATCH_CREATED|BAT-11")
    assert C.event_id("BATCH_CREATED|BAT-11") != C.event_id("BATCH_CREATED|BAT-12")
    assert C.entity_ref("batch", "BAT-11") == C.entity_ref("BATCH", "BAT-11")


def test_timestamps_milliseconds_utc():
    ist = timezone(timedelta(hours=5, minutes=30))
    assert C.format_time(datetime(2026, 11, 30, 17, 30, 0, 5000, tzinfo=ist)) == "2026-11-30T12:00:00.005Z"


# ------------------------------------------------------------------ privacy

def test_personal_fields_are_refused_in_payloads():
    for key in ("patientId", "patientRef", "prescriptionId", "referralId", "fingerprint", "email", "uid",
                "dispensingRef"):
        with pytest.raises(ValueError):
            E.build_event(event_type="DISPENSING", event_key="X|1", operation_time=T0, payload={"nested": {key: "x"}},
                          entity_type="CARTON", entity_id="PKG-1", refs=[], org_ids=[], created_at=T0)


# ------------------------------------------------------------------ outbox on the memory store (Module G)

def _batch_req(n="S8-UNIT-1"):
    return {"clientRequestId": "u8-" + n, "productId": "PRD-01", "batchNumber": n, "manufacturedOn": "2026-11-01",
            "expiresOn": "2027-06-01", "totalUnits": 300, "cartonUnits": [100, 100, 100]}


def test_business_commit_writes_outbox_events(mem):
    before = len(mem.all("ledger_events"))
    out = mem.run("USR-M01", ops.create_batch, _batch_req())
    evs = [e for e in mem.all("ledger_events")][before:]
    types = sorted(e["eventType"] for e in evs)
    assert types == ["BATCH_CREATED", "CARTONS_REGISTERED"]
    reg = next(e for e in evs if e["eventType"] == "CARTONS_REGISTERED")
    assert reg["status"] == "pending" and reg["tx"] is None and reg["sequence"] is None
    assert [c["qrId"] for c in reg["snapshot"]["payload"]["cartons"]] == [p["qrId"] for p in out["packages"]]
    assert C.keccak_hex(reg["canonical"].encode()) == reg["payloadHash"] == C.payload_hash(reg["snapshot"])
    assert reg["id"] == C.event_id(reg["eventKey"])


def test_failed_business_operation_creates_no_event(mem):
    before = len(mem.all("ledger_events"))
    bad = {**_batch_req("S8-UNIT-2"), "cartonUnits": [100, 100]}  # quantity mismatch -> ApiError
    with pytest.raises(ApiError):
        mem.run("USR-M01", ops.create_batch, bad)
    assert len(mem.all("ledger_events")) == before


def test_idempotent_retry_creates_no_second_event(mem):
    mem.run("USR-M01", ops.create_batch, _batch_req("S8-UNIT-3"))
    n = len(mem.all("ledger_events"))
    mem.run("USR-M01", ops.create_batch, _batch_req("S8-UNIT-3"))  # same clientRequestId -> stored response
    assert len(mem.all("ledger_events")) == n


# ------------------------------------------------------------------ migration plan (Module J)

def _snapshot(mem):
    return {c: {(d.get("id") or d.get("uid")): d for d in mem.all(c)} for c in M.COLS}


def test_migration_plan_is_deterministic_and_honest(mem):
    snap = _snapshot(mem)
    a, rep_a = M.plan(snap, T0)
    b, _ = M.plan(snap, T0)
    assert [e["id"] for e in a] == [e["id"] for e in b] and [e["payloadHash"] for e in a] == [e["payloadHash"] for e in b]
    baselines = [e for e in a if e["origin"] == "baseline"]
    assert len(baselines) == len(snap["packages"]) == rep_a["baseline"]
    assert all(e["eventType"] == "BASELINE_CHECKPOINT" for e in baselines)
    retro = [e for e in a if e["origin"] == "retrospective"]
    assert all("retrospective" in e["snapshot"]["payload"]["evidenceBasis"] for e in retro)
    # Seed records without stored times are reported, never invented.
    assert rep_a["insufficient"]
    for e in a:
        E._check_private(e["snapshot"])


# ------------------------------------------------------------------ reconstruction (Module K)

def _ev(etype, payload, n, origin="native", cartons=("PKG-900",)):
    ev = E.build_event(event_type=etype, event_key=f"{etype}|{n}", operation_time=T0, payload=payload,
                       entity_type="CARTON", entity_id="PKG-900", refs=list(cartons), org_ids=["ORG-P01"],
                       created_at=T0 + timedelta(seconds=n), origin=origin, carton_ids=cartons)
    ev["status"] = "confirmed"
    return ev


def _lifecycle():
    reg = _ev("CARTONS_REGISTERED", {"batchId": "BAT-90", "cartons": [
        {"packageId": "PKG-900", "qrId": "QR-PKG-900", "initialUnits": 100, "ownerOrgId": "ORG-M01",
         "custodianType": "facility", "custodianId": "FAC-M01"}]}, 1)
    rcv = _ev("PHARMACY_RECEIPT", {"receivedCartons": [{"packageId": "PKG-900"}], "heldCartons": [],
                                   "ownerAfter": "ORG-P01", "custodyAfter": {"type": "facility", "id": "FAC-P01"}}, 2)
    disp = _ev("DISPENSING", {"units": 10, "cartonUnitsBefore": 100, "cartonUnitsAfter": 90}, 3)
    return [reg, rcv, disp]


def test_expected_state_100_minus_10_is_90():
    st, issues, _ = V.expected_state("PKG-900", _lifecycle())
    assert not issues
    assert (st["initialUnits"], st["remainingUnits"], st["dispensedUnits"]) == (100, 90, 10)
    assert (st["ownerOrgId"], st["custodianType"], st["custodianId"]) == ("ORG-P01", "facility", "FAC-P01")


def test_baseline_restarts_reconstruction_and_retrospective_is_timeline_only():
    base = _ev("BASELINE_CHECKPOINT", {"initialUnits": 100, "remainingUnits": 70, "dispensedUnits": 30,
                                       "ownerOrgId": "ORG-P01", "custodianType": "facility",
                                       "custodianId": "FAC-P01", "held": False}, 10, origin="baseline")
    retro = _ev("DISPENSING", {"units": 50, "cartonUnitsBefore": 100, "cartonUnitsAfter": 50}, 11,
                origin="retrospective")
    later = _ev("DISPENSING", {"units": 5, "cartonUnitsBefore": 70, "cartonUnitsAfter": 65}, 12)
    st, issues, used = V.expected_state("PKG-900", [*_lifecycle(), base, retro, later])
    assert not issues and st["remainingUnits"] == 65 and st["dispensedUnits"] == 35 and st["basis"] == "baseline"
    assert retro not in used


def test_snapshot_tampering_is_detected_without_a_chain():
    ev = _lifecycle()[2]
    ev["snapshot"]["payload"]["units"] = 5
    chk = V.check_event(ev, None, {})
    assert chk["status"] == V.PAYLOAD


def test_pending_evidence_is_not_tampering():
    evs = _lifecycle()
    evs[2]["status"] = "pending"
    chk = V.check_event(evs[2], None, {})
    assert chk["status"] == V.PENDING


# ------------------------------------------------------------------ coordinated chain backup (Module O)

def _besunet(monkeypatch, tmp_path):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "blockchain" / "scripts" / "besunet.py"
    spec = importlib.util.spec_from_file_location("besunet_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    net = tmp_path / "network-data"
    (net / "node1" / "data").mkdir(parents=True)
    (net / "genesis.json").write_text('{"config": {}}', encoding="utf-8")
    (net / "node1" / "data" / "db.bin").write_bytes(b"chain-bytes-1")
    (net / "node1" / "besu.log").write_text("log lines are not copied", encoding="utf-8")
    manifest = tmp_path / "deployment" / "besu-local.json"
    manifest.parent.mkdir()
    manifest.write_text('{"contractAddress": "0x1"}', encoding="utf-8")
    monkeypatch.setattr(mod, "NET", net)
    monkeypatch.setattr(mod, "BC", tmp_path)
    monkeypatch.setattr(mod, "MANIFEST", manifest)
    monkeypatch.setattr(mod, "running", lambda n: False)
    return mod, net, tmp_path / "backups"


def test_chain_backup_is_verified_and_a_failed_backup_keeps_the_previous_copy(monkeypatch, tmp_path):
    mod, net, backups = _besunet(monkeypatch, tmp_path)
    assert mod.backup(backups) is True
    good = (backups / "latest" / "checksums.json").read_text(encoding="utf-8")
    assert (backups / "latest" / "network-data" / "node1" / "data" / "db.bin").read_bytes() == b"chain-bytes-1"
    assert not (backups / "latest" / "network-data" / "node1" / "besu.log").exists()
    (net / "node1" / "data" / "db.bin").write_bytes(b"chain-bytes-2")
    assert mod.backup(backups, fail_verify=True) is False
    assert (backups / "latest" / "checksums.json").read_text(encoding="utf-8") == good, "previous copy untouched"
    assert not (backups / ".saving").exists()
    assert mod.backup(backups) is True and (backups / "previous").exists()


def test_chain_backup_refused_while_nodes_run(monkeypatch, tmp_path):
    mod, net, backups = _besunet(monkeypatch, tmp_path)
    monkeypatch.setattr(mod, "running", lambda n: True)
    assert mod.backup(backups) is False and not backups.exists()


def test_chain_restore_moves_current_data_aside_and_verifies(monkeypatch, tmp_path):
    mod, net, backups = _besunet(monkeypatch, tmp_path)
    assert mod.backup(backups)
    (net / "node1" / "data" / "db.bin").write_bytes(b"damaged")
    assert mod.restore(backups) is True
    assert (net / "node1" / "data" / "db.bin").read_bytes() == b"chain-bytes-1"
    aside = [p for p in tmp_path.iterdir() if p.name.startswith("network-data.before-restore-")]
    assert len(aside) == 1 and (aside[0] / "node1" / "data" / "db.bin").read_bytes() == b"damaged", "nothing deleted"
