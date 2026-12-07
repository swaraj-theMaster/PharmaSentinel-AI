"""Stage 13 Phase D: scan a built Flutter web bundle before it may be published.

    python scripts/web_bundle_scan.py <build dir> [--expect-project pharmasentinel-ai] [--json report.json]

FAIL (exit 1) on anything confidential: service-account keys, PEM private keys, Besu/Ethereum private keys,
OAuth refresh tokens / ID tokens, private paths (PharmaSentinelPrivate, C:\\Users\\...), database exports,
privileged automation (cloud_e2e_*, firebase_admin, service-account files), backup files, wrong Firebase project.
INFO (allowed, reported): the public Firebase WEB config (apiKey "AIza…" is a public client identifier, not a
server secret – restrict it by HTTP referrer in the Google Cloud console), the local-only demo password string
that ships with the offline mock mode code (never displayed in cloud mode).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

FAIL_PATTERNS = {
    "pem_private_key": re.compile(rb"-----BEGIN (RSA |EC |ENCRYPTED )?PRIVATE KEY-----"),
    "service_account_json": re.compile(rb'"type"\s*:\s*"service_account"|"private_key_id"\s*:'),
    "service_account_email": re.compile(rb"[a-z0-9-]+@[a-z0-9-]+\.iam\.gserviceaccount\.com"),
    "eth_private_key_literal": re.compile(rb"(private[_ ]?key|PRIVATE_KEY)[\"'\s:=]+(0x)?[0-9a-fA-F]{64}"),
    "google_refresh_token": re.compile(rb"1//0[A-Za-z0-9_-]{30,}"),
    "jwt_token": re.compile(rb"eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"),
    "private_dir_path": re.compile(rb"PharmaSentinelPrivate", re.I),
    "windows_user_path": re.compile(rb"[A-Za-z]:\\\\?Users\\\\?[A-Za-z0-9_.-]+", re.I),
    "privileged_script": re.compile(rb"cloud_e2e_(demo|resume)|firebase_admin|GOOGLE_APPLICATION_CREDENTIALS"),
    "writer_authority": re.compile(rb"chain_writer_authority|authorizedProjectId"),
    "database_export": re.compile(rb"stage12-typed-v1|firestore_typed\.json|rtdb_export\.json"),
}
INFO_PATTERNS = {
    "firebase_web_api_key": re.compile(rb"AIza[0-9A-Za-z_-]{35}"),
    "local_demo_password_string": re.compile(rb"DemoOnly123!"),
    "localhost_reference": re.compile(rb"https?://(127\.0\.0\.1|localhost)(:\d+)?"),
}
FORBIDDEN_FILES = re.compile(r"(\.pem|\.p12|\.key|service[-_]?account.*\.json|\.env|\.joblib|\.sqlite|\.bak)$", re.I)


def scan(root: Path, expect_project: str | None) -> dict:
    report = {"root": str(root), "files": 0, "bytes": 0, "fail": [], "info": {}, "forbiddenFiles": [],
              "projectIds": [], "sha256": {}}
    projects = set()
    for f in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = f.relative_to(root).as_posix()
        # mirror firebase.hosting.json "ignore": dot-files and *.map are never uploaded (incl. this report itself)
        if any(part.startswith(".") for part in rel.split("/")) or rel.endswith(".map"):
            if rel.endswith(".map"):
                report["fail"].append({"file": rel, "rule": "source_map_present", "offset": 0})
            continue
        data = f.read_bytes()
        report["files"] += 1
        report["bytes"] += len(data)
        report["sha256"][rel] = hashlib.sha256(data).hexdigest()
        if FORBIDDEN_FILES.search(rel):
            report["forbiddenFiles"].append(rel)
        for name, rx in FAIL_PATTERNS.items():
            for m in rx.finditer(data):
                report["fail"].append({"file": rel, "rule": name, "offset": m.start()})
                break
        for name, rx in INFO_PATTERNS.items():
            n = len(rx.findall(data))
            if n:
                report["info"].setdefault(name, []).append({"file": rel, "count": n})
        for m in re.finditer(rb"(?<![A-Za-z0-9-])(demo-[a-z0-9-]+|pharmasentinel-ai)(?![A-Za-z0-9-])", data):
            projects.add(m.group(1).decode())
    report["projectIds"] = sorted(projects)
    if expect_project:
        wrong = [p for p in projects if p.startswith("pharmasentinel") and p != expect_project]
        if expect_project not in projects:
            report["fail"].append({"file": "*", "rule": "expected_project_missing", "offset": -1})
        for w in wrong:
            report["fail"].append({"file": "*", "rule": f"unexpected_project:{w}", "offset": -1})
    report["ok"] = not report["fail"] and not report["forbiddenFiles"]
    return report


def main(argv: list[str]) -> int:
    root = Path(argv[1])
    expect = argv[argv.index("--expect-project") + 1] if "--expect-project" in argv else None
    rep = scan(root, expect)
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    short = {k: v for k, v in rep.items() if k != "sha256"}
    print(json.dumps(short, indent=1))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
