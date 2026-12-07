"""Synthetic data command line (run from the backend folder):

    python -m seed status                     # what is loaded now
    python -m seed ensure                     # load the baseline ONLY if the database is empty
    python -m seed load --mode baseline --yes # wipe + load the exact Stage 2 baseline
    python -m seed load --mode large --scale 3 --yes
    python -m seed validate                   # check the live emulator data
    python -m seed reset --yes                # wipe Firestore, Auth and RTDB (no reload)
    python -m seed generate --mode baseline --out data.json   # offline, no emulator needed
    python -m seed export-csv --out exports/csv               # optional research export
    python -m seed storage-check [--fix]      # Stage 4: files vs document records (orphans / missing)
    python -m seed sample-documents           # Stage 4: write sample PDF/PNG files for manual uploads
    python -m seed expiry-check               # Stage 4: run the document expiry check once
    python -m seed sync-journeys              # Stage 5: re-write Realtime Database journey snapshots

Destructive commands need --yes. All commands refuse to run against anything
other than the local emulators with a demo- project ID.
"""

from __future__ import annotations

from google.cloud.firestore_v1.base_query import FieldFilter

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from app.clock import DEMO_NOW, UTC, parse_instant
from app.config import ConfigError

from .baseline import DOCUMENTS_VERSION, SEED_VERSION, STAGE7_VERSION, auth_accounts, build_baseline
from .large import LARGE_VERSION, build_large, large_auth_accounts
from .validate import validate


def _anchor(value: str) -> datetime:
    if value in ("demo", ""):
        return DEMO_NOW
    if value == "now":
        n = datetime.now(UTC)
        return n.replace(microsecond=0)
    return parse_instant(value)


def _generate(mode: str, scale: int, anchor: datetime):
    if mode == "baseline":
        col = build_baseline(anchor)
        return col, auth_accounts(col), SEED_VERSION
    col = build_large(scale=scale, anchor=anchor)
    return col, large_auth_accounts(col), LARGE_VERSION


def _print_report(report: dict) -> None:
    print("Validation:", "PASSED" if report["ok"] else "FAILED")
    for e in report["errors"]:
        print("  ERROR:", e)
    for w in report["warnings"]:
        print("  warning:", w)
    print("Record counts:")
    for name, n in report["counts"].items():
        print(f"  {name:20s} {n:5d}")
    s = report["summary"]
    print(f"Cartons: {s['cartons']}  by custodian {s['cartonsByCustodian']}  by state {s['cartonsByState']}")
    print(f"Open allocations: {s['openAllocations']}")


def cmd_load(args) -> int:
    from . import loader

    if not args.yes:
        print("Refusing to wipe the local emulator database without --yes.")
        return 2
    anchor = _anchor(args.anchor)
    col, accounts, version = _generate(args.mode, args.scale, anchor)
    report = validate(col)
    if not report["ok"]:
        _print_report(report)
        print("Generated data is invalid – nothing was written.")
        return 1
    loader.reset_all()
    counts = loader.write_collections(col)
    n_auth = loader.create_auth_accounts(accounts)
    loader.mirror_rtdb(col)
    storage = loader.storage_connection_test()
    n_files = loader.upload_seed_files(col)
    loader.write_seed_info({
        "seedVersion": version, "documentsVersion": DOCUMENTS_VERSION, "stage7Version": STAGE7_VERSION, "seedFiles": n_files, "mode": args.mode, "scale": args.scale if args.mode == "large" else None,
        "anchor": anchor, "loadedAt": datetime.now(UTC), "counts": counts, "authAccounts": n_auth,
        "validation": "passed", "note": "Synthetic demo data. Passwords live only in the Auth emulator.",
    })
    live = validate(loader.read_all(), loader.list_auth_accounts())
    print(f"Loaded {version} (anchor {anchor.isoformat()}): {sum(counts.values())} documents, {n_auth} demo logins.")
    print(f"Realtime Database snapshot written; storage test object ok={storage['matches']}; "
          f"{n_files} sample document files uploaded.")
    _print_report(live)
    return 0 if live["ok"] else 1


def cmd_ensure(args) -> int:
    from . import loader

    info = loader.seed_info()
    if info is not None:
        upgraded = False
        if info.get("documentsVersion") != DOCUMENTS_VERSION:
            changed = loader.upgrade_to_stage4()
            print(f"Database already seeded ({info.get('seedVersion')}). Added the Stage 4 document data without "
                  f"changing operational records: {changed}.")
            upgraded = True
        if info.get("stage7Version") != STAGE7_VERSION:
            changed = loader.upgrade_to_stage7()
            print("Added the Stage 7 fictional patients / referrals / prescriptions without changing existing "
                  f"records: {changed}.")
            upgraded = True
        if upgraded:
            return 0
        print(f"Database already seeded ({info.get('seedVersion')}, {info.get('documentsVersion')}, loaded "
              f"{info.get('loadedAt')}). Nothing changed.")
        return 0
    if loader.read_all():
        print("The database has data but no seed record. Nothing changed. Use 'load --yes' to replace it.")
        return 0
    args.yes, args.mode = True, "baseline"
    return cmd_load(args)


def cmd_status(_args) -> int:
    from . import loader

    info = loader.seed_info()
    data = loader.read_all()
    print("Seed:", json.dumps({k: str(v) for k, v in (info or {}).items() if k != "counts"}, indent=1)
          if info else "none (empty database)")
    for name, docs in sorted(data.items()):
        print(f"  {name:20s} {len(docs):5d}")
    return 0


def cmd_validate(_args) -> int:
    from . import loader

    report = validate(loader.read_all(), loader.list_auth_accounts())
    _print_report(report)
    return 0 if report["ok"] else 1


def cmd_reset(args) -> int:
    from . import loader

    if not args.yes:
        print("Refusing to wipe without --yes.")
        return 2
    loader.reset_all()
    print("Local emulator data wiped (Firestore, Auth, Realtime Database, Storage). Run 'python -m seed ensure' to "
          "reload.")
    return 0


def cmd_generate(args) -> int:
    from . import loader

    col, accounts, version = _generate(args.mode, args.scale, _anchor(args.anchor))
    report = validate(col)
    _print_report(report)
    if args.out:
        loader.export_json(col, Path(args.out))
        print(f"Wrote {version} to {args.out} ({len(accounts)} demo logins, passwords not included).")
    return 0 if report["ok"] else 1


def cmd_export_csv(args) -> int:
    from . import loader

    paths = loader.export_csv(loader.read_all(), Path(args.out))
    print(f"Wrote {len(paths)} CSV files to {args.out}")
    return 0


def cmd_storage_check(args) -> int:
    from . import loader

    r = loader.storage_check(fix=args.fix)
    print(f"Storage objects under documents/: {r['objects']}; documents with a file: {r['documentsWithFiles']}")
    print(f"Missing files: {r['missing'] or 'none'}")
    print(f"Size mismatches: {r['mismatched'] or 'none'}")
    print(f"Orphaned objects (no document record): {r['orphans'] or 'none'}")
    if args.fix:
        print(f"Removed orphans older than 10 minutes: {r['removedOrphans'] or 'none'}")
    print("Storage check:", "OK" if r["ok"] else "PROBLEMS FOUND")
    return 0 if r["ok"] else 1


def cmd_sample_documents(args) -> int:
    from .documents import WATERMARK, file_name, render, upload_sample_specs

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    truth = []
    for spec in upload_sample_specs():
        data, mime = render(spec)
        (out / file_name(spec)).write_bytes(data)
        truth.append({"file": file_name(spec), "mimeType": mime, "typeCode": spec.type_code, "variant": spec.variant,
                      "formValues": {"number": spec.number, "issuingAuthority": spec.authority,
                                     "issuedOn": spec.issued.date().isoformat(),
                                     "expiresOn": spec.expires.date().isoformat()},
                      "groundTruthPrinted": spec.printed()})
    (out / "ground_truth.json").write_text(json.dumps({"watermark": WATERMARK, "note": (
        "Synthetic samples for testing uploads. 'groundTruthPrinted' is what a future OCR step should read; it is "
        "kept apart from any review result."), "samples": truth}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(truth)} sample documents + ground_truth.json to {out}")
    return 0


def cmd_expiry_check(_args) -> int:
    from app.clock import SystemClock
    from app.documents import run_expiry_check
    from app.firebase import db
    from app.operations import Actor, Ctx
    from app.store import run_transaction

    regs = [s.to_dict() for s in db().collection("users").where(filter=FieldFilter("role", "==", "regulator")).stream()]
    if not regs:
        print("No regulator account exists – nothing to run as.")
        return 1
    u = regs[0]
    actor = Actor(uid=u["uid"], role="regulator", status=u["status"], displayName=u["displayName"])
    r = run_transaction(db(), lambda data: run_expiry_check(Ctx(data, SystemClock(), actor)))
    print(f"Expired now: {r['expired'] or 'none'}; expiring within 30 days: {r['expiringSoon'] or 'none'}; "
          f"new alerts: {r['alertsCreated'] or 'none'}")
    return 0


def cmd_sync_journeys(_args) -> int:
    """Re-writes /journeys/{id}/live in the Realtime Database from the authoritative Firestore
    journeys (repairs a snapshot that could not be written right after a pickup)."""
    from app.firebase import db
    from app.stage5_api import sync_journey_snapshot

    ok = bad = 0
    for snap in db().collection("journeys").stream():
        if sync_journey_snapshot(snap.to_dict()):
            ok += 1
        else:
            bad += 1
    print(f"Journey snapshots written: {ok}; failed: {bad}")
    return 0 if bad == 0 else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m seed", description="PharmaSentinel AI synthetic data (local emulators)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("load", "ensure", "generate"):
        sp = sub.add_parser(name)
        sp.add_argument("--mode", choices=["baseline", "large"], default="baseline")
        sp.add_argument("--scale", type=int, default=3)
        sp.add_argument("--anchor", default="demo", help="demo (28 Nov 2026 10:00 IST), now, or an ISO time")
        sp.add_argument("--yes", action="store_true")
        sp.add_argument("--out")
    sub.add_parser("status")
    sub.add_parser("validate")
    r = sub.add_parser("reset")
    r.add_argument("--yes", action="store_true")
    e = sub.add_parser("export-csv")
    e.add_argument("--out", default="exports/csv")
    sc = sub.add_parser("storage-check")
    sc.add_argument("--fix", action="store_true", help="delete orphaned objects older than 10 minutes")
    sd = sub.add_parser("sample-documents")
    sd.add_argument("--out", default="exports/sample_documents")
    sub.add_parser("expiry-check")
    sub.add_parser("sync-journeys")
    args = p.parse_args(argv)
    handlers = {"load": cmd_load, "ensure": cmd_ensure, "status": cmd_status, "validate": cmd_validate,
                "reset": cmd_reset, "generate": cmd_generate, "export-csv": cmd_export_csv,
                "storage-check": cmd_storage_check, "sample-documents": cmd_sample_documents,
                "expiry-check": cmd_expiry_check, "sync-journeys": cmd_sync_journeys}
    try:
        return handlers[args.cmd](args)
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
