"""Automatic synthetic-registry assessment of an OCR result (Stage 9, Module R).

Inputs: extracted fields, the document record (what the uploader DECLARED) and the fictional registry entry.
Only these registry fields are used: referenceNumber, holderName, typeCode, issuedAt, expiresAt,
registryStatus. The registry's ``groundTruth`` / ``expectedOutcome`` (answers kept for evaluation) are NEVER
read here.

Outcomes, checked in this order (first that applies; docs/OCR_ARCHITECTURE.md):
  unreadable_document        – almost no text or mean confidence < 35 (insufficient evidence – NOT fraud)
  missing_required_field     – reference number or expiry date not found on the page
  insufficient_ocr_confidence– a critical field was read with confidence < 60 (review required)
  unknown_reference          – the reference number is not in the synthetic registry (exact, normalised match)
  registry_mismatch          – registry entry found but holder / dates / type differ, or the page differs from
                               the details declared at upload
  expired_document           – everything matches but the document (or registry entry) is expired
  synthetic_registry_match   – "Matched against the synthetic academic registry." (never "verified")
A clear mismatch blocks a positive automated assessment; operational eligibility still follows the existing
Stage 4 review rules – nothing is suspended automatically.
"""

from __future__ import annotations

from datetime import date, datetime
from difflib import SequenceMatcher

from .fields import normalize_name, normalize_reference

RULE_VERSION = "ocr-assessment-1.0"
LABELS = {
    "synthetic_registry_match": "Matched against the synthetic academic registry.",
    "registry_mismatch": "Registry mismatch – review required.",
    "unknown_reference": "Unknown reference – not in the synthetic registry.",
    "expired_document": "Expired document.",
    "missing_required_field": "Missing required field.",
    "unreadable_document": "Unreadable document – insufficient evidence (not a fraud finding).",
    "insufficient_ocr_confidence": "Insufficient OCR confidence – review required.",
    "processing_failed": "Processing failed.",
}
REVIEW = {"registry_mismatch", "unknown_reference", "missing_required_field", "unreadable_document",
          "insufficient_ocr_confidence", "processing_failed", "expired_document"}


def _d(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v)[:10]


def similar(a: str | None, b: str | None) -> float:
    a, b = normalize_name(a), normalize_name(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def assess(fields: dict, ocr: dict, document: dict, registry_lookup, today: date) -> dict:
    """``registry_lookup(normalized_reference) -> registry dict | None`` (exact match on the normalised number)."""
    comparisons = []
    reasons = []
    ref = fields["referenceNumber"]["normalized"]
    exp = fields["expiryDate"]["normalized"]
    text_len = len((ocr.get("text") or "").strip())
    if text_len < 40 or (ocr.get("meanConfidence") or 0) < 35:
        return _result("unreadable_document", [f"Only {text_len} characters were recognised with a mean "
                                               f"confidence of {ocr.get('meanConfidence')}."], comparisons, None)
    missing = [n for n in ("referenceNumber", "expiryDate") if not fields[n]["normalized"]]
    if missing:
        return _result("missing_required_field", [f"Not found on the page: {', '.join(missing)}."], comparisons, None)
    low = [n for n in ("referenceNumber", "expiryDate") if (fields[n]["confidence"] or 0) < 60]
    if low:
        return _result("insufficient_ocr_confidence",
                       [f"Critical field(s) read with low confidence: " +
                        ", ".join(f"{n} ({fields[n]['confidence']})" for n in low)], comparisons, None)
    reg = registry_lookup(ref)
    declared = {"referenceNumber": normalize_reference(document.get("number")),
                "expiryDate": _d(document.get("expiresAt")), "typeCode": document.get("typeCode")}

    def cmp(field, page, expected, ok, source):
        comparisons.append({"field": field, "extracted": page, "expected": expected, "source": source,
                            "matches": bool(ok)})
        return ok

    cmp("referenceNumber", ref, declared["referenceNumber"], ref == declared["referenceNumber"], "upload details")
    cmp("expiryDate", exp, declared["expiryDate"], exp == declared["expiryDate"], "upload details")
    if reg is None:
        reasons.append(f"Reference {ref} is not in the synthetic registry (exact match on the normalised number; "
                       "no automatic correction is attempted).")
        if not all(c["matches"] for c in comparisons):
            reasons.append("The page also differs from the details entered at upload.")
        return _result("unknown_reference", reasons, comparisons, None)
    ok = True
    ok &= cmp("referenceNumber", ref, normalize_reference(reg["referenceNumber"]), True, "synthetic registry")
    hs = similar(fields["holderName"]["normalized"], reg.get("holderName"))
    ok &= cmp("holderName", fields["holderName"]["normalized"], reg.get("holderName"), hs >= 0.85,
              f"synthetic registry (similarity {hs:.2f}, needs ≥ 0.85)")
    ok &= cmp("expiryDate", exp, _d(reg.get("expiresAt")), exp == _d(reg.get("expiresAt")), "synthetic registry")
    iss = fields["issueDate"]["normalized"]
    if iss:
        ok &= cmp("issueDate", iss, _d(reg.get("issuedAt")), iss == _d(reg.get("issuedAt")), "synthetic registry")
    t = fields["documentTitle"]["normalized"]
    if t:
        ok &= cmp("documentType", t, reg.get("typeCode"), t == reg.get("typeCode"), "synthetic registry")
    declared_ok = all(c["matches"] for c in comparisons if c["source"] == "upload details")
    if not ok or not declared_ok:
        for c in comparisons:
            if not c["matches"]:
                reasons.append(f"{c['field']}: page shows {c['extracted']!r}, {c['source']} has {c['expected']!r}.")
        return _result("registry_mismatch", reasons, comparisons, reg)
    if reg.get("registryStatus") == "withdrawn":    # Stage 11: a regulator withdrew the synthetic entry
        return _result("registry_mismatch", ["The synthetic registry entry was withdrawn by the demo regulator."],
                       comparisons, reg)
    if reg.get("registryStatus") == "expired" or (exp and exp < today.isoformat()):
        return _result("expired_document", [f"Valid until {exp} – expired on the assessment date "
                                             f"{today.isoformat()}."], comparisons, reg)
    return _result("synthetic_registry_match", ["Reference, holder, dates and type agree with the synthetic "
                                                "registry and with the upload details."], comparisons, reg)


def _result(outcome, reasons, comparisons, reg) -> dict:
    return {"outcome": outcome, "label": LABELS[outcome], "reviewRequired": outcome in REVIEW, "reasons": reasons,
            "comparisons": comparisons, "registryEntryId": (reg or {}).get("id"), "ruleVersion": RULE_VERSION,
            "officialVerification": False,
            "disclaimer": "Synthetic academic registry only – not a CDSCO or any official verification."}
