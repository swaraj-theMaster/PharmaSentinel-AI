"""Canonical payload serialization and hashing – scheme ``psl-c14n/1`` (Stage 8).

The same event snapshot must always produce exactly the same bytes, so its
Keccak-256 hash can be compared with the on-chain commitment years later.
Rules (docs/BLOCKCHAIN_INTEGRITY_RULES.md §2):

* JSON text, encoded as **UTF-8** (no BOM), no insignificant whitespace;
* object keys sorted by Unicode code point, every level;
* allowed values: object, array, string, integer, ``true``/``false``, ``null``;
  **floats are refused** (quantities are whole units; times are strings);
* timestamps: UTC, ``YYYY-MM-DDTHH:MM:SS.mmmZ`` (milliseconds, always 3 digits);
* arrays keep the order given – set-like arrays (carton IDs …) are sorted by the
  payload builders *before* serialization (``sorted_ids``);
* optional fields are always present; "not applicable" is ``null``;
* the envelope carries ``schema`` (``pharmasentinel.ledger/1``) so a future
  version can change the rules without breaking old hashes.

Hash = keccak256(canonical_bytes(envelope)) – the Ethereum Keccak-256 (not SHA3-256).
"""

from __future__ import annotations

import json
import unicodedata
from datetime import datetime, timezone
from typing import Any

from eth_hash.auto import keccak

SCHEME = "psl-c14n/1"
SCHEMA = "pharmasentinel.ledger/1"
SCHEMA_VERSION = 1


class CanonicalError(ValueError):
    """The value cannot be serialized canonically (e.g. a float or a naive datetime)."""


def format_time(value: datetime) -> str:
    if value.tzinfo is None:
        raise CanonicalError("timestamps must be timezone-aware (UTC)")
    v = value.astimezone(timezone.utc)
    return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"


def normalize(value: Any, path: str = "$") -> Any:
    """Checks + converts a payload into plain canonical JSON values."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        if abs(value) > 2**63 - 1:
            raise CanonicalError(f"{path}: integer out of range")
        return value
    if isinstance(value, float):
        raise CanonicalError(f"{path}: floats are not allowed (use whole numbers)")
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, datetime):
        return format_time(value)
    if isinstance(value, (list, tuple)):
        return [normalize(x, f"{path}[{i}]") for i, x in enumerate(value)]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise CanonicalError(f"{path}: object keys must be strings")
            out[unicodedata.normalize("NFC", k)] = normalize(v, f"{path}.{k}")
        return out
    # Firestore DatetimeWithNanoseconds is a datetime subclass (handled above).
    raise CanonicalError(f"{path}: unsupported type {type(value).__name__}")


def canonical_bytes(value: Any) -> bytes:
    text = json.dumps(normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)
    return text.encode("utf-8")


def keccak_hex(data: bytes) -> str:
    return "0x" + keccak(data).hex()


def payload_hash(envelope: dict) -> str:
    return keccak_hex(canonical_bytes(envelope))


def event_id(event_key: str) -> str:
    """Deterministic event ID: the same business operation always gets the same ID."""
    return keccak_hex(("psl-event-id/1|" + event_key).encode("utf-8"))


def entity_ref(entity_type: str, entity_id: str) -> str:
    """A commitment to a PUBLIC business reference (batch, shipment, carton …) – never personal data."""
    return keccak_hex(f"psl-entity/1|{entity_type.upper()}:{entity_id}".encode("utf-8"))


def sorted_ids(values) -> list[str]:
    return sorted({str(v) for v in values if v})


def envelope(*, event_type: str, event_key: str, origin: str, operation_time: datetime, payload: dict) -> dict:
    return {
        "schema": SCHEMA,
        "schemaVersion": SCHEMA_VERSION,
        "eventType": event_type,
        "eventKey": event_key,
        "origin": origin,
        "operationTime": operation_time,
        "payload": payload,
    }
