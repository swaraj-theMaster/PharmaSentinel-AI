"""Pure business rules, ported 1:1 from the Stage 2 Dart sources.

* ``frontend/lib/domain/batch_rules.dart`` – batch validation
* ``frontend/lib/domain/fefo.dart``        – strict FEFO selection (rules F1–F5)
* ``frontend/lib/domain/allocation.dart``  – FIFO truck allocation (rules A1–A5)
* ``frontend/lib/core/formatters.dart``    – counts, plurals, IST dates in messages

Records are plain dicts with the camelCase field names of the contract.
Timestamps are timezone-aware UTC ``datetime`` objects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .clock import IST, UTC, date_only

# ------------------------------------------------------------------ formatting

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def format_count(value: int) -> str:
    """1234567 → '1,234,567' (same grouping as the Dart formatCount)."""
    return f"{value:,}"


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    return f"{format_count(count)} {singular if count == 1 else (plural_form or singular + 's')}"


def format_date(value: datetime) -> str:
    d = value.astimezone(UTC).astimezone(IST)
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


# ------------------------------------------------------------------ batch rules

MAX_UNITS = 100_000
MAX_CARTONS = 60
MIN_BATCH_NUMBER = 3
MAX_BATCH_NUMBER = 30
_BATCH_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-/]*$")


def normalize_batch_number(value: str) -> str:
    return (value or "").strip().upper()


def batch_number_error(value: str) -> str | None:
    v = normalize_batch_number(value)
    if not v:
        return "Enter the batch number printed on the packs."
    if len(v) < MIN_BATCH_NUMBER or len(v) > MAX_BATCH_NUMBER:
        return f"Use {MIN_BATCH_NUMBER}–{MAX_BATCH_NUMBER} characters."
    if not _BATCH_RE.match(v):
        return 'Use letters, numbers, "-" or "/" only (for example TRM-2611-D).'
    return None


def split_evenly(total_units: int, cartons: int) -> list[int]:
    if cartons <= 0 or total_units <= 0:
        return []
    base, extra = divmod(total_units, cartons)
    return [base + (1 if i < extra else 0) for i in range(cartons)]


def validate_batch_fields(
    *,
    product: dict | None,
    batch_number: str,
    manufactured_on: datetime | None,
    expires_on: datetime | None,
    total_units: int | None,
    carton_units: list[int],
    today: datetime,
) -> dict[str, str]:
    """All field errors (empty = valid). Mirrors validateBatchFields()."""
    errors: dict[str, str] = {}
    if product is None:
        errors["productId"] = "Choose a product."
    bn = batch_number_error(batch_number)
    if bn:
        errors["batchNumber"] = bn
    day = date_only(today)
    if manufactured_on is None:
        errors["manufacturedOn"] = "Choose the manufacturing date."
    elif date_only(manufactured_on) > day:
        errors["manufacturedOn"] = "The manufacturing date cannot be in the future."
    if expires_on is None:
        errors["expiresOn"] = "Choose the expiry date."
    elif manufactured_on is not None:
        mfg, exp = date_only(manufactured_on), date_only(expires_on)
        if not exp > mfg:
            errors["expiresOn"] = "The expiry date must be after the manufacturing date."
        elif not exp > day:
            errors["expiresOn"] = "This batch would already be expired."
        elif product is not None and (exp - mfg).days > product["shelfLifeDays"]:
            errors["expiresOn"] = (
                f"Expiry is longer than the product shelf life ({product['shelfLifeDays']} days)."
            )
    if total_units is None:
        errors["totalUnits"] = "Enter the total number of units."
    elif total_units <= 0:
        errors["totalUnits"] = "The quantity must be greater than zero."
    elif total_units > MAX_UNITS:
        errors["totalUnits"] = f"Demo limit: at most {MAX_UNITS} units."
    if not carton_units:
        errors["cartonUnits"] = "Add at least one carton."
    elif len(carton_units) > MAX_CARTONS:
        errors["cartonUnits"] = f"Demo limit: at most {MAX_CARTONS} cartons per batch."
    elif any(u <= 0 for u in carton_units):
        errors["cartonUnits"] = "Every carton must contain at least one unit."
    elif total_units is not None and total_units > 0:
        s = sum(carton_units)
        if s != total_units:
            errors["cartonUnits"] = (
                f"Carton quantities add up to {s} units, but the batch has {total_units}. "
                "They must match exactly."
            )
    return errors


def is_expired_at(batch: dict, now: datetime) -> bool:
    """Batch.isExpiredAt: expired when expiresAt is not after now."""
    return not batch["expiresAt"] > now


def is_full(pkg: dict) -> bool:
    return pkg["remainingUnits"] == pkg["initialUnits"]


# ------------------------------------------------------------------ FEFO


@dataclass(frozen=True)
class Candidate:
    package: dict
    batch: dict


def exclusion_for(c: Candidate, *, now: datetime, committed: set[str]) -> str | None:
    """Rule F2. Returns an ExclusionReason wire value, or None when eligible."""
    p = c.package
    if p["state"] == "expired" or is_expired_at(c.batch, now):
        return "expired"
    if p["state"] == "held":
        return "held"
    if p["state"] == "reserved":
        return "reserved"
    if p["id"] in committed:
        return "allocated"
    if p["state"] != "available":
        return "not_available"
    if not is_full(p):
        return "opened"
    return None


def fefo_key(c: Candidate):
    """Rule F3: expiry, then batch ID, then carton ID."""
    return (c.batch["expiresAt"], c.batch["id"], c.package["id"])


@dataclass
class FefoSelection:
    selected: list[Candidate] = field(default_factory=list)
    eligible: list[Candidate] = field(default_factory=list)
    excluded: list[tuple[Candidate, str]] = field(default_factory=list)

    @property
    def selected_units(self) -> int:
        return sum(c.package["remainingUnits"] for c in self.selected)

    @property
    def eligible_units(self) -> int:
        return sum(c.package["remainingUnits"] for c in self.eligible)


def select_fefo(
    candidates: list[Candidate], requested_units: int, now: datetime, committed: set[str]
) -> FefoSelection:
    """Rules F2–F4: strict FEFO; stop at the first carton that does not fit."""
    sel = FefoSelection()
    for c in candidates:
        reason = exclusion_for(c, now=now, committed=committed)
        if reason is None:
            sel.eligible.append(c)
        else:
            sel.excluded.append((c, reason))
    sel.eligible.sort(key=fefo_key)
    sel.excluded.sort(key=lambda e: fefo_key(e[0]))
    remaining = requested_units
    for c in sel.eligible:
        if remaining <= 0:
            break
        units = c.package["remainingUnits"]
        if units > remaining:
            break  # F4: never split, never skip ahead, never round up.
        sel.selected.append(c)
        remaining -= units
    return sel


def whole_carton_options(eligible_fefo: list[Candidate], requested_units: int) -> dict:
    """Largest FEFO-prefix total ≤ requested, and the next total above it."""
    total = count = 0
    for c in eligible_fefo:
        nxt = total + c.package["remainingUnits"]
        if nxt > requested_units:
            return {
                "lowerUnits": total,
                "lowerCartons": count,
                "higherUnits": nxt,
                "higherCartons": count + 1,
            }
        total, count = nxt, count + 1
    return {"lowerUnits": total, "lowerCartons": count, "higherUnits": None, "higherCartons": None}


# ------------------------------------------------------------------ FIFO allocation


def allocation_size(truck_capacity: int, remaining: int) -> int:
    """Rule A2: min(truck capacity, remaining cartons), never negative."""
    return max(0, min(truck_capacity, remaining))


def next_cartons(pool: list[str], already_allocated: set[str], count: int) -> list[str]:
    """Rule A3: the next `count` cartons of the pool not in an open allocation."""
    out: list[str] = []
    for pid in pool:
        if len(out) == count:
            break
        if pid not in already_allocated:
            out.append(pid)
    return out


def simulate_fifo(total_cartons: int, truck_capacities: list[int]) -> list[int]:
    remaining = total_cartons
    out = []
    for cap in truck_capacities:
        n = allocation_size(cap, remaining)
        remaining -= n
        out.append(n)
    return out


# ------------------------------------------------------------------ statuses

ALLOCATION_OPEN = {"assigned", "active"}
SHIPMENT_ACTIVE = {"assigned", "pickup_pending", "in_transit", "awaiting_receipt", "partially_received"}
ORDER_CLOSED = {"completed", "completed_with_loss", "rejected", "cancelled"}
REQUEST_ACCEPTS = {"open", "partially_allocated"}
RECEIVABLE = {"in_transit", "awaiting_receipt", "partially_received"}
ALERT_NEXT = {
    "open": {"acknowledged", "investigating"},
    "reopened": {"acknowledged", "investigating"},
    "acknowledged": {"investigating", "resolved"},
    "investigating": {"resolved"},
    "resolved": {"reopened"},
}
ALERT_LABELS = {
    "open": "Open",
    "acknowledged": "Acknowledged",
    "investigating": "Investigating",
    "resolved": "Resolved",
    "reopened": "Reopened",
}
STATUS_LABELS = {
    # AccountStatus / DocumentStatus / OrderStatus / ShipmentStatus labels used in messages
    "pending": "Pending review",
    "active": "Active",
    "suspended": "Suspended",
    "submitted": "Submitted",
    "processing": "Processing",
    "under_review": "Under review",
    "verified": "Verified",
    "rejected": "Rejected",
    "expired": "Expired",
}
ORDER_LABELS = {
    "pending": "Pending",
    "accepted": "Accepted",
    "partially_allocated": "Partially allocated",
    "allocated": "Allocated",
    "in_transit": "In transit",
    "partially_received": "Partially received",
    "completed": "Completed",
    "completed_with_loss": "Completed – loss recorded",
    "rejected": "Rejected",
    "cancelled": "Cancelled",
}
SHIPMENT_LABELS = {
    "assigned": "Assigned",
    "pickup_pending": "Pickup pending",
    "in_transit": "In transit",
    "awaiting_receipt": "Awaiting receipt",
    "partially_received": "Partially received",
    "received": "Received",
    "disputed": "Disputed",
    "cancelled": "Cancelled",
    "received_with_loss": "Received – loss recorded",
}
ROLE_LABELS = {
    "manufacturer": "Manufacturer",
    "warehouse": "Warehouse",
    "driver": "Transport / Driver",
    "distributor": "Distributor",
    "pharmacy": "Chemist / Pharmacy",
    "regulator": "CDSCO Regulator (demo)",
}
PUBLIC_ROLES = ["manufacturer", "warehouse", "driver", "distributor", "pharmacy"]
# Stage 11: every state / union territory of the canonical scheme psc-1 (app/geo.py) – the registration form used
# to offer only five. Existing records keep their codes (all five are canonical).
from .geo import REGIONS as _REGIONS  # noqa: E402

STATE_NAMES = {c: n for c, n, _k in _REGIONS}

STALE_AFTER = timedelta(minutes=15)
NEAR_EXPIRY = timedelta(days=90)
COLD_PROFILE = "SP-COLD"
