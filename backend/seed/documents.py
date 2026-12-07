"""Synthetic sample documents (Stage 4, Module B).

Every file is fictional and carries the watermark
``SAMPLE — ACADEMIC DEMO — NOT VALID FOR OFFICIAL USE`` on every page. No real
authority names, seals, signatures, certificate layouts or identity documents
are copied. Authorities are invented ("… (fictional)").

Output is deterministic: ReportLab runs in invariant mode and images are drawn
with Pillow's built-in font, so the same inputs always produce identical bytes
(and identical SHA-256 checksums).

Variants
* ``valid``            – complete, unexpired;
* ``expired``          – expiry date in the past (the upload form refuses it);
* ``missing_field``    – the reference number is left blank on the document;
* ``needs_correction`` – the holder name on the file does not match the record.

``ground_truth`` (what a future OCR step should read from the file) and the
``reference_registry`` records (a fictional authority registry for Stage 9)
are kept **separate** from the documents' review results.
"""

from __future__ import annotations

import io
import functools
from dataclasses import dataclass
from datetime import datetime, timedelta

WATERMARK = "SAMPLE — ACADEMIC DEMO — NOT VALID FOR OFFICIAL USE"

AUTHORITIES = {
    "gmp_certificate": "Academic GMP Inspection Office (fictional)",
    "manufacturing_licence": "Demo State Drug Control Board (fictional)",
    "warehouse_licence": "Demo State Drug Control Board (fictional)",
    "wholesale_licence": "Demo Wholesale Licensing Cell (fictional)",
    "retail_licence": "Demo Pharmacy Licensing Cell (fictional)",
    "driving_licence": "Demo Regional Transport Office (fictional)",
    "vehicle_document": "Demo Regional Transport Office (fictional)",
    "facility_document": "Demo Municipal Facilities Registry (fictional)",
}
TITLES = {
    "gmp_certificate": "Good Manufacturing Practice Certificate",
    "manufacturing_licence": "Manufacturing Licence",
    "warehouse_licence": "Storage / Wholesale Licence",
    "wholesale_licence": "Wholesale Drug Licence",
    "retail_licence": "Retail Drug Licence",
    "driving_licence": "Driving Licence Reference",
    "vehicle_document": "Vehicle Registration Reference",
    "facility_document": "Facility Registration Note",
}


@dataclass(frozen=True)
class SampleSpec:
    key: str
    type_code: str
    number: str
    holder: str
    holder_ref: str
    issued: datetime
    expires: datetime
    variant: str = "valid"
    fmt: str = "pdf"
    printed_holder: str | None = None

    @property
    def authority(self) -> str:
        return AUTHORITIES[self.type_code]

    @property
    def title(self) -> str:
        return TITLES[self.type_code]

    def printed(self) -> dict:
        """The values printed on the file (= OCR ground truth for Stage 9)."""
        holder = self.holder
        if self.variant == "needs_correction":
            holder = self.printed_holder or holder + " Pvt (mismatch)"
        return {"documentTitle": self.title, "referenceNumber": "" if self.variant == "missing_field" else self.number,
                "holderName": holder, "holderReference": self.holder_ref, "issuingAuthority": self.authority,
                "issueDate": self.issued.date().isoformat(), "expiryDate": self.expires.date().isoformat(),
                "watermark": WATERMARK}


def _d(value: str) -> str:
    return datetime.fromisoformat(value).strftime("%d %b %Y")


def render_pdf(spec: SampleSpec) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    p = spec.printed()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1, pageCompression=1)
    c.setTitle(f"{p['documentTitle']} – sample")
    c.setAuthor("PharmaSentinel AI synthetic data generator")
    c.setSubject(WATERMARK)
    w, h = A4
    # diagonal watermark (drawn first, light grey)
    c.saveState()
    c.setFillColorRGB(0.86, 0.88, 0.92)
    c.setFont("Helvetica-Bold", 24)
    c.translate(w / 2, h / 2)
    c.rotate(35)
    for dy in (-180, 0, 180):
        c.drawCentredString(0, dy, WATERMARK)
    c.restoreState()
    # frame + header
    c.setStrokeColorRGB(0.04, 0.16, 0.29)
    c.setLineWidth(2)
    c.rect(15 * mm, 15 * mm, w - 30 * mm, h - 30 * mm)
    c.setFillColorRGB(0.04, 0.16, 0.29)
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(w / 2, h - 28 * mm, p["issuingAuthority"].upper())
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(w / 2, h - 45 * mm, p["documentTitle"])
    c.setFont("Helvetica", 10)
    c.setFillColorRGB(0.6, 0.1, 0.1)
    c.drawCentredString(w / 2, h - 54 * mm, WATERMARK)
    c.setFillColorRGB(0, 0, 0)
    rows = [("Reference number", p["referenceNumber"] or "(not filled in)"),
            ("Issued to", p["holderName"]),
            ("Holder reference", p["holderReference"]),
            ("Issuing authority", p["issuingAuthority"]),
            ("Date of issue", _d(p["issueDate"])),
            ("Valid until", _d(p["expiryDate"]))]
    y = h - 80 * mm
    for label, value in rows:
        c.setFont("Helvetica", 11)
        c.drawString(30 * mm, y, label)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(80 * mm, y, value)
        y -= 11 * mm
    c.setFont("Helvetica-Oblique", 9)
    c.setFillColorRGB(0.3, 0.3, 0.35)
    text = c.beginText(30 * mm, y - 8 * mm)
    for ln in ["This is a synthetic document generated for testing the PharmaSentinel AI academic prototype.",
               "It contains fictional names and references only. It has no seal and no signature and must not",
               "be used for any official purpose. Variant: " + spec.variant.replace("_", " ") + "."]:
        text.textLine(ln)
    c.drawText(text)
    c.setFont("Helvetica-Bold", 9)
    c.setFillColorRGB(0.6, 0.1, 0.1)
    c.drawCentredString(w / 2, 22 * mm, WATERMARK)
    c.showPage()
    c.save()
    return buf.getvalue()


def _dash_text(draw, xy, text, font, fill, anchor="la"):
    """Pillow's built-in font has no em dash: draw the text in parts and the dash as a bar."""
    parts = text.split("—")
    dash = font.getlength("M")
    gap = font.getlength(" ") * 0.2
    total = sum(font.getlength(p_) for p_ in parts) + (len(parts) - 1) * (dash + 2 * gap)
    x, y = xy
    if anchor == "mm":
        x -= total / 2
    top, bottom = font.getbbox("SAMPLE")[1], font.getbbox("SAMPLE")[3]
    mid = y + (top + bottom) / 2 - (bottom - top) / 2 - (bottom + top) / 2 if anchor == "mm" else y + (top + bottom) / 2
    for i, part in enumerate(parts):
        draw.text((x, y), part, fill=fill, font=font, anchor="lm" if anchor == "mm" else "la")
        x += font.getlength(part)
        if i < len(parts) - 1:
            yy = y if anchor == "mm" else mid
            h = max(2, int((bottom - top) * 0.09))
            draw.rectangle([x + gap, yy - h / 2, x + gap + dash, yy + h / 2], fill=fill)
            x += dash + 2 * gap


def render_png(spec: SampleSpec) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    p = spec.printed()
    img = Image.new("RGB", (1240, 1754), "white")  # A4 at 150 dpi
    draw = ImageDraw.Draw(img)

    def font(size):
        return ImageFont.load_default(size=size)

    # watermark tile
    mark = Image.new("RGBA", (1600, 120), (0, 0, 0, 0))
    _dash_text(ImageDraw.Draw(mark), (10, 20), WATERMARK, font(54), (205, 212, 222, 255))
    mark = mark.rotate(30, expand=True)
    for oy in (100, 650, 1200):
        img.paste(mark, (-200, oy), mark)
    draw.rectangle([40, 40, 1200, 1714], outline=(11, 42, 74), width=6)
    draw.text((620, 130), p["issuingAuthority"].upper(), fill=(11, 42, 74), font=font(30), anchor="mm")
    draw.text((620, 220), p["documentTitle"], fill=(11, 42, 74), font=font(54), anchor="mm")
    _dash_text(draw, (620, 290), WATERMARK, font(28), (150, 25, 25), anchor="mm")
    y = 420
    for label, value in [("Reference number", p["referenceNumber"] or "(not filled in)"),
                         ("Issued to", p["holderName"]), ("Holder reference", p["holderReference"]),
                         ("Issuing authority", p["issuingAuthority"]), ("Date of issue", _d(p["issueDate"])),
                         ("Valid until", _d(p["expiryDate"]))]:
        draw.text((120, y), label, fill=(60, 60, 70), font=font(30))
        draw.text((480, y), value, fill=(0, 0, 0), font=font(32))
        y += 80
    draw.text((120, y + 60), "Synthetic document for the PharmaSentinel AI academic prototype.", fill=(70, 70, 80),
              font=font(26))
    draw.text((120, y + 100), "Fictional names only. No seal, no signature. Not for official use.", fill=(70, 70, 80),
              font=font(26))
    _dash_text(draw, (620, 1640), WATERMARK, font(30), (150, 25, 25), anchor="mm")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


@functools.lru_cache(maxsize=64)
def render(spec: SampleSpec) -> tuple[bytes, str]:
    if spec.fmt == "png":
        return render_png(spec), "image/png"
    return render_pdf(spec), "application/pdf"


def file_name(spec: SampleSpec) -> str:
    return f"{spec.key}.{'png' if spec.fmt == 'png' else 'pdf'}"


# ===================================================================== the sample set


def _dt(y, m, d) -> datetime:
    from app.clock import UTC

    return datetime(y, m, d, tzinfo=UTC)


SEED_FORMATS = {"DOC-05": "png", "DOC-07": "png"}


def spec_for_seed_document(doc: dict, holder: str) -> SampleSpec:
    """The sample file of a seeded document, drawn from the record itself (same number,
    holder and expiry date as the database)."""
    code = doc["typeCode"]
    issued = (doc["expiresAt"] - timedelta(days=5 * 365)).replace(hour=0, minute=0, second=0, microsecond=0)
    return SampleSpec(f"seed-{doc['id']}", code, doc["number"], holder, doc["ownerId"], issued,
                      doc["expiresAt"].replace(hour=0, minute=0, second=0, microsecond=0),
                      fmt=SEED_FORMATS.get(doc["id"], "pdf"))


def upload_sample_specs() -> list[SampleSpec]:
    """Extra files for trying the upload / review screens by hand (written to
    backend/exports/sample_documents by ``python -m seed sample-documents``)."""
    S = SampleSpec
    return [
        S("manufacturer-gmp-valid", "gmp_certificate", "DEMO-GMP-0103", "Fictional Demo Labs", "applicant",
          _dt(2026, 1, 15), _dt(2029, 1, 14)),
        S("manufacturer-licence-valid", "manufacturing_licence", "DEMO-MFG-LIC-0103", "Fictional Demo Labs",
          "applicant", _dt(2026, 1, 15), _dt(2031, 1, 14)),
        S("manufacturer-gmp-expired", "gmp_certificate", "DEMO-GMP-0099", "Fictional Demo Labs", "applicant",
          _dt(2021, 5, 1), _dt(2024, 4, 30), "expired"),
        S("manufacturer-gmp-missing-number", "gmp_certificate", "DEMO-GMP-0104", "Fictional Demo Labs", "applicant",
          _dt(2026, 2, 1), _dt(2029, 1, 31), "missing_field"),
        S("manufacturer-licence-needs-correction", "manufacturing_licence", "DEMO-MFG-LIC-0104", "Fictional Demo Labs",
          "applicant", _dt(2026, 2, 1), _dt(2031, 1, 31), "needs_correction",
          printed_holder="Fictional Demo Laboratories Pvt"),
        S("warehouse-licence-valid", "warehouse_licence", "DEMO-WH-LIC-0203", "Fictional Cold Store Hub", "applicant",
          _dt(2025, 11, 1), _dt(2030, 10, 31), fmt="png"),
        S("warehouse-facility-note", "facility_document", "DEMO-FAC-0203", "Fictional Cold Store Hub", "applicant",
          _dt(2025, 11, 1), _dt(2030, 10, 31)),
        S("distributor-wholesale-valid", "wholesale_licence", "DEMO-WS-LIC-0303", "Fictional Demo Distributors",
          "applicant", _dt(2025, 6, 1), _dt(2030, 5, 31)),
        S("pharmacy-retail-valid", "retail_licence", "DEMO-RT-LIC-0403", "Fictional Corner Pharmacy", "applicant",
          _dt(2025, 9, 1), _dt(2030, 8, 31), fmt="png"),
        S("driver-licence-valid", "driving_licence", "DEMO-DL-0107", "Fictional Driver (demo)", "applicant",
          _dt(2022, 4, 1), _dt(2032, 3, 31), fmt="png"),
        S("driver-vehicle-valid", "vehicle_document", "MH-12-DEMO-0107", "Fictional Driver (demo)", "applicant",
          _dt(2024, 4, 1), _dt(2029, 3, 31)),
        S("driver-licence-expired", "driving_licence", "DEMO-DL-0098", "Fictional Driver (demo)", "applicant",
          _dt(2014, 1, 1), _dt(2024, 1, 1), "expired", fmt="png"),
    ]


def registry_records(seed_specs: dict[str, SampleSpec]) -> list[dict]:
    """Fictional authority registry (future Stage 9 OCR + registry matching ground truth).

    Never read by any user-facing endpoint; ``expectedOutcome`` describes what a future
    verification step should conclude – it is NOT a review decision."""
    out = []
    specs = list(seed_specs.items()) + [(None, s) for s in upload_sample_specs()]
    for doc_id, s in specs:
        outcome = {"valid": "match", "expired": "expired", "missing_field": "unreadable_reference",
                   "needs_correction": "holder_mismatch"}[s.variant]
        out.append({"id": f"REG-{s.key}", "registryName": s.authority, "referenceNumber": s.number,
                    "holderName": s.holder, "typeCode": s.type_code, "issuedAt": s.issued, "expiresAt": s.expires,
                    "registryStatus": "expired" if s.variant == "expired" else "listed", "sampleKey": s.key,
                    "seedDocumentId": doc_id, "groundTruth": s.printed(), "expectedOutcome": outcome,
                    "fictional": True, "note": "Synthetic registry entry for future OCR tests. Not a verification "
                                               "result and never shown as one."})
    return out
