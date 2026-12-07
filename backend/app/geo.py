"""Canonical Indian state / union-territory identifiers (Stage 10, Module C).

PharmaSentinel state code ("psc-1"): two letters, based on ISO 3166-2:IN. Where sources disagree about the
2023 ISO revision we use the codes shown below and accept every known variant as an explicit alias – see
docs/GEOGRAPHIC_SURVEILLANCE_SPEC.md §2. 28 states + 8 union territories (status of January 2020 and later:
J&K and Ladakh are separate UTs; Dadra and Nagar Haveli and Daman and Diu are one UT).

Rules:
* normalisation is an EXPLICIT mapping (codes, names, spelling variants) – never a guess;
* anything not in the mapping becomes ``UNASSIGNED`` – records are never silently put into a default state;
* all organisation locations are fictional academic records; no real user location is ever read, and states are
  never derived from the fictional road-network coordinates.
"""

from __future__ import annotations

import re

SCHEME = "psc-1"
UNASSIGNED = "UNASSIGNED"

# code, name, kind
REGIONS: list[tuple[str, str, str]] = [
    ("AP", "Andhra Pradesh", "state"), ("AR", "Arunachal Pradesh", "state"), ("AS", "Assam", "state"),
    ("BR", "Bihar", "state"), ("CG", "Chhattisgarh", "state"), ("GA", "Goa", "state"),
    ("GJ", "Gujarat", "state"), ("HR", "Haryana", "state"), ("HP", "Himachal Pradesh", "state"),
    ("JH", "Jharkhand", "state"), ("KA", "Karnataka", "state"), ("KL", "Kerala", "state"),
    ("MP", "Madhya Pradesh", "state"), ("MH", "Maharashtra", "state"), ("MN", "Manipur", "state"),
    ("ML", "Meghalaya", "state"), ("MZ", "Mizoram", "state"), ("NL", "Nagaland", "state"),
    ("OD", "Odisha", "state"), ("PB", "Punjab", "state"), ("RJ", "Rajasthan", "state"),
    ("SK", "Sikkim", "state"), ("TN", "Tamil Nadu", "state"), ("TG", "Telangana", "state"),
    ("TR", "Tripura", "state"), ("UP", "Uttar Pradesh", "state"), ("UK", "Uttarakhand", "state"),
    ("WB", "West Bengal", "state"),
    ("AN", "Andaman and Nicobar Islands", "union_territory"), ("CH", "Chandigarh", "union_territory"),
    ("DH", "Dadra and Nagar Haveli and Daman and Diu", "union_territory"),
    ("DL", "Delhi", "union_territory"), ("JK", "Jammu and Kashmir", "union_territory"),
    ("LA", "Ladakh", "union_territory"), ("LD", "Lakshadweep", "union_territory"),
    ("PY", "Puducherry", "union_territory"),
]
NAMES = {c: n for c, n, _ in REGIONS}
KINDS = {c: k for c, _, k in REGIONS}
CODES = [c for c, _, _ in REGIONS]

# Explicit variants (older ISO / vehicle codes and spellings). Former separate UTs map to the merged UT.
_CODE_ALIASES = {"OR": "OD", "TS": "TG", "UT": "UK", "UL": "UK", "CT": "CG", "DN": "DH", "DD": "DH",
                 "NCT": "DL"}
_NAME_ALIASES = {
    "orissa": "OD", "andaman & nicobar": "AN", "andaman & nicobar islands": "AN", "andaman and nicobar": "AN",
    "jammu & kashmir": "JK", "nct of delhi": "DL", "national capital territory of delhi": "DL", "new delhi": "DL",
    "pondicherry": "PY", "uttaranchal": "UK", "telengana": "TG", "dadar & nagar haveli": "DH",
    "dadra & nagar haveli": "DH", "dadra and nagar haveli": "DH", "daman & diu": "DH", "daman and diu": "DH",
    "dadra and nagar haveli and daman and diu": "DH", "the dadra and nagar haveli and daman and diu": "DH",
}


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower().replace("&", " & ")).replace(" & ", " & ")


_BY_NAME = {_key(n): c for c, n, _ in REGIONS} | {_key(k): v for k, v in _NAME_ALIASES.items()}


def normalize(value: object) -> str:
    """Code / name / alias → canonical code, otherwise ``UNASSIGNED`` (never a default state)."""
    if not isinstance(value, str) or not value.strip():
        return UNASSIGNED
    v = value.strip()
    up = v.upper().removeprefix("IN-")
    if up in NAMES:
        return up
    if up in _CODE_ALIASES:
        return _CODE_ALIASES[up]
    return _BY_NAME.get(_key(v), UNASSIGNED)


def name(code: str) -> str:
    return NAMES.get(code, "Unassigned / unknown location")


def regions() -> list[dict]:
    return [{"code": c, "name": n, "kind": k} for c, n, k in REGIONS]
