"""Firebase Spark quota accounting and budget enforcement (Stage 12, rebuilt in Stage 13 Phase C).

Official Firebase Spark daily limits (Cloud Firestore, reset at midnight US Pacific time):
* 50,000 document reads / day, 20,000 writes / day, 20,000 deletes / day.
Realtime Database (Spark): 1 GB stored, 10 GB downloaded per MONTH, 100 simultaneous connections.

Conservative planning budgets used by this application:
* 35,000 reads / day, 14,000 writes / day, 14,000 deletes / day, 250 MB RTDB download / day.

HOW COUNTING WORKS (Stage 13)
Every Firestore operation of the process passes through the low-level gRPC client methods
(`batch_get_documents`, `run_query`, `run_aggregation_query`, `list_documents`, `commit`, `batch_write`).
`install_firestore_accounting()` wraps those methods ONCE, so API requests, transactions (incl. retries),
background workers, the simulation, the ledger worker, registration and scripts using the same client are all
counted in one place (no per-call-site bookkeeping -> no double counting). RTDB `Reference` methods are wrapped
the same way (`install_rtdb_accounting()`).

These are LOCAL ESTIMATES, not Firebase billing:
* query reads = documents returned (min. 1 per query, as Firebase charges for empty results);
* aggregation queries = 1 read per call (Firebase charges per 1,000 index entries – unknown locally);
* a stream abandoned early counts only the documents received;
* reads made by the Firebase console, the client SDK (Flutter) or Firebase Auth are NOT visible here;
* RTDB bytes = JSON payload size (protocol overhead not included).
Compare with the Firebase console "Usage" tab for the real numbers.

ENFORCEMENT (priority via context variable, see `priority()`):
* background (ML / graph / compliance jobs, idle sampling): refused at >= 85 % of a planning budget;
* normal (ordinary API requests, ledger anchoring, moving-truck updates): refused at >= 100 % of a planning budget;
* critical (safety alerts, quality holds, custody-completing receipts / dispensing / pickup / loss): allowed until
  95 % of the real Spark limit, so safety work can still run after ordinary work has stopped.
Refusals raise `QuotaBudgetExceeded` (HTTP 503 + Retry-After for the API); nothing is silently discarded –
durable jobs and ledger events stay pending in Firestore and continue after the Pacific-time reset.
"""

from __future__ import annotations

import atexit
import contextlib
import contextvars
import json
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator
from zoneinfo import ZoneInfo

from google.api_core import exceptions as gexc

SPARK_READ_LIMIT = 50_000
SPARK_WRITE_LIMIT = 20_000
SPARK_DELETE_LIMIT = 20_000
SPARK_RTDB_DOWNLOAD_MONTH_BYTES = 10 * 1024 ** 3

PLANNING_READ_BUDGET = 35_000
PLANNING_WRITE_BUDGET = 14_000
PLANNING_DELETE_BUDGET = 14_000
PLANNING_RTDB_DOWNLOAD_BYTES = 250 * 1024 ** 2
WARN_THRESHOLD = 0.70
DEFER_THRESHOLD = 0.85
CRITICAL_CEILING = 0.95            # fraction of the REAL Spark limit available to critical work
PACIFIC_TZ = ZoneInfo("America/Los_Angeles")
LOCAL_BUDGET_PREFIX = "LOCAL_BUDGET"
FLUSH_INTERVAL_S = 1.0

BUDGETS = {"reads": PLANNING_READ_BUDGET, "writes": PLANNING_WRITE_BUDGET, "deletes": PLANNING_DELETE_BUDGET,
           "rtdbDownloadBytes": PLANNING_RTDB_DOWNLOAD_BYTES}
HARD_LIMITS = {"reads": SPARK_READ_LIMIT, "writes": SPARK_WRITE_LIMIT, "deletes": SPARK_DELETE_LIMIT,
               "rtdbDownloadBytes": SPARK_RTDB_DOWNLOAD_MONTH_BYTES // 31}
COUNTER_KEYS = ("reads", "writes", "deletes", "rtdbReads", "rtdbWrites", "rtdbDownloadBytes", "rtdbUploadBytes",
                "cacheHits", "txnRetries", "failedReads", "failedWrites", "refused", "resourceExhausted")
PRIORITIES = ("background", "normal", "critical")

_priority: contextvars.ContextVar[str] = contextvars.ContextVar("quota_priority", default="normal")
_source: contextvars.ContextVar[str | None] = contextvars.ContextVar("quota_source", default=None)


class QuotaBudgetExceeded(gexc.ResourceExhausted):
    """Raised BEFORE an operation when the local planning budget for its priority is used up (nothing was sent)."""


@contextlib.contextmanager
def priority(level: str, source: str | None = None) -> Iterator[None]:
    """Run a block with a quota priority (background / normal / critical) and an optional source label."""
    if level not in PRIORITIES:
        raise ValueError(level)
    t1 = _priority.set(level)
    t2 = _source.set(source) if source else None
    try:
        yield
    finally:
        _priority.reset(t1)
        if t2 is not None:
            _source.reset(t2)


def set_thread_priority(level: str, source: str | None = None) -> None:
    """For long-running worker threads (context variables are per thread)."""
    _priority.set(level)
    if source:
        _source.set(source)


def current_priority() -> str:
    return _priority.get()


def system_state_dir() -> Path:
    """Directory for operational system state (quota counters, writer lock) – NEVER the document-serving directory.
    SYSTEM_STATE_DIR > <parent of PRIVATE_STORAGE_DIR>/system > temp dir per Firebase project."""
    explicit = os.environ.get("SYSTEM_STATE_DIR", "").strip()
    if explicit:
        return Path(explicit)
    priv = os.environ.get("PRIVATE_STORAGE_DIR", "").strip()
    if priv:
        return Path(priv).resolve().parent / "system"
    project = os.environ.get("FIREBASE_PROJECT_ID", "demo-pharmasentinel-ai").strip() or "unknown"
    return Path(tempfile.gettempdir()) / f"pharmasentinel-system-{project}"


def enforcing() -> bool:
    """Budgets protect the REAL Spark project. Emulators (tests, local demo) are counted but not limited, unless
    QUOTA_ENFORCE=1 (focused tests). QUOTA_ENFORCE=0 never applies in production (fail-safe)."""
    flag = os.environ.get("QUOTA_ENFORCE", "").strip()
    production = os.environ.get("PHARMA_ENV", "development").strip() == "production"
    if production:
        return True
    if flag in ("0", "1"):
        return flag == "1"
    return not os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()


def _project_env() -> tuple[str, str]:
    return (os.environ.get("FIREBASE_PROJECT_ID", "demo-pharmasentinel-ai").strip() or "unknown",
            os.environ.get("PHARMA_ENV", "development").strip() or "development")


def _default_state_path() -> Path:
    project, _ = _project_env()
    return system_state_dir() / f"quota_state_{project}.json"


class _InterProcessLock:
    """Small cross-process lock (lock file) so two processes never lose each other's counts."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+b")
        deadline = time.monotonic() + 5.0
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)

    def __exit__(self, *exc):
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None


class QuotaTracker:
    """Persistent, cross-process, Pacific-day operation counter with budget enforcement (local estimate)."""

    def __init__(self, state_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._state_path = state_path
        self._day = self._today()
        self._counts: dict[str, int] = {k: 0 for k in COUNTER_KEYS}      # merged view (all processes)
        self._pending: dict[str, int] = {}                                # not yet flushed (this process)
        self._by_source: dict[str, int] = {}
        self._pending_src: dict[str, int] = {}
        self._last_flush = 0.0
        self._exhausted_until_mono: float = -1e18
        self._last_exhausted_reason: str | None = None
        self._migrated_from: str | None = None
        self._load()

    # ------------------------------------------------------------------ persistence
    @staticmethod
    def _today() -> str:
        return datetime.now(PACIFIC_TZ).date().isoformat()

    def _resolve_path(self) -> Path:
        return self._state_path or _default_state_path()

    def _read_file(self, p: Path) -> dict:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        project, env = _project_env()
        if self._state_path is None and (data.get("projectId") not in (None, project) or
                                         data.get("env") not in (None, env)):
            return {}     # never mix counters of different projects / environments
        return data if data.get("dayPacific") == self._day else {}

    def _migrate_legacy(self, p: Path) -> None:
        """Stage 12 kept quota_state.json inside the document directory. Import today's counts once, then rename it."""
        priv = os.environ.get("PRIVATE_STORAGE_DIR", "").strip()
        if self._state_path is not None or not priv or p.exists():
            return
        legacy = Path(priv) / "quota_state.json"
        if not legacy.is_file():
            return
        try:
            old = json.loads(legacy.read_text(encoding="utf-8"))
            if old.get("dayPacific") == self._day:
                for k, v in (old.get("estimated") or {}).items():
                    if k in self._counts:
                        self._pending[k] = self._pending.get(k, 0) + int(v)
                for k, v in (old.get("bySource") or {}).items():
                    self._pending_src[str(k)] = self._pending_src.get(str(k), 0) + int(v)
            self._flush(force=True)
            legacy.replace(legacy.with_name("quota_state.json.migrated-stage13"))
            self._migrated_from = str(legacy)
        except (OSError, ValueError):
            pass

    def _load(self) -> None:
        p = self._resolve_path()
        self._migrate_legacy(p)
        data = self._read_file(p) if p.exists() else {}
        for k in self._counts:
            self._counts[k] = int((data.get("estimated") or {}).get(k, 0))
        self._by_source = {str(k): int(v) for k, v in (data.get("bySource") or {}).items()}
        for k, v in self._pending.items():
            self._counts[k] = self._counts.get(k, 0) + v
        for k, v in self._pending_src.items():
            self._by_source[k] = self._by_source.get(k, 0) + v

    def _flush(self, force: bool = False) -> None:
        """Merge this process's pending deltas into the shared state file (lock + atomic replace)."""
        if not force and time.monotonic() - self._last_flush < FLUSH_INTERVAL_S:
            return
        p = self._resolve_path()
        try:
            with _InterProcessLock(p.with_name(p.name + ".lock")):
                data = self._read_file(p) if p.exists() else {}
                est = {k: int((data.get("estimated") or {}).get(k, 0)) for k in COUNTER_KEYS}
                src = {str(k): int(v) for k, v in (data.get("bySource") or {}).items()}
                for k, v in self._pending.items():
                    est[k] = est.get(k, 0) + v
                for k, v in self._pending_src.items():
                    src[k] = src.get(k, 0) + v
                project, env = _project_env()
                payload = {"dayPacific": self._day, "projectId": project, "env": env, "estimated": est,
                           "bySource": src, "updatedAt": datetime.now(PACIFIC_TZ).isoformat()}
                tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
                os.replace(tmp, p)
            self._counts, self._by_source = est, src
            self._pending.clear()
            self._pending_src.clear()
        except OSError:
            pass      # counting must never break the application; deltas stay pending for the next flush
        self._last_flush = time.monotonic()

    def flush(self) -> None:
        with self._lock:
            self._roll_if_needed()
            self._flush(force=True)

    def _roll_if_needed(self) -> None:
        today = self._today()
        if today != self._day:
            self._day = today
            self._counts = {k: 0 for k in COUNTER_KEYS}
            self._pending.clear()
            self._pending_src.clear()
            self._by_source = {}
            self._exhausted_until_mono = -1e18
            self._last_exhausted_reason = None

    # ------------------------------------------------------------------ counting
    def record(self, kind: str, count: int = 1, source: str | None = None) -> None:
        if count <= 0:
            return
        src = source or _source.get() or threading.current_thread().name
        with self._lock:
            self._roll_if_needed()
            self._counts[kind] = self._counts.get(kind, 0) + count
            self._pending[kind] = self._pending.get(kind, 0) + count
            key = f"{kind}:{src}"
            self._by_source[key] = self._by_source.get(key, 0) + count
            self._pending_src[key] = self._pending_src.get(key, 0) + count
            self._flush()

    # ------------------------------------------------------------------ enforcement
    def _allowed_until(self, kind: str, level: str) -> int:
        if level == "critical":
            return int(HARD_LIMITS[kind] * CRITICAL_CEILING)
        if level == "background":
            return int(BUDGETS[kind] * DEFER_THRESHOLD)
        return BUDGETS[kind]

    def check(self, kind: str, amount: int = 1, level: str | None = None) -> None:
        """Raise QuotaBudgetExceeded BEFORE an operation that would exceed the budget for its priority."""
        level = level or _priority.get()
        if kind not in BUDGETS or not enforcing():
            return
        with self._lock:
            self._roll_if_needed()
            used = self._counts.get(kind, 0)
            limit = self._allowed_until(kind, level)
            if used + max(0, amount) > limit:
                self._counts["refused"] = self._counts.get("refused", 0) + 1
                self._pending["refused"] = self._pending.get("refused", 0) + 1
                self._flush()
                raise QuotaBudgetExceeded(
                    f"{LOCAL_BUDGET_PREFIX}: daily {kind} budget for {level} work reached ({used}/{limit}, "
                    "local estimate). Resets at midnight US Pacific time.")

    def reserve(self, kind: str, amount: int, source: str | None = None, level: str | None = None) -> None:
        """Atomic check + count (Stage 13 Phase E): concurrent requests can no longer all pass the check before any
        of them is counted, so the daily budget cannot be overshot by in-flight operations."""
        if amount <= 0:
            return
        level = level or _priority.get()
        src = source or _source.get() or threading.current_thread().name
        with self._lock:
            self._roll_if_needed()
            if kind in BUDGETS and enforcing():
                used = self._counts.get(kind, 0)
                limit = self._allowed_until(kind, level)
                if used + amount > limit:
                    self._counts["refused"] = self._counts.get("refused", 0) + 1
                    self._pending["refused"] = self._pending.get("refused", 0) + 1
                    self._flush()
                    raise QuotaBudgetExceeded(
                        f"{LOCAL_BUDGET_PREFIX}: daily {kind} budget for {level} work reached ({used}/{limit}, "
                        "local estimate). Resets at midnight US Pacific time.")
            self._counts[kind] = self._counts.get(kind, 0) + amount
            self._pending[kind] = self._pending.get(kind, 0) + amount
            key = f"{kind}:{src}"
            self._by_source[key] = self._by_source.get(key, 0) + amount
            self._pending_src[key] = self._pending_src.get(key, 0) + amount
            self._flush()

    def release(self, kind: str, amount: int, source: str | None = None) -> None:
        """Gives back a reservation whose operation was not carried out (e.g. a failed commit)."""
        if amount <= 0:
            return
        src = source or _source.get() or threading.current_thread().name
        with self._lock:
            self._roll_if_needed()
            self._counts[kind] = max(0, self._counts.get(kind, 0) - amount)
            self._pending[kind] = self._pending.get(kind, 0) - amount
            key = f"{kind}:{src}"
            self._by_source[key] = max(0, self._by_source.get(key, 0) - amount)
            self._pending_src[key] = self._pending_src.get(key, 0) - amount
            self._flush()

    def mark_exhausted(self, reason: str = "RESOURCE_EXHAUSTED", cooldown_s: float = 300.0) -> None:
        if str(reason).startswith(LOCAL_BUDGET_PREFIX) or LOCAL_BUDGET_PREFIX in str(reason):
            return    # our own refusal is not a Firebase quota error
        with self._lock:
            self._roll_if_needed()
            self._counts["resourceExhausted"] += 1
            self._pending["resourceExhausted"] = self._pending.get("resourceExhausted", 0) + 1
            self._exhausted_until_mono = max(self._exhausted_until_mono, time.monotonic() + cooldown_s)
            self._last_exhausted_reason = str(reason)[:200]
            self._flush(force=True)

    def is_exhausted(self) -> bool:
        with self._lock:
            return time.monotonic() < self._exhausted_until_mono

    def _fraction(self, kind: str) -> float:
        return self._counts.get(kind, 0) / BUDGETS[kind]

    def should_warn(self) -> bool:
        with self._lock:
            self._roll_if_needed()
            return any(self._fraction(k) >= WARN_THRESHOLD for k in BUDGETS)

    def should_defer_nonessential(self) -> bool:
        with self._lock:
            self._roll_if_needed()
            if time.monotonic() < self._exhausted_until_mono:
                return True
            return enforcing() and any(self._fraction(k) >= DEFER_THRESHOLD for k in BUDGETS)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._roll_if_needed()
            self._flush(force=True)
            exhausted = time.monotonic() < self._exhausted_until_mono
            warn = any(self._fraction(k) >= WARN_THRESHOLD for k in BUDGETS)
            defer = exhausted or any(self._fraction(k) >= DEFER_THRESHOLD for k in BUDGETS)
            project, env = _project_env()
            return {
                "dayPacific": self._day,
                "projectId": project,
                "env": env,
                "estimated": dict(self._counts),
                "planningBudget": dict(BUDGETS),
                "allowedUntil": {lvl: {k: self._allowed_until(k, lvl) for k in BUDGETS} for lvl in PRIORITIES},
                "sparkLimit": {"reads": SPARK_READ_LIMIT, "writes": SPARK_WRITE_LIMIT, "deletes": SPARK_DELETE_LIMIT,
                               "rtdbDownloadBytesPerMonth": SPARK_RTDB_DOWNLOAD_MONTH_BYTES},
                "warning": warn,
                "deferNonessential": defer,
                "resourceExhaustedActive": exhausted,
                "lastExhaustedReason": self._last_exhausted_reason,
                "bySource": dict(sorted(self._by_source.items())),
                "stateFile": self._resolve_path().name,
                "migratedFromLegacy": bool(self._migrated_from),
                "note": "Local application-level estimate (not Firebase billing). Client-SDK, console and Auth "
                        "activity are not included; compare with the Firebase console Usage tab.",
            }


class ScopedCache:
    """Authorization-scoped TTL cache (keyed by user identity + role + org/driver)."""

    def __init__(self, ttl_s: float = 30.0) -> None:
        self.ttl_s = ttl_s
        self._lock = threading.Lock()
        self._entries: dict[tuple, tuple[float, Any]] = {}

    def get_or_load(self, key: tuple, loader: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._entries.get(key)
            if hit is not None and (now - hit[0]) < self.ttl_s:
                quota.record("cacheHits", 1, "dashboard")
                return hit[1]
        val = loader()
        with self._lock:
            self._entries[key] = (time.monotonic(), val)
        return val

    def invalidate_all(self) -> None:
        with self._lock:
            self._entries.clear()


quota = QuotaTracker()
def _dashboard_ttl() -> float:
    """Stage 13 Phase E: a dashboard load reads whole collections (~70 reads on the small test data, more in the
    cloud). Every successful API write clears the cache, so a longer TTL only delays changes made by background
    work. Production default 300 s, development 30 s; override with DASHBOARD_CACHE_TTL_S."""
    raw = os.environ.get("DASHBOARD_CACHE_TTL_S", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return 300.0 if os.environ.get("PHARMA_ENV", "").strip().lower() == "production" else 30.0


dashboard_cache = ScopedCache(ttl_s=_dashboard_ttl())
atexit.register(lambda: quota.flush())


def cleanup_expired_idempotency(client, now_dt: datetime, *, max_delete: int = 100) -> int:
    """Conservative idempotency retention (Stage 12 §9C).

    Because `operations.once()` keys solely on `(operation, uid, clientRequestId)`,
    deleting an expired `idempotency_keys` record would permit a delayed replay of
    the same `clientRequestId` to re-execute a quantity-changing operation
    (dispensing, receipts, reservations). Automatic deletion is therefore disabled
    and records are retained conservatively with `expiresAt` preserved.
    """
    return 0


# ---------------------------------------------------------------------- Firestore choke-point accounting
_installed: set[str] = set()
_install_lock = threading.Lock()


def _req_get(request, kwargs, name):
    if request is None:
        request = kwargs.get("request")
    if request is None:
        return kwargs.get(name)
    if isinstance(request, dict):
        return request.get(name)
    return getattr(request, name, None)


def _write_kind(w) -> str:
    try:
        pb = getattr(w, "_pb", w)
        return "deletes" if pb.WhichOneof("operation") == "delete" else "writes"
    except Exception:  # noqa: BLE001
        return "deletes" if isinstance(w, dict) and "delete" in w else "writes"


def _count_writes(writes) -> dict[str, int]:
    out = {"writes": 0, "deletes": 0}
    for w in writes or []:
        out[_write_kind(w)] += 1
    return out


def _has(resp, field: str) -> bool:
    """Field presence on a proto-plus / protobuf response (oneof aware)."""
    try:
        return field in resp
    except TypeError:
        try:
            return resp._pb.HasField(field)
        except Exception:  # noqa: BLE001
            return bool(getattr(resp, field, None))


def _counted_stream(it, has_doc: Callable[[Any], bool], reserved: int):
    """``reserved`` reads were already counted atomically before the call; only the excess is added here."""
    n = 0
    try:
        for resp in it:
            if has_doc(resp):
                n += 1
            yield resp
    except Exception:
        quota.record("failedReads", 1)
        raise
    finally:
        quota.record("reads", max(n, reserved) - reserved)


def install_firestore_accounting() -> None:
    """Wrap the Firestore gRPC client methods once per process (idempotent)."""
    with _install_lock:
        if "firestore" in _installed:
            return
        from google.cloud.firestore_v1.services.firestore.client import FirestoreClient as F

        orig_bgd, orig_rq, orig_aq = F.batch_get_documents, F.run_query, F.run_aggregation_query
        orig_ld, orig_commit, orig_bw = F.list_documents, F.commit, F.batch_write

        def batch_get_documents(self, request=None, **kw):
            docs = _req_get(request, kw, "documents") or []
            # every requested document is billed (found or missing): reserved atomically up front
            quota.reserve("reads", len(docs))
            return _counted_stream(orig_bgd(self, request, **kw), lambda r: _has(r, "found") or _has(r, "missing"),
                                   len(docs))

        def run_query(self, request=None, **kw):
            quota.reserve("reads", 1)          # a query costs at least one read, even with no results
            return _counted_stream(orig_rq(self, request, **kw), lambda r: _has(r, "document"), 1)

        def run_aggregation_query(self, request=None, **kw):
            quota.reserve("reads", 1)
            return orig_aq(self, request, **kw)

        def list_documents(self, request=None, **kw):
            quota.reserve("reads", 1)
            pager = orig_ld(self, request, **kw)

            def gen():
                n = 0
                try:
                    for d in pager:
                        n += 1
                        yield d
                finally:
                    quota.record("reads", max(n, 1) - 1)
            return gen()

        def _commit_like(orig, self, request, kw):
            c = _count_writes(_req_get(request, kw, "writes"))
            quota.reserve("writes", c["writes"])
            try:
                quota.reserve("deletes", c["deletes"])
            except QuotaBudgetExceeded:
                quota.release("writes", c["writes"])
                raise

            def failed():
                quota.release("writes", c["writes"])
                quota.release("deletes", c["deletes"])
                quota.record("failedWrites", c["writes"] + c["deletes"])

            try:
                res = orig(self, request, **kw)
            except gexc.Aborted:
                quota.record("txnRetries", 1)
                failed()
                raise
            except gexc.ResourceExhausted as exc:
                quota.mark_exhausted(str(exc))
                failed()
                raise
            except Exception:
                failed()
                raise
            return res

        def commit(self, request=None, **kw):
            return _commit_like(orig_commit, self, request, kw)

        def batch_write(self, request=None, **kw):
            return _commit_like(orig_bw, self, request, kw)

        F.batch_get_documents, F.run_query, F.run_aggregation_query = batch_get_documents, run_query, run_aggregation_query
        F.list_documents, F.commit, F.batch_write = list_documents, commit, batch_write
        _installed.add("firestore")


def _size(v) -> int:
    try:
        return len(json.dumps(v, default=str))
    except (TypeError, ValueError):
        return 0


def install_rtdb_accounting() -> None:
    """Wrap firebase_admin.db.Reference once: RTDB reads/writes and estimated payload bytes."""
    with _install_lock:
        if "rtdb" in _installed:
            return
        from firebase_admin import db as rtdb

        R = rtdb.Reference

        def wrap_read(orig):
            def f(self, *a, **kw):
                quota.check("rtdbDownloadBytes", 0)
                res = orig(self, *a, **kw)
                quota.record("rtdbReads", 1)
                quota.record("rtdbDownloadBytes", _size(res))
                return res
            return f

        def wrap_write(orig, payload_index=0):
            def f(self, *a, **kw):
                res = orig(self, *a, **kw)
                quota.record("rtdbWrites", 1)
                quota.record("rtdbUploadBytes", _size(a[payload_index]) if len(a) > payload_index else 0)
                return res
            return f

        R.get = wrap_read(R.get)
        R.get_if_changed = wrap_read(R.get_if_changed)
        R.set = wrap_write(R.set)
        R.update = wrap_write(R.update)
        R.push = wrap_write(R.push)
        R.delete = wrap_write(R.delete, payload_index=99)
        R.set_if_unchanged = wrap_write(R.set_if_unchanged, payload_index=1)
        R.transaction = wrap_write(R.transaction, payload_index=99)
        _installed.add("rtdb")
