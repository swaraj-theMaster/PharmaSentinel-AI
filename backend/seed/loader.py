"""Writes generated data to the Firebase emulators, reads it back, resets it.

Every function first calls :func:`app.firebase.settings`, which refuses to run
unless the project ID starts with ``demo-`` and every emulator host is a local
address – so these destructive helpers can never touch a real project.
"""

from __future__ import annotations

from google.cloud.firestore_v1.base_query import FieldFilter

import csv
import json
from datetime import datetime
from pathlib import Path

import requests
from firebase_admin import db as rtdb

from app.firebase import admin_app, auth_client, db, settings
from app.records import to_wire
from app.store import COLLECTIONS, doc_id_field

BATCH_LIMIT = 400


def _assert_local() -> None:
    s = settings()  # raises ConfigError for anything non-local / non-demo
    assert s.project_id.startswith("demo-")


def wipe_firestore() -> int:
    """Deletes every document through the emulator's reset endpoint (fast) with a fallback."""
    _assert_local()
    s = settings()
    url = f"http://{s.firestore_host}/emulator/v1/projects/{s.project_id}/databases/(default)/documents"
    r = requests.delete(url, timeout=30)
    if r.status_code == 200:
        return -1
    client = db()
    n = 0
    for name in COLLECTIONS:
        for snap in client.collection(name).stream():
            snap.reference.delete()
            n += 1
    return n


def wipe_auth() -> None:
    _assert_local()
    s = settings()
    r = requests.delete(f"http://{s.auth_host}/emulator/v1/projects/{s.project_id}/accounts", timeout=30)
    r.raise_for_status()


def wipe_rtdb() -> None:
    _assert_local()
    rtdb.reference("/", app=admin_app()).delete()


def reset_all() -> None:
    wipe_firestore()
    wipe_auth()
    wipe_rtdb()
    wipe_storage()


def write_collections(col: dict[str, list[dict]]) -> dict[str, int]:
    _assert_local()
    client = db()
    batch = client.batch()
    pending = 0
    counts: dict[str, int] = {}
    for name, docs in col.items():
        if name not in COLLECTIONS:
            raise ValueError(f"Unknown collection {name}")
        key = doc_id_field(name)
        for d in docs:
            batch.set(client.collection(name).document(str(d[key])), d)
            pending += 1
            if pending >= BATCH_LIMIT:
                batch.commit()
                batch = client.batch()
                pending = 0
        counts[name] = len(docs)
    if pending:
        batch.commit()
    return counts


def create_auth_accounts(accounts: list[dict]) -> int:
    _assert_local()
    auth = auth_client()
    for a in accounts:
        auth.create_user(uid=a["uid"], email=a["email"], password=a["password"], display_name=a["displayName"],
                         email_verified=False, disabled=False)
    return len(accounts)


def list_auth_accounts() -> list[dict]:
    _assert_local()
    auth = auth_client()
    return [{"uid": u.uid, "email": u.email, "disabled": u.disabled} for u in auth.list_users().iterate_all()]


def mirror_rtdb(col: dict[str, list[dict]]) -> None:
    """Static snapshots for the Realtime Database (future live journeys / telemetry, Stage 6)."""
    _assert_local()
    root = rtdb.reference("/", app=admin_app())
    telemetry = {d["deviceId"]: {"latest": to_wire({k: v for k, v in d.items() if k != "seq"})}
                 for d in col.get("iot_devices", [])}
    journeys = {j["id"]: {"live": to_wire({k: v for k, v in j.items() if k != "seq"})} for j in col.get("journeys", [])}
    root.update({"telemetry": telemetry, "journeys": journeys,
                 "meta": {"note": "Static Stage 3 snapshot. Live simulation arrives in Stage 6.", "simulated": True}})


def storage_connection_test() -> dict:
    """Uploads and reads back one small text object in the Storage emulator."""
    _assert_local()
    s = settings()
    host = s.emulator_hosts["FIREBASE_STORAGE_EMULATOR_HOST"]
    name = "system/connection-test.txt"
    body = b"PharmaSentinel AI Stage 3 storage emulator connection test (no real documents)."
    up = requests.post(f"http://{host}/upload/storage/v1/b/{s.storage_bucket}/o",
                       params={"uploadType": "media", "name": name}, data=body,
                       headers={"Content-Type": "text/plain", "Authorization": "Bearer owner"}, timeout=30)
    up.raise_for_status()
    down = requests.get(f"http://{host}/download/storage/v1/b/{s.storage_bucket}/o/{requests.utils.quote(name, safe='')}",
                        params={"alt": "media"}, headers={"Authorization": "Bearer owner"}, timeout=30)
    down.raise_for_status()
    return {"bucket": s.storage_bucket, "object": name, "bytes": len(down.content), "matches": down.content == body}


def read_all() -> dict[str, list[dict]]:
    _assert_local()
    client = db()
    out: dict[str, list[dict]] = {}
    for name in COLLECTIONS:
        docs = [snap.to_dict() for snap in client.collection(name).stream()]
        if docs:
            out[name] = docs
    return out


def seed_info() -> dict | None:
    snap = db().collection("system").document("seed").get()
    return snap.to_dict() if snap.exists else None


def write_seed_info(info: dict) -> None:
    db().collection("system").document("seed").set(info)


def export_json(col: dict[str, list[dict]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(to_wire(col), indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")


def export_csv(col: dict[str, list[dict]], folder: Path) -> list[Path]:
    """Optional research export: one CSV per collection (lists/dicts JSON-encoded)."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, docs in sorted(col.items()):
        if not docs or name in ("idempotency_keys",):
            continue
        fields = sorted({k for d in docs for k in d})
        path = folder / f"{name}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            for d in docs:
                row = {}
                for k in fields:
                    v = to_wire(d.get(k))
                    row[k] = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                w.writerow(row)
        written.append(path)
    return written


def now_iso() -> str:
    return to_wire(datetime.now().astimezone())


# ===================================================================== Stage 4: files in the Storage emulator


def storage_client():
    from app.storage import get_storage_client

    _assert_local()
    s = settings()
    return get_storage_client(s)


def wipe_storage() -> int:
    """Deletes every object of the emulator bucket (documents and test files)."""
    client = storage_client()
    n = 0
    for obj in client.list(prefix=""):
        client.delete(obj.name)
        n += 1
    return n


def upload_seed_files(col: dict[str, list[dict]]) -> int:
    from .baseline import seed_files

    client = storage_client()
    files = seed_files(col)
    for path, data, mime in files:
        client.upload(path, data, mime, {"seed": "true"})
    return len(files)


def upgrade_to_stage4() -> dict:
    """Additive Stage 3 → Stage 4 upgrade of an EXISTING database (run by ``ensure``).

    Only adds what Stage 4 needs and never changes operational records:
    * seeded documents (matched by ID + owner + number) get the Stage 4 metadata
      fields they are missing, and their sample file is uploaded if absent;
    * the fictional reference registry and missing ID counters are added;
    * pending users without an application get a draft application.
    Documents created by users are not touched."""
    from app.clock import UTC
    from app.documents import LABEL_TO_CODE, POLICY_ID

    from .baseline import DOCUMENTS_VERSION, build_baseline
    from .documents import WATERMARK, registry_records, render, spec_for_seed_document

    client = db()
    store = storage_client()
    base = build_baseline()
    base_docs = {d["id"]: d for d in base["documents"]}
    names = {s.id: s.to_dict().get("name") for s in client.collection("organizations").stream()}
    names.update({s.id: s.to_dict().get("displayName") for s in client.collection("drivers").stream()})
    changed = {"documents": 0, "files": 0, "registry": 0, "counters": 0, "applications": 0}
    specs = {}
    for snap in client.collection("documents").stream():
        d = snap.to_dict()
        b = base_docs.get(d["id"])
        if b is None or b["ownerId"] != d["ownerId"] or b["number"] != d["number"]:
            continue  # not a seeded document (or changed by a user): leave it alone
        updates = {}
        if not d.get("typeCode"):
            updates["typeCode"] = LABEL_TO_CODE.get(d["type"].lower(), b["typeCode"])
        live = {**d, **updates}
        spec = spec_for_seed_document(live, names.get(d["ownerId"]) or d["ownerId"])
        specs[d["id"]] = spec
        if not d.get("storagePath"):
            data, mime = render(spec)
            ext = "png" if mime == "image/png" else "pdf"
            import hashlib

            path = f"documents/{d['ownerId']}/seed-{d['id']}.{ext}"
            store.upload(path, data, mime, {"seed": "true"})
            changed["files"] += 1
            updates.update({"storagePath": path, "fileName": f"{spec.key}.{ext}", "mimeType": mime,
                            "sizeBytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                            "pages": 1 if ext == "pdf" else None, "uploadedAt": d.get("submittedAt"),
                            "uploadedBy": "seed", "uploadedByLabel": "Synthetic seed data",
                            "sampleWatermark": WATERMARK})
        for key, value in (("ownerType", "driver" if d["ownerId"].startswith("DRV-") else "organization"),
                           ("issuingAuthority", spec.authority), ("issuedAt", spec.issued), ("version", 1),
                           ("reviewDecision", None), ("reviewRemarks", None), ("replacesDocumentId", None),
                           ("replacedByDocumentId", None), ("verificationPolicy", POLICY_ID), ("verified", False)):
            if key not in d:
                updates[key] = value
        if updates:
            snap.reference.update(updates)
            changed["documents"] += 1
    for rec in registry_records(specs):
        ref = client.collection("reference_registry").document(rec["id"])
        if not ref.get().exists:
            ref.set(rec)
            changed["registry"] += 1
    for c in base["counters"]:
        ref = client.collection("counters").document(c["prefix"])
        if not ref.get().exists:
            # Never lower a sequence: fresh_id() also skips existing IDs.
            ref.set(c)
            changed["counters"] += 1
    for snap in client.collection("users").where(filter=FieldFilter("status", "==", "pending")).stream():
        u = snap.to_dict()
        ref = client.collection("account_applications").document(u["uid"])
        if not ref.get().exists and u.get("role") != "regulator":
            from app.store import run_transaction
            from app.clock import SystemClock
            from app.operations import Actor, Ctx
            from app.onboarding import ensure_application

            run_transaction(client, lambda data: ensure_application(
                Ctx(data, SystemClock(), Actor(uid=u["uid"], role=u["role"], status="pending")), u))
            changed["applications"] += 1
    info = client.collection("system").document("seed")
    info.set({"documentsVersion": DOCUMENTS_VERSION, "documentsUpgradedAt": datetime.now(UTC)}, merge=True)
    return changed


def upgrade_to_stage7() -> dict:
    """Additive Stage 6 -> Stage 7 upgrade of an EXISTING database (run by ``ensure``).

    Adds the fictional patients, referrals and prescriptions (only IDs that do not exist yet)
    and their ID counters. Never changes or deletes existing records - journeys, orders,
    allocations, documents, alerts and audit logs stay exactly as they are. Repeat-safe."""
    from app.clock import UTC

    from .baseline import SEQUENCES, STAGE7_VERSION, stage7_records

    client = db()
    changed = {}
    for name, docs in stage7_records().items():
        n = 0
        for d in docs:
            ref = client.collection(name).document(d["id"])
            if not ref.get().exists:
                ref.set(d)
                n += 1
        changed[name] = n
        prefix, width = SEQUENCES[name]
        nums = [int(d["id"].split("-")[-1]) for d in docs]
        snap = client.collection("counters").document(prefix).get()
        cur = snap.to_dict() if snap.exists else None
        if nums and (cur is None or int(cur.get("last", 0)) < max(nums)):
            client.collection("counters").document(prefix).set({"prefix": prefix, "last": max(nums), "width": width})
    client.collection("system").document("seed").set(
        {"stage7Version": STAGE7_VERSION, "stage7UpgradedAt": datetime.now(UTC)}, merge=True)
    return changed


def storage_check(fix: bool = False, min_age_minutes: int = 10) -> dict:
    """Compares Storage objects with document metadata.

    * orphans: objects under documents/ that no document references (an
      interrupted upload). With ``fix`` those older than ``min_age_minutes`` are deleted.
    * missing: documents whose file is not in Storage.
    * mismatched: size differs from the recorded size."""
    from datetime import timedelta

    from app.clock import UTC

    client = db()
    store = storage_client()
    objects = {o.name: o for o in store.list()}
    referenced = {}
    for snap in client.collection("documents").stream():
        d = snap.to_dict()
        if d.get("storagePath"):
            referenced[d["storagePath"]] = d
    orphans = sorted(n for n in objects if n not in referenced)
    missing = sorted(d["id"] for p, d in referenced.items() if p not in objects)
    mismatched = sorted(d["id"] for p, d in referenced.items() if p in objects and d.get("sizeBytes")
                        and objects[p].size != d["sizeBytes"])
    removed = []
    if fix:
        cutoff = datetime.now(UTC) - timedelta(minutes=min_age_minutes)
        for name in orphans:
            upd = objects[name].updated
            try:
                when = datetime.fromisoformat(upd.replace("Z", "+00:00")) if upd else None
            except ValueError:
                when = None
            if when is None or when < cutoff:
                store.delete(name)
                removed.append(name)
    return {"objects": len(objects), "documentsWithFiles": len(referenced), "orphans": orphans, "missing": missing,
            "mismatched": mismatched, "removedOrphans": removed, "ok": not missing and not mismatched}
