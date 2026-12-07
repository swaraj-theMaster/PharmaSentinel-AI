"""Phase F tests for typed Firestore export/import serialization, conflict detection, and checkpoints."""

from datetime import datetime, timezone
import json
import pytest

from tools.cloud_migrate import decode_value, encode_value, export_firestore, import_firestore


def test_typed_serialization_preserves_types():
    ts = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)
    raw = {
        "intVal": 42,
        "floatVal": 3.14,
        "boolVal": True,
        "nullVal": None,
        "tsVal": ts,
        "bytesVal": b"\x00\x01\x02",
        "nested": [{"at": ts}],
    }
    encoded = encode_value(raw)
    # Must be JSON-serializable
    rt = json.loads(json.dumps(encoded))
    decoded = decode_value(rt)
    assert decoded["intVal"] == 42 and isinstance(decoded["intVal"], int)
    assert decoded["floatVal"] == 3.14 and isinstance(decoded["floatVal"], float)
    assert decoded["boolVal"] is True
    assert decoded["nullVal"] is None
    assert decoded["tsVal"] == ts
    assert decoded["bytesVal"] == b"\x00\x01\x02"
    assert decoded["nested"][0]["at"] == ts


class _FakeSnap:
    def __init__(self, doc_id, data, exists=True):
        self.id = doc_id
        self._data = data
        self.exists = exists

        class _Ref:
            def collections(self_inner):
                return []

        self.reference = _Ref()

    def to_dict(self):
        return self._data


class _FakeCol:
    def __init__(self, cid, docs):
        self.id = cid
        self._docs = docs

    def stream(self):
        return [_FakeSnap(k, v) for k, v in self._docs.items()]


class _FakeBatch:
    def __init__(self, store):
        self._store = store
        self._ops = []

    def set(self, doc_ref, data):
        self._ops.append((doc_ref.path, data))

    def commit(self):
        for p, d in self._ops:
            self._store[p] = d


class _FakeDocRef:
    def __init__(self, store, path):
        self._store = store
        self.path = path

    def get(self):
        return _FakeSnap(self.path.split("/")[-1], self._store.get(self.path), exists=self.path in self._store)


class _FakeClient:
    def __init__(self, initial=None):
        self.store = dict(initial or {})

    def collections(self):
        cols = {}
        for p, v in self.store.items():
            c, d = p.split("/", 1)
            cols.setdefault(c, {})[d] = v
        return [_FakeCol(c, docs) for c, docs in cols.items()]

    def document(self, path):
        return _FakeDocRef(self.store, path)

    def batch(self):
        return _FakeBatch(self.store)


def test_export_dry_run_import_and_checkpoint_resume(tmp_path):
    ts = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    src = _FakeClient({
        "batches/BAT-01": {"id": "BAT-01", "createdAt": ts, "qty": 100},
        "packages/PKG-01": {"id": "PKG-01", "remainingUnits": 90},
        "users/u1": {"uid": "u1", "role": "manufacturer"},
    })
    export_dir = tmp_path / "export"
    man = export_firestore(src, export_dir, source_project="demo-pharmasentinel-ai")
    assert man["totalDocuments"] == 3
    assert man["expectedChainId"] == 2026118

    dst = _FakeClient()
    dry = import_firestore(dst, export_dir, dest_project="pharma-spark-1", dry_run=True)
    assert dry["writesPlanned"] == 3
    assert dry["fitsDailyBudget"] is True

    ckpt = tmp_path / "ckpt.json"
    part1 = import_firestore(dst, export_dir, dest_project="pharma-spark-1", max_writes=2, checkpoint_file=ckpt)
    assert part1["written"] == 2 and part1["remaining"] == 1

    part2 = import_firestore(dst, export_dir, dest_project="pharma-spark-1", max_writes=2, checkpoint_file=ckpt)
    assert part2["written"] == 1 and part2["remaining"] == 0
    assert dst.store["batches/BAT-01"]["createdAt"] == ts


def test_import_refuses_tampered_export_and_conflicts(tmp_path):
    src = _FakeClient({"batches/BAT-01": {"id": "BAT-01"}})
    export_dir = tmp_path / "export"
    export_firestore(src, export_dir, source_project="demo-pharmasentinel-ai")

    dst = _FakeClient({"batches/BAT-01": {"id": "BAT-01"}})
    with pytest.raises(RuntimeError, match="Conflict"):
        import_firestore(dst, export_dir, dest_project="pharma-spark-1")

    (export_dir / "firestore_typed.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        import_firestore(_FakeClient(), export_dir, dest_project="pharma-spark-1")
