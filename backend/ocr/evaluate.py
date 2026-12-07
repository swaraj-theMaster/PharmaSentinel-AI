"""OCR research evaluation (Stage 9, Module T).

    python -m ocr.evaluate --docs 90 --dev 36

Data: fictional documents derived from the research dataset's ``documents.csv`` (synthetic organisations),
rendered by THREE template families:
  B – the Stage 4 PNG template          → DEVELOPMENT set (used to choose the preprocessing profile)
  A – the Stage 4 PDF template          → final TEST set
  C – a new alternative layout (other wording / positions) → final TEST set (template not seen in development)
Content variants: valid, wrong_number, wrong_expiry, unknown_reference, expired, missing_field.
Image degradations: none, rotated, blurred, low_contrast, noisy, unreadable.
Every document is watermarked "SAMPLE — ACADEMIC DEMO — NOT VALID FOR OFFICIAL USE".
Ground truth (printed values + expected outcome) is kept separately and only used for scoring.

Metrics: character / word error rate on the six field lines, per-field extraction accuracy, critical-field
(reference + expiry) exact match, outcome accuracy, problem-detection precision / recall (positive = the document
must NOT receive a positive automated match), unreadable detection, processing time.
"""

from __future__ import annotations

import io
import json
import random
import time
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from seed.documents import WATERMARK, SampleSpec, _d, _dash_text, render_pdf, render_png

from . import assess as A
from . import engine as E
from . import fields as FD

TODAY = date(2026, 12, 1)
CONTENT = ["valid", "wrong_number", "wrong_expiry", "unknown_reference", "expired", "missing_field"]
DEGRADE = ["none", "rotated", "blurred", "low_contrast", "noisy", "unreadable"]
EXPECTED = {"valid": {"synthetic_registry_match"}, "wrong_number": {"unknown_reference", "registry_mismatch"},
            "wrong_expiry": {"registry_mismatch"}, "unknown_reference": {"unknown_reference"},
            "expired": {"expired_document"}, "missing_field": {"missing_required_field"}}
REVIEW_OK = {"unreadable_document", "insufficient_ocr_confidence", "missing_required_field"}


def lev(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def render_alt(spec: SampleSpec) -> bytes:
    """Template family C: a different layout and wording (not used during development)."""
    p = spec.printed()
    img = Image.new("RGB", (1240, 1754), (252, 252, 247))
    d = ImageDraw.Draw(img)

    def font(size):
        return ImageFont.load_default(size=size)

    mark = Image.new("RGBA", (1600, 120), (0, 0, 0, 0))
    _dash_text(ImageDraw.Draw(mark), (10, 20), WATERMARK, font(50), (215, 215, 205, 255))
    mark = mark.rotate(-25, expand=True)
    for oy in (250, 900):
        img.paste(mark, (-150, oy), mark)
    d.rectangle([60, 60, 1180, 300], fill=(230, 240, 238))
    d.text((90, 100), p["documentTitle"], fill=(20, 60, 60), font=font(48))
    d.text((90, 180), p["issuingAuthority"], fill=(20, 60, 60), font=font(28))
    rows = [("Certificate No.", p["referenceNumber"] or "(not filled in)"), ("Holder", p["holderName"]),
            ("Holder reference", p["holderReference"]), ("Authority", p["issuingAuthority"]),
            ("Issued on", _d(p["issueDate"])), ("Expires on", _d(p["expiryDate"]))]
    y = 400
    for label, value in rows:
        d.text((90, y), f"{label}: {value}", fill=(10, 10, 10), font=font(32))
        y += 75
    _dash_text(d, (620, 1650), WATERMARK, font(28), (150, 25, 25), anchor="mm")
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


GT_LABELS = {"A": ["Reference number", "Issued to", "Holder reference", "Issuing authority", "Date of issue",
                   "Valid until"],
             "C": ["Certificate No.:", "Holder:", "Holder reference:", "Authority:", "Issued on:", "Expires on:"]}
GT_LABELS["B"] = GT_LABELS["A"]


def gt_lines(spec: SampleSpec, family: str) -> list[str]:
    p = spec.printed()
    vals = [p["referenceNumber"] or "(not filled in)", p["holderName"], p["holderReference"], p["issuingAuthority"],
            _d(p["issueDate"]), _d(p["expiryDate"])]
    return [f"{lab} {v}" for lab, v in zip(GT_LABELS[family], vals)]


def degrade(data: bytes, kind: str, rng: random.Random, is_pdf: bool) -> bytes:
    if kind == "none":
        return data
    if is_pdf:
        pages = E.load_pages(data)
        img = Image.fromarray(pages[0])
    else:
        img = Image.open(io.BytesIO(data)).convert("L")
    if kind == "rotated":
        img = img.rotate(rng.choice([-1, 1]) * rng.uniform(3, 8), expand=True, fillcolor=255)
    elif kind == "blurred":
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(1.5, 2.5)))
    elif kind == "low_contrast":
        img = ImageEnhance.Contrast(img).enhance(rng.uniform(0.2, 0.35))
    elif kind == "noisy":
        a = np.array(img).astype(np.float32) + np.random.default_rng(rng.randint(0, 10**6)).normal(0, rng.uniform(18, 30),
                                                                                                   img.size[::-1])
        img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    elif kind == "unreadable":
        img = img.filter(ImageFilter.GaussianBlur(7))
        a = np.array(ImageEnhance.Contrast(img).enhance(0.15)).astype(np.float32)
        a += np.random.default_rng(rng.randint(0, 10**6)).normal(0, 60, a.shape)
        img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    b = io.BytesIO()
    (img.convert("RGB").save(b, "JPEG", quality=88) if rng.random() < 0.3 else img.save(b, "PNG"))
    return b.getvalue()


def build_cases(docs: pd.DataFrame, n: int, family_pool: list[str], seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows = docs.sample(n=min(n, len(docs)), random_state=seed).to_dict("records")
    cases = []
    for i, r in enumerate(rows):
        fam = family_pool[i % len(family_pool)]
        content = CONTENT[i % len(CONTENT)]
        deg = rng.choice(DEGRADE[:5]) if i % 7 else "unreadable"
        issued = datetime.fromisoformat(r["issued"]).replace(tzinfo=timezone.utc)
        exp_true = datetime.combine(TODAY + timedelta(days=rng.randint(200, 1500)), datetime.min.time(), timezone.utc)
        if content == "expired":
            exp_true = datetime.combine(TODAY - timedelta(days=rng.randint(30, 900)), datetime.min.time(), timezone.utc)
        reg = {"id": f"RREG-{r['doc_ref']}", "referenceNumber": r["number"], "holderName": r["holder_name"],
               "typeCode": r["type_code"], "issuedAt": issued, "expiresAt": exp_true,
               "registryStatus": "expired" if content == "expired" else "listed"}
        number = r["number"]
        printed_exp = exp_true
        variant = "valid"
        if content == "wrong_number":
            digits = [c for c in number]
            j = max(k for k, c in enumerate(digits) if c.isdigit())
            digits[j] = str((int(digits[j]) + 3) % 10)
            number = "".join(digits)
        elif content == "wrong_expiry":
            printed_exp = exp_true + timedelta(days=365)
        elif content == "unknown_reference":
            number = number.replace("SYN-", "SYX-")
            reg = None                                    # this document's number is not in the registry
        elif content == "expired":
            variant = "expired"
        elif content == "missing_field":
            variant = "missing_field"
        spec = SampleSpec(f"eval-{i:03d}", r["type_code"], number, r["holder_name"], r["org_id"], issued, printed_exp,
                          variant=variant, fmt="pdf" if fam == "A" else "png")
        declared = {"number": reg["referenceNumber"] if reg else number, "expiresAt": exp_true if reg else printed_exp,
                    "typeCode": r["type_code"]}
        cases.append({"case": spec.key, "family": fam, "content": content, "degradation": deg, "spec": spec,
                      "registry": reg, "declared": declared,
                      "expected": EXPECTED[content] if deg != "unreadable" else REVIEW_OK})
    return cases


def render_case(c: dict, rng: random.Random) -> bytes:
    s = c["spec"]
    raw = render_pdf(s) if c["family"] == "A" else (render_png(s) if c["family"] == "B" else render_alt(s))
    return degrade(raw, c["degradation"], rng, c["family"] == "A")


def run_case(c: dict, data: bytes, registry: dict, profile: str) -> dict:
    t0 = time.perf_counter()
    try:
        o = E.run(data, profile=profile)
        f = FD.extract(o)
        a = A.assess(f, o, c["declared"], registry.get, TODAY)
    except E.OcrError as exc:
        return {"outcome": "processing_failed", "error": exc.code, "seconds": round(time.perf_counter() - t0, 2)}
    gt = gt_lines(c["spec"], c["family"])
    ocr_lines = [FD.clean(x) for x in o["text"].splitlines() if FD.clean(x)]
    ce = cn = we = wn = 0
    for g in gt:
        best = max(ocr_lines, key=lambda x: SequenceMatcher(None, g.lower(), x.lower()).ratio(), default="")
        if SequenceMatcher(None, g.lower(), best.lower()).ratio() < 0.3:
            best = ""
        ce += lev(g, best)
        cn += len(g)
        we += lev(g.split(), best.split())
        wn += len(g.split())
    p = c["spec"].printed()
    truth = {"referenceNumber": FD.normalize_reference(p["referenceNumber"]) if p["referenceNumber"] else None,
             "holderName": FD.normalize_name(p["holderName"]), "issueDate": p["issueDate"], "expiryDate": p["expiryDate"],
             "issuingAuthority": FD.normalize_name(p["issuingAuthority"])}
    got = {"referenceNumber": f["referenceNumber"]["normalized"], "holderName": FD.normalize_name(f["holderName"]["normalized"]),
           "issueDate": f["issueDate"]["normalized"], "expiryDate": f["expiryDate"]["normalized"],
           "issuingAuthority": FD.normalize_name(f["issuingAuthority"]["normalized"])}
    return {"outcome": a["outcome"], "seconds": round(time.perf_counter() - t0, 2), "chars": cn, "charErrors": ce,
            "words": wn, "wordErrors": we, "meanConfidence": o["meanConfidence"], "steps": "; ".join(o["steps"][0]),
            **{f"field_{k}": int(got[k] == truth[k]) for k in truth}}


def summarise(df: pd.DataFrame) -> dict:
    fcols = [k for k in df.columns if k.startswith("field_")]
    df = df.assign(**{k: df[k].fillna(0).astype(int) for k in fcols})   # a failed read counts as a WRONG field
    ok = df[df.outcome != "processing_failed"]
    pos_true = df.content.ne("valid") | df.degradation.eq("unreadable")          # must NOT get a positive match
    pos_pred = df.outcome.ne("synthetic_registry_match")
    tp = int((pos_true & pos_pred).sum())
    fp = int((~pos_true & pos_pred).sum())
    fn = int((pos_true & ~pos_pred).sum())
    readable = df[df.degradation.ne("unreadable") & df.content.ne("missing_field")]
    unread = df[df.degradation.eq("unreadable")]
    return {"documents": int(len(df)),
            "cer": round(ok.charErrors.sum() / max(1, ok.chars.sum()), 4),
            "wer": round(ok.wordErrors.sum() / max(1, ok.words.sum()), 4),
            "fieldAccuracy": {k.replace("field_", ""): round(float(readable[k].mean()), 4)
                              for k in df.columns if k.startswith("field_")},
            "criticalExactMatch": round(float((readable.field_referenceNumber & readable.field_expiryDate).mean()), 4),
            "outcomeAccuracy": round(float(df.correct.mean()), 4),
            "problemDetection": {"tp": tp, "fp": fp, "fn": fn,
                                 "precision": round(tp / (tp + fp), 4) if tp + fp else None,
                                 "recall": round(tp / (tp + fn), 4) if tp + fn else None},
            "unreadableToReview": round(float(unread.outcome.isin(REVIEW_OK).mean()), 4) if len(unread) else None,
            "secondsMedian": round(float(df.seconds.median()), 2), "secondsP90": round(float(df.seconds.quantile(.9)), 2)}


def evaluate(docs_csv: Path, out: Path, n_test: int = 90, n_dev: int = 36, seed: int = 42,
             splits: tuple[str, ...] = ("development", "test")) -> dict:
    docs = pd.read_csv(docs_csv)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    results = {}
    for split, n, fams, profiles in (("development", n_dev, ["B"], ["none", "light", "full"]),
                                     ("test", n_test, ["A", "C"], ["none", E.DEFAULT_PROFILE])):
        if split not in splits:
            continue
        cases = build_cases(docs if split == "test" else docs.iloc[::-1], n, fams, seed + (0 if split == "test" else 7))
        registry = {FD.normalize_reference(c["registry"]["referenceNumber"]): c["registry"] for c in cases
                    if c["registry"]}
        rows = []
        for c in cases:
            data = render_case(c, rng)
            for prof in profiles:
                r = run_case(c, data, registry, prof)
                rows.append({"split": split, "profile": prof, "case": c["case"], "family": c["family"],
                             "content": c["content"], "degradation": c["degradation"],
                             "expected": "|".join(sorted(c["expected"])),
                             "correct": int(r["outcome"] in c["expected"]), **r})
        df = pd.DataFrame(rows)
        df.to_csv(out / f"ocr_{split}_cases.csv", index=False)
        results[split] = summarise_split(df, profiles)
    return _write(results, out)


def summarise_split(df: pd.DataFrame, profiles) -> dict:
    res = {prof: summarise(df[df.profile == prof]) for prof in profiles}
    res["byDegradation"] = df.groupby(["profile", "degradation"]).correct.mean().round(3).unstack(0).to_dict()
    res["failures"] = df[df.correct == 0][["profile", "case", "family", "content", "degradation", "expected",
                                           "outcome"]].head(25).to_dict("records")
    return res


def resummarise(out: Path) -> dict:
    """Rebuild ocr_metrics.json from the saved per-case CSVs (no OCR is re-run)."""
    results = {}
    for split in ("development", "test"):
        f = out / f"ocr_{split}_cases.csv"
        if f.exists():
            df = pd.read_csv(f)
            results[split] = summarise_split(df, list(dict.fromkeys(df.profile)))
    return _write(results, out)


def _write(results: dict, out: Path) -> dict:
    results["defaultProfile"] = E.DEFAULT_PROFILE
    results["engine"] = E.engine_version()
    (out / "ocr_metrics.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    return results


if __name__ == "__main__":
    import argparse
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from ml import config as C

    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="full-s20261201")
    ap.add_argument("--docs", type=int, default=90)
    ap.add_argument("--dev", type=int, default=36)
    ap.add_argument("--split", choices=["development", "test", "both"], default="both")
    ap.add_argument("--resummarise", help="existing report folder: rebuild the summary from its saved CSVs")
    a = ap.parse_args()
    if a.resummarise:
        print(json.dumps(resummarise(Path(a.resummarise)), indent=1, default=str))
        sys.exit(0)
    res = evaluate(C.DATASETS_DIR / a.dataset / "documents.csv", C.REPORTS_DIR / f"ocr-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
                   a.docs, a.dev, splits=("development", "test") if a.split == "both" else (a.split,))
    print(json.dumps({k: v for k, v in res.items() if k != "failures"}, indent=1, default=str))
