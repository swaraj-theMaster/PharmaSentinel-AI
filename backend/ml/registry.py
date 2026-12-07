"""Model artifacts (Stage 9, Module K): save, validate, activate – only from the trusted model folder.

backend/ml/models/<kind>/<version>/model.joblib   the fitted scikit-learn pipeline (imputer + IsolationForest)
backend/ml/models/<kind>/<version>/meta.json      feature schema, threshold, dataset, versions, metrics, checksum
backend/ml/models/registry.json                   {kind: {"active": version, "previous": version, "history": [...]}}

Rules: a model is loaded only from this folder (never from a user upload); its SHA-256 must equal the
value recorded at training time; its feature list must equal the current shared definition. Activation
is atomic and keeps the previous version, so a failed or invalid training never replaces a working model.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import threading
from datetime import datetime, timezone
from pathlib import Path

import joblib

from . import config as C
from . import features as F

_lock = threading.Lock()
_cache: dict[str, tuple[str, object, dict]] = {}


class ModelError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dependency_versions() -> dict:
    import numpy
    import pandas
    import sklearn

    return {"python": platform.python_version(), "scikit-learn": sklearn.__version__, "numpy": numpy.__version__,
            "pandas": pandas.__version__, "joblib": joblib.__version__}


def save(kind: str, pipeline, meta: dict) -> dict:
    version = meta["modelVersion"]
    d = C.MODELS_DIR / kind / version
    d.mkdir(parents=True, exist_ok=False)
    path = d / "model.joblib"
    joblib.dump(pipeline, path, compress=3)
    meta = {**meta, "kind": kind, "artifact": "model.joblib", "artifactSha256": sha256(path),
            "dependencies": dependency_versions(), "featureVersion": meta.get("featureVersion", C.FEATURE_VERSION),
            "features": F.FEATURE_SETS[meta.get("featureVersion", C.FEATURE_VERSION)][kind], "savedAt": datetime.now(timezone.utc).isoformat()}
    (d / "meta.json").write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
    return meta


def _dir(kind: str, version: str) -> Path:
    d = (C.MODELS_DIR / kind / version).resolve()
    if C.MODELS_DIR.resolve() not in d.parents:
        raise ModelError("Model path outside the trusted model folder.")
    return d


def meta_of(kind: str, version: str) -> dict:
    p = _dir(kind, version) / "meta.json"
    if not p.exists():
        raise ModelError(f"No model {kind}/{version}.")
    return json.loads(p.read_text(encoding="utf-8"))


def validate(kind: str, version: str) -> dict:
    """Checks before activation / loading: checksum, feature schema, loadable, scores a sample."""
    m = meta_of(kind, version)
    path = _dir(kind, version) / m["artifact"]
    problems = []
    if not path.exists():
        problems.append("artifact file missing")
    elif sha256(path) != m["artifactSha256"]:
        problems.append("artifact checksum differs from the value recorded at training (file changed)")
    fv = m.get("featureVersion", "features-1.0")
    if fv not in F.FEATURE_SETS:
        problems.append(f"unknown feature version {fv} (no compatible feature definition in this code)")
    elif m.get("features") != F.FEATURE_SETS[fv][kind]:
        problems.append(f"feature schema differs from the {fv} definition")
    if m.get("threshold") is None:
        problems.append("no decision threshold")
    if not problems:
        try:
            import numpy as np

            pipe = joblib.load(path)
            s = -pipe.score_samples(np.zeros((1, len(m["features"]))))
            if not np.isfinite(s).all():
                problems.append("model does not produce finite scores")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"cannot load model: {type(exc).__name__}")
    return {"kind": kind, "version": version, "valid": not problems, "problems": problems,
            "artifactSha256": m.get("artifactSha256")}


def registry() -> dict:
    if not C.REGISTRY_FILE.exists():
        return {}
    return json.loads(C.REGISTRY_FILE.read_text(encoding="utf-8"))


def activate(kind: str, version: str, note: str = "") -> dict:
    v = validate(kind, version)
    if not v["valid"]:
        raise ModelError(f"Not activated – {kind}/{version} is invalid: {', '.join(v['problems'])}")
    with _lock:
        reg = registry()
        cur = reg.get(kind, {})
        entry = {"active": version, "previous": cur.get("active"),
                 "history": (cur.get("history") or []) + [{"version": version, "activatedAt":
                                                           datetime.now(timezone.utc).isoformat(), "note": note}]}
        reg[kind] = entry
        tmp = C.REGISTRY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(reg, indent=1), encoding="utf-8")
        os.replace(tmp, C.REGISTRY_FILE)                     # atomic
        _cache.pop(kind, None)
    return entry


def versions(kind: str) -> list[str]:
    d = C.MODELS_DIR / kind
    return sorted(p.name for p in d.iterdir() if (p / "meta.json").exists()) if d.exists() else []


def load_active(kind: str):
    """(version, pipeline, meta) of the active model, verified; None if no model is active."""
    reg = registry().get(kind) or {}
    version = reg.get("active")
    if not version:
        return None
    with _lock:
        hit = _cache.get(kind)
        if hit and hit[0] == version:
            return hit
        m = meta_of(kind, version)
        path = _dir(kind, version) / m["artifact"]
        if sha256(path) != m["artifactSha256"]:
            raise ModelError(f"Active model {kind}/{version} failed its checksum – not loaded.")
        pipe = joblib.load(path)
        _cache[kind] = (version, pipe, m)
        return _cache[kind]


def backup() -> dict:
    """Verified copy of the trusted model store (part of the coordinated save in scripts/stop-all.ps1).

    Every model file's SHA-256 must equal the value recorded at training, both before and after copying;
    only then does the copy replace ``<store>/../model-backups/latest`` (the old copy becomes ``previous``).
    A failed check leaves the previous good copy untouched."""
    import shutil
    import tempfile

    src = C.MODELS_DIR
    root = src.parent / "model-backups"
    root.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        return {"ok": True, "copied": 0, "note": "no model store yet"}
    problems, files = [], 0
    tmp = Path(tempfile.mkdtemp(prefix="incoming-", dir=root))
    try:
        for kind in C.KINDS:
            for v in versions(kind):
                m = meta_of(kind, v)
                a = _dir(kind, v) / m["artifact"]
                if not a.exists() or sha256(a) != m["artifactSha256"]:
                    problems.append(f"{kind}/{v}: checksum differs or file missing")
                    continue
                shutil.copytree(_dir(kind, v), tmp / kind / v)
                if sha256(tmp / kind / v / m["artifact"]) != m["artifactSha256"]:
                    problems.append(f"{kind}/{v}: copy differs")
                files += 1
        if C.REGISTRY_FILE.exists():
            shutil.copy2(C.REGISTRY_FILE, tmp / C.REGISTRY_FILE.name)
        if problems:
            shutil.rmtree(tmp, ignore_errors=True)
            return {"ok": False, "problems": problems, "kept": str(root / "latest")}
        latest, prev = root / "latest", root / "previous"
        if prev.exists():
            shutil.rmtree(prev)
        if latest.exists():
            os.replace(latest, prev)
        os.replace(tmp, latest)
        return {"ok": True, "copied": files, "to": str(latest)}
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
