"""Data access used by the business rules.

The operations in ``operations.py`` are written once against the small
:class:`Data` interface and run on two implementations:

* :class:`TxnData` – inside a **real Firestore transaction**. Every read goes
  through the transaction (``transaction.get``), so Firestore locks / version-
  checks those documents. Writes are buffered and sent in one commit at the
  end. If another transaction changed anything we read, Firestore aborts and
  the whole function is retried from scratch – so side effects (IDs,
  notifications, audit records) can never be duplicated by a retry.
* :class:`MemoryData` – plain dictionaries. Used for read-only snapshots
  (dashboards, lists; lazily loaded from Firestore) and for fast unit tests.

Documents are dicts with the contract's camelCase field names; timestamps are
timezone-aware UTC datetimes (stored as Firestore Timestamps).
"""

from __future__ import annotations

import copy
from typing import Any, Callable, Iterable

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

# Firestore collections (docs/DATABASE_SCHEMA.md).
COLLECTIONS = [
    "users",
    "organizations",
    "facilities",
    "drivers",
    "trucks",
    "storage_profiles",
    "products",
    "batches",
    "packages",
    "qr_registry",
    "supply_links",
    "orders",
    "order_items",
    "reservations",
    "transport_requests",
    "allocations",
    "shipments",
    "shipment_items",
    "journeys",
    "scan_sessions",
    "scan_events",
    "documents",
    "alerts",
    "notifications",
    "audit_logs",
    "dispensing",
    "iot_devices",
    "idempotency_keys",
    # Stage 4: account review records and the fictional reference registry
    # (future OCR ground truth – never read by user-facing endpoints).
    "account_applications",
    "reference_registry",
    # Stage 6: durable journey milestones and virtual-sensor events
    "journey_events",
    "sensor_events",
    # Stage 7 – synthetic patients, referrals, prescriptions, simulated identity confirmations
    "patients",
    "referrals",
    "prescriptions",
    "identity_confirmations",
    # Stage 8 – blockchain outbox: one immutable event snapshot per committed lifecycle event
    "ledger_events",
    # Stage 9 – intelligent surveillance results (compact; research datasets stay in local files)
    "ml_assessments",
    "surveillance_findings",
    "ocr_assessments",
    "compliance_assessments",
    "analytics_snapshots",
    # Stage 10 – durable assessment jobs, investigations, clarifications, demo regulatory decisions, triage history
    "assessment_jobs",
    "investigation_cases",
    "investigation_events",
    "investigation_evidence",
    "clarification_requests",
    "regulatory_decisions",
    "review_events",
    # Stage 11 – supply-link requests, immutable product specification versions
    "supply_link_requests",
    "product_specs",
    # Support collections (documented): ID sequences, uniqueness keys, seed info.
    "counters",
    "unique_keys",
    "system",
]

Doc = dict[str, Any]


def doc_id_field(col: str) -> str:
    """The field that holds a collection's document ID."""
    return {"users": "uid", "iot_devices": "deviceId", "counters": "prefix",
            "account_applications": "uid"}.get(col, "id")


def _matches(doc: Doc, field: str, op: str, value: Any) -> bool:
    v = doc.get(field)
    if op == "==":
        return v == value
    if op == "!=":
        return v != value
    if op == "in":
        return v in value
    if op == "array_contains":
        return isinstance(v, list) and value in v
    if op == "array_contains_any":
        return isinstance(v, list) and any(x in v for x in value)
    raise ValueError(f"Unsupported operator {op}")


class Data:
    """Minimal read/write interface used by the business rules."""

    def get(self, col: str, doc_id: str | None) -> Doc | None:  # pragma: no cover
        raise NotImplementedError

    def where(self, col: str, field: str, op: str, value: Any) -> list[Doc]:  # pragma: no cover
        raise NotImplementedError

    def all(self, col: str) -> list[Doc]:  # pragma: no cover
        raise NotImplementedError

    def put(self, col: str, doc_id: str, doc: Doc) -> None:  # pragma: no cover
        raise NotImplementedError

    def delete(self, col: str, doc_id: str) -> None:  # pragma: no cover
        raise NotImplementedError

    @property
    def writable(self) -> bool:
        return True

    def get_many(self, col: str, doc_ids: list[str]) -> dict[str, Doc | None]:
        """Several documents at once (one round trip inside a transaction)."""
        return {i: self.get(col, i) for i in doc_ids}

    def next_id(self, prefix: str, width: int) -> str:
        """Next ID of a sequence (``BAT-05``, ``PKG-028``…), via ``counters/{prefix}``.

        Inside a transaction the counter document is read and written in the
        same commit, so two concurrent operations can never get the same ID.
        """
        counter = self.get("counters", prefix) or {"prefix": prefix, "last": 0}
        n = int(counter.get("last", 0)) + 1
        self.put("counters", prefix, {**counter, "prefix": prefix, "last": n, "width": width})
        return f"{prefix}-{str(n).zfill(width)}"


class MemoryData(Data):
    """In-memory collections. ``loader(col)`` lazily fills a collection on first use;
    ``query_loader(col, field, op, value)`` answers a query without loading the whole
    collection (used for large collections such as notifications)."""

    def __init__(
        self,
        initial: dict[str, Iterable[Doc]] | None = None,
        *,
        loader: Callable[[str], Iterable[tuple[str, Doc]]] | None = None,
        query_loader: Callable[[str, str, str, Any], Iterable[tuple[str, Doc]]] | None = None,
        writable: bool = True,
        id_field: Callable[[str], str] | None = None,
    ) -> None:
        self._cols: dict[str, dict[str, Doc]] = {}
        self._loader = loader
        self._query_loader = query_loader
        self._writable = writable
        self._id_field = id_field or doc_id_field
        for col, docs in (initial or {}).items():
            self._cols[col] = {self._doc_id(col, d): d for d in docs}

    def _doc_id(self, col: str, d: Doc) -> str:
        key = self._id_field(col)
        if key in d and d[key] is not None:
            return str(d[key])
        if "_id" in d:
            return str(d["_id"])
        raise KeyError(f"Document in {col} has no {key}")

    @property
    def writable(self) -> bool:
        return self._writable

    def _col(self, col: str) -> dict[str, Doc]:
        if col not in self._cols:
            self._cols[col] = {}
            if self._loader is not None:
                for doc_id, d in self._loader(col):
                    self._cols[col][doc_id] = d
        return self._cols[col]

    def get(self, col, doc_id):
        if doc_id is None:
            return None
        return self._col(col).get(doc_id)

    def where(self, col, field, op, value):
        if col not in self._cols and self._query_loader is not None:
            return [d for _, d in self._query_loader(col, field, op, value)]
        return [d for d in self._col(col).values() if _matches(d, field, op, value)]

    def all(self, col):
        return list(self._col(col).values())

    def put(self, col, doc_id, doc):
        if not self._writable:
            raise RuntimeError("This data view is read-only")
        self._col(col)[doc_id] = doc

    def delete(self, col, doc_id):
        if not self._writable:
            raise RuntimeError("This data view is read-only")
        self._col(col).pop(doc_id, None)

    def dump(self) -> dict[str, list[Doc]]:
        return {c: list(v.values()) for c, v in self._cols.items()}


class TxnData(Data):
    """Reads through a Firestore transaction; buffers writes until :meth:`flush`.

    Firestore requires every transactional read to happen before the first
    write is sent, so writes are buffered here and later reads see them
    through an overlay (read-your-own-writes)."""

    _DELETED = object()

    def __init__(self, client: firestore.Client, transaction) -> None:
        self._client = client
        self._txn = transaction
        self._cache: dict[tuple[str, str], Doc | None] = {}
        self._writes: dict[tuple[str, str], Any] = {}
        self.reads = 0

    def _ref(self, col: str, doc_id: str):
        return self._client.collection(col).document(doc_id)

    def get(self, col, doc_id):
        if doc_id is None:
            return None
        key = (col, doc_id)
        if key in self._writes:
            w = self._writes[key]
            return None if w is self._DELETED else w
        if key not in self._cache:
            self.reads += 1
            snap = self._txn.get(self._ref(col, doc_id))
            # transaction.get(document) returns a generator in some versions.
            if not hasattr(snap, "exists"):
                snap = next(iter(snap))
            self._cache[key] = snap.to_dict() if snap.exists else None
        return copy.deepcopy(self._cache[key])

    def get_many(self, col, doc_ids):
        missing = [i for i in dict.fromkeys(doc_ids) if (col, i) not in self._writes and (col, i) not in self._cache]
        if missing:
            self.reads += 1
            for snap in self._txn.get_all([self._ref(col, i) for i in missing]):
                self._cache[(col, snap.id)] = snap.to_dict() if snap.exists else None
        return {i: self.get(col, i) for i in doc_ids}

    def _overlay(self, col: str, found: dict[str, Doc], test) -> list[Doc]:
        for (c, doc_id), w in self._writes.items():
            if c != col:
                continue
            if w is self._DELETED:
                found.pop(doc_id, None)
            elif test(w):
                found[doc_id] = w
            else:
                found.pop(doc_id, None)
        return [copy.deepcopy(d) for d in found.values()]

    def where(self, col, field, op, value):
        self.reads += 1
        query = self._client.collection(col).where(filter=FieldFilter(field, op, value))
        found: dict[str, Doc] = {}
        for snap in self._txn.get(query):
            d = snap.to_dict()
            self._cache[(col, snap.id)] = d
            found[snap.id] = d
        return self._overlay(col, found, lambda d: _matches(d, field, op, value))

    def all(self, col):
        self.reads += 1
        query = self._client.collection(col).limit(100_000)
        found: dict[str, Doc] = {}
        for snap in self._txn.get(query):
            d = snap.to_dict()
            self._cache[(col, snap.id)] = d
            found[snap.id] = d
        return self._overlay(col, found, lambda d: True)

    def put(self, col, doc_id, doc):
        self._writes[(col, doc_id)] = copy.deepcopy(doc)

    def delete(self, col, doc_id):
        self._writes[(col, doc_id)] = self._DELETED

    def flush(self) -> int:
        for (col, doc_id), w in self._writes.items():
            ref = self._ref(col, doc_id)
            if w is self._DELETED:
                self._txn.delete(ref)
            else:
                self._txn.set(ref, w)
        return len(self._writes)


class TransactionContention(Exception):
    """Every attempt was aborted by competing transactions (nothing was written)."""


def _is_contention(exc: BaseException) -> bool:
    from google.api_core import exceptions as gexc

    if isinstance(exc, gexc.Aborted):
        return True
    return isinstance(exc, ValueError) and str(exc).startswith("Failed to commit transaction")


def run_transaction(client: firestore.Client, fn: Callable[[Data], Any], max_attempts: int = 60,
                    time_budget_s: float = 60.0):
    """Runs ``fn`` in a Firestore transaction, retrying on contention.

    ``fn`` must be a pure function of what it reads: on a retry it is called
    again from the start with a fresh :class:`TxnData`; only the attempt that
    commits has any effect. Raising ``ApiError`` rolls back and changes nothing.

    Each attempt is one Firestore transaction. When Firestore aborts it because
    a competing transaction changed what we read, we wait a random, growing
    delay ("exponential backoff with full jitter") and start again. The jitter
    prevents a livelock where the same transactions keep aborting each other.
    This retry loop adds no correctness of its own – Firestore's transaction
    checks do; it only decides *when* to try again.
    """
    import random
    import time

    _last_wrote_ledger = [False]

    @firestore.transactional
    def body(transaction):
        data = TxnData(client, transaction)
        result = fn(data)
        _last_wrote_ledger[0] = any(c == "ledger_events" for (c, _) in data._writes)
        data.flush()
        return result

    started = time.monotonic()
    last: BaseException | None = None
    longest = 0.0
    for attempt in range(max_attempts):
        t0 = time.monotonic()
        try:
            result = body(client.transaction(max_attempts=1))
            # Stage 8: the commit succeeded – wake the ledger worker if it wrote outbox events
            # (after the commit, so the worker always finds them).
            if _last_wrote_ledger[0]:
                from .chain.events import notify_new_events

                notify_new_events()
            return result
        except Exception as exc:  # noqa: BLE001 – re-raised unless it is contention
            if not _is_contention(exc):
                raise
            last = exc
        # Stage 5: the random pause scales with how long one attempt takes. A long
        # transaction (e.g. a pickup confirmation, ~2 s on the emulator) with pauses
        # shorter than itself makes all competitors overlap again and again (livelock);
        # spreading them over a window of several attempt-lengths lets one commit.
        longest = max(longest, time.monotonic() - t0)
        if time.monotonic() - started > time_budget_s:
            break
        cap = max(1.5, 4 * longest)
        time.sleep(random.uniform(0, min(cap, max(0.03, longest / 2) * (2 ** attempt))))
    raise TransactionContention(f"gave up after {attempt + 1} attempts") from last


def firestore_snapshot(client: firestore.Client) -> MemoryData:
    """Read-only, lazily loaded view of the database for GET endpoints."""

    # Stage 13: reads are counted once at the Firestore client choke point (app.quota), not here.
    def loader(col: str):
        for snap in client.collection(col).stream():
            yield snap.id, snap.to_dict()

    lazy_queries = {
        "notifications", "scan_events", "idempotency_keys", "audit_logs_by_entity",
        "orders", "shipments", "packages", "allocations", "reservations",
        "transport_requests", "journeys", "journey_events", "audit_logs", "alerts",
        "documents", "document_versions", "dispensing", "patients", "prescriptions",
        "referrals", "supply_links", "supply_link_requests", "products", "product_specs",
        "batches",
    }

    def query_loader(col: str, field: str, op: str, value: Any):
        if col not in lazy_queries:
            # Small collections: load fully once, then filter in memory.
            raise LookupError
        q = client.collection(col).where(filter=FieldFilter(field, op, value))
        for snap in q.stream():
            yield snap.id, snap.to_dict()

    data = MemoryData(loader=loader, writable=False)

    def ql(col, field, op, value):
        if col in lazy_queries:
            return query_loader(col, field, op, value)
        data._col(col)  # load fully
        return [(k, d) for k, d in data._cols[col].items() if _matches(d, field, op, value)]

    data._query_loader = ql
    return data
