"""Phase E tests for Spark quota optimization, scoped caching, lease throttling, and idempotency cleanup."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.quota import PLANNING_READ_BUDGET, QuotaTracker, ScopedCache, cleanup_expired_idempotency
from app.sim.engine import SimulationEngine


def test_scoped_cache_isolates_organizations_and_invalidates():
    cache = ScopedCache(ttl_s=60.0)
    calls = {"a": 0, "b": 0}

    def load_a():
        calls["a"] += 1
        return {"org": "ORG-A", "count": calls["a"]}

    def load_b():
        calls["b"] += 1
        return {"org": "ORG-B", "count": calls["b"]}

    key_a = ("dashboard", "u1", "manufacturer", "ORG-A", None)
    key_b = ("dashboard", "u2", "distributor", "ORG-B", None)

    assert cache.get_or_load(key_a, load_a)["org"] == "ORG-A"
    assert cache.get_or_load(key_a, load_a)["count"] == 1  # cached
    assert cache.get_or_load(key_b, load_b)["org"] == "ORG-B"  # isolated

    cache.invalidate_all()
    assert cache.get_or_load(key_a, load_a)["count"] == 2  # invalidated


def test_quota_tracker_defers_nonessential_near_budget(tmp_path, monkeypatch):
    # Stage 13: budgets are enforced for the real project; emulator runs must opt in explicitly.
    monkeypatch.setenv("QUOTA_ENFORCE", "1")
    q = QuotaTracker(state_path=tmp_path / "quota_defer.json")
    assert q.should_defer_nonessential() is False
    q.record("reads", int(PLANNING_READ_BUDGET * 0.86), "test")
    assert q.should_defer_nonessential() is True


def test_idempotency_cleanup_retains_records_conservatively():
    class _FailIfCalledClient:
        def collection(self, name):
            raise AssertionError("Automatic deletion must not query or delete idempotency_keys")

    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    assert cleanup_expired_idempotency(_FailIfCalledClient(), now, max_delete=50) == 0


def test_sim_engine_throttles_idle_lease_and_stops_on_lease_loss():
    eng = SimulationEngine()
    calls = 0

    def fake_acquire():
        nonlocal calls
        calls += 1
        eng.lease_held = True
        return True

    eng.acquire_lease = fake_acquire
    eng._sensor_step = lambda now: None

    # Idle: 10 ticks spanning 9 seconds should make 0 lease writes (dormant when idle)
    for sec in range(10):
        eng.tick(now_mono=float(sec))
    assert calls == 0

    # After sleep/expiry (>30s), if another worker took the lease, old worker must NOT step
    eng.acquire_lease = lambda: False
    ticks_before = eng.ticks
    eng.tick(now_mono=45.0)
    assert eng.lease_held is False
    assert eng.ticks == ticks_before



def test_quota_tracker_persists_across_restarts_and_handles_exhaustion(tmp_path):
    state_file = tmp_path / "quota_state.json"
    q1 = QuotaTracker(state_path=state_file)
    q1.record("reads", 120, "dashboard")
    q1.record("writes", 15, "orders")
    q1.mark_exhausted("429 Quota exceeded", cooldown_s=60.0)
    assert q1.is_exhausted() is True
    assert q1.should_defer_nonessential() is True

    # New instance simulates backend restart: counters survive without Firestore writes
    q2 = QuotaTracker(state_path=state_file)
    snap = q2.snapshot()
    assert snap["estimated"]["reads"] == 120
    assert snap["estimated"]["writes"] == 15
    assert snap["estimated"]["resourceExhausted"] == 1
    assert snap["bySource"]["reads:dashboard"] == 120
    assert snap["bySource"]["writes:orders"] == 15


def test_sim_engine_acquires_lease_on_movement_and_releases_when_paused():
    from app.sim.engine import Entry

    eng = SimulationEngine()
    events = []

    def fake_acquire():
        events.append("acquire")
        eng.lease_held = True
        return True

    def fake_release():
        events.append("release")
        eng.lease_held = False

    eng.acquire_lease = fake_acquire
    eng.release_lease = fake_release
    eng._step = lambda e, now: None
    eng._sensor_step = lambda now: None

    # 1. Idle: 0 lease acquisitions
    eng.tick(now_mono=1.0)
    assert events == []

    # 2. Add moving journey: lease is acquired and tick runs
    entry = Entry({"id": "JRN-1"}, {}, {"journeyId": "JRN-1", "status": "moving"}, now_mono=2.0)
    eng.entries["JRN-1"] = entry
    eng.tick(now_mono=2.0)
    assert events == ["acquire"]
    assert eng.lease_held is True
    assert eng.ticks == 1

    # 3. Journey pauses: lease is released cleanly and engine becomes dormant
    entry.state["status"] = "paused"
    eng.tick(now_mono=3.0)
    assert events == ["acquire", "release"]
    assert eng.lease_held is False


def test_sim_engine_backs_off_on_lease_failure():
    from app.sim.engine import Entry

    eng = SimulationEngine()
    attempts = 0

    def fail_acquire():
        nonlocal attempts
        attempts += 1
        return False

    eng.acquire_lease = fail_acquire
    eng.entries["JRN-1"] = Entry({"id": "JRN-1"}, {}, {"journeyId": "JRN-1", "status": "moving"}, now_mono=0.0)

    eng.tick(now_mono=1.0)
    assert attempts == 1
    # Immediate next tick within backoff window (15s) should NOT hammer acquire_lease
    eng.tick(now_mono=2.0)
    assert attempts == 1
    # After backoff expires (>16s), it retries once
    eng.tick(now_mono=20.0)
    assert attempts == 2
