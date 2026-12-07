"""Document field extraction from OCR text (Stage 9, Module Q).

Labels are located with tolerant patterns (OCR may misread a letter of a label); the value is the rest of the
line. For every field we keep the ORIGINAL extracted text, the NORMALISED value, the OCR confidence of that line
(Tesseract word confidences – a text-recognition signal, not a probability of authenticity) and the method.

Normalisation rules (documented, conservative):
* whitespace collapsed; dash variants (– — ‐ ~) → "-";
* reference numbers: upper case, spaces removed; inside a digit group only: O→0, I/l/|→1, S→5 when surrounded by
  digits. Letters elsewhere are NEVER changed and a wrong number is never "corrected" towards a registry value;
* dates: "15 Jan 2026" / "15-01-2026" / "2026-01-15" → ISO; a month name is matched only exactly (after O→0
  digit repair) – otherwise the date is left unparsed (missing).
"""

from __future__ import annotations

import re
from datetime import date

LABELS = {
    "referenceNumber": r"r[ea]f[ea]r[ea]nc[ea]\s*n[uo]mb[ea]r",
    "holderName": r"(?:issued|lssued|1ssued)\s*t[o0]",
    "holderReference": r"h[o0]ld[ea]r\s*r[ea]f[ea]r[ea]nc[ea]",
    "issuingAuthority": r"[il1]ssu[il1]ng\s*auth[o0]r[il1]ty",
    "issueDate": r"dat[ea]\s*[o0]f\s*[il1]ssu[ea]",
    "expiryDate": r"val[il1]d\s*unt[il1][il1l]",
}
ALT_LABELS = {          # second template family (evaluation): different wording
    "referenceNumber": r"(?:certificate|licen[cs]e)\s*n[o0]\.?",
    "holderName": r"h[o0]lder",
    "issueDate": r"issued\s*[o0]n",
    "expiryDate": r"expir[ey]s?\s*[o0]n",
    "issuingAuthority": r"auth[o0]rity",
}
TITLES = {
    "Good Manufacturing Practice Certificate": "gmp_certificate", "Manufacturing Licence": "manufacturing_licence",
    "Storage / Wholesale Licence": "warehouse_licence", "Wholesale Drug Licence": "wholesale_licence",
    "Retail Drug Licence": "retail_licence", "Driving Licence Reference": "driving_licence",
    "Vehicle Registration Reference": "vehicle_document", "Facility Registration Note": "facility_document",
}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}
CRITICAL = ("referenceNumber", "expiryDate")


def clean(s: str) -> str:
    s = re.sub(r"[‐-―~]", "-", s)
    return re.sub(r"\s+", " ", s).strip(" :;|,.")


def first_token(raw: str | None) -> str | None:
    """Reference numbers of the fictional formats contain no spaces: the value is the first token
    (anything after it on the line is other print, e.g. watermark fragments)."""
    if not raw:
        return None
    toks = clean(raw).split(" ")
    return toks[0] if toks and toks[0] else None


def trim_fragments(raw: str | None) -> str | None:
    """Removes stray 1–2 character fragments (watermark letters) at the START and END of a name only."""
    if not raw:
        return None
    toks = clean(raw).split(" ")
    while toks and (len(toks[0]) <= 2 or not re.match(r"^[A-Za-z0-9]", toks[0])):
        toks.pop(0)
    while toks and (len(toks[-1]) <= 2 or not re.search(r"[A-Za-z0-9.)]$", toks[-1])):
        toks.pop()
    return " ".join(toks) or None


def normalize_reference(raw: str | None) -> str | None:
    if not raw:
        return None
    if "not filled" in raw.lower():
        return None
    s = (first_token(raw) or "").upper()
    if "NOTFILLED" in s or s in ("", "-"):
        return None

    def fix(m):
        return m.group(0).replace("O", "0").replace("I", "1").replace("L", "1").replace("|", "1").replace("S", "5")

    s = re.sub(r"(?<=\d)[OIL|S](?=\d)", lambda m: fix(m), s)
    return s


def normalize_name(raw: str | None) -> str | None:
    if not raw:
        return None
    return re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip() or None


def parse_date(raw: str | None) -> str | None:
    if not raw:
        return None
    s = clean(raw)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.search(r"(\d{1,2})[ \-/.]+([A-Za-z]{3})[a-z]*[ \-/.]+([0-9OoIl]{4})", s)
        m2 = re.search(r"(\d{1,2})[\-/.](\d{1,2})[\-/.](\d{4})", s)
        if m:
            d = int(m.group(1))
            mo = MONTHS.get(m.group(2).lower())
            y_txt = m.group(3).replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
            if mo is None or not y_txt.isdigit():
                return None
            y = int(y_txt)
        elif m2:
            d, mo, y = map(int, m2.groups())
        else:
            return None
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def _line_conf(words, line_text: str) -> float | None:
    toks = set(line_text.split())
    cs = [c for w, c, _ in words if w in toks and c >= 0]
    return round(sum(cs) / len(cs), 1) if cs else None


def extract(ocr: dict) -> dict:
    lines = [clean(x) for x in ocr["text"].splitlines() if clean(x)]
    words = ocr.get("words") or []
    fields: dict[str, dict] = {}
    for name in LABELS:
        found = None
        for pattern, method in ((LABELS[name], "label pattern"), (ALT_LABELS.get(name), "alternative label pattern")):
            if not pattern:
                continue
            for ln in lines:
                m = re.search(pattern, ln, flags=re.I)
                if m:
                    found = (ln, ln[m.end():].strip(" :-|"), method)
                    break
            if found:
                break
        if not found:
            fields[name] = {"raw": None, "normalized": None, "confidence": None, "method": "label not found"}
            continue
        ln, value, method = found
        norm = {"referenceNumber": normalize_reference, "holderName": trim_fragments,
                "holderReference": trim_fragments, "issuingAuthority": trim_fragments, "issueDate": parse_date,
                "expiryDate": parse_date}[name](value)
        if name in ("holderName", "issuingAuthority", "holderReference") and not norm:
            norm = None
        fields[name] = {"raw": value or None, "normalized": norm, "confidence": _line_conf(words, ln),
                        "method": method}
    title, type_code = None, None
    for ln in lines[:6]:
        for t, code in TITLES.items():
            if normalize_name(t) and normalize_name(t) in (normalize_name(ln) or ""):
                title, type_code = t, code
                break
        if title:
            break
    fields["documentTitle"] = {"raw": title, "normalized": type_code, "confidence": None,
                               "method": "known fictional title list"}
    return fields
