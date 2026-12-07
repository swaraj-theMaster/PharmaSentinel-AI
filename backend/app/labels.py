"""Stage 4 – real QR codes and printable carton labels.

The QR content is exactly the existing stable identifier – nothing new is
invented and nothing secret is added:

* carton label → the package's ``qrId`` (e.g. ``QR-PKG-013``), which the
  warehouse receipt workflow already accepts (``POST /shipments/{id}/scans``);
* batch label  → the batch's ``qrPayload`` (= the batch ID, e.g. ``BAT-05``).

No tokens, passwords, personal data or organisation secrets are encoded. A QR
code is a traceability reference; it does not prove that a physical product
is genuine.

PDFs are generated with ReportLab in "invariant" mode (no timestamps or random
IDs), so the same batch always produces byte-identical labels.
"""

from __future__ import annotations

import io
from datetime import datetime

import qrcode
from qrcode.constants import ERROR_CORRECT_M

from .errors import ApiError
from .operations import Ctx
from .records import project

# Brand colours (frontend/lib/core/tokens.dart: navy 0x102D4F, teal 0x0D9488).
NAVY = (0x10 / 255, 0x2D / 255, 0x4F / 255)
TEAL = (0x0D / 255, 0x94 / 255, 0x88 / 255)
WATERMARK = "ACADEMIC DEMO – NOT A REAL PRODUCT LABEL"
DISCLAIMER = "Traceability reference only. A QR code does not prove that a product is genuine."


def qr_image(payload: str, box_size: int = 10):
    q = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=box_size, border=4)
    q.add_data(payload)
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").get_image().convert("RGB")


def qr_png(payload: str, box_size: int = 10) -> bytes:
    buf = io.BytesIO()
    qr_image(payload, box_size).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ===================================================================== data


def _fmt(d: datetime | None) -> str:
    from .domain import format_date

    return format_date(d) if d else "–"


def label_sheet(ctx: Ctx, batch_id: str) -> dict | None:
    """Everything a label shows. Visible to the batch's manufacturer and the regulator
    (the same rule as the batch trace)."""
    v = ctx.actor
    b = ctx.batch(batch_id.strip().upper())
    if b is None or (not v.is_regulator and b["manufacturerId"] != v.organizationId):
        return None
    product = ctx.product(b["productId"]) or {}
    org = ctx.org(b["manufacturerId"]) or {}
    pkgs = sorted(ctx.data.where("packages", "batchId", "==", b["id"]), key=lambda p: p["id"])
    labels = [{"packageId": p["id"], "qrId": p["qrId"], "qrPayload": p["qrId"], "sequence": i + 1,
               "cartonCount": len(pkgs), "units": p["initialUnits"], "state": p["state"]}
              for i, p in enumerate(pkgs)]
    return {"batch": project("batches", b),
            "product": {"id": product.get("id"), "name": product.get("name"), "strength": product.get("strength"),
                        "form": product.get("form")},
            "manufacturer": {"id": org.get("id"), "name": org.get("name"), "registrationRef": org.get("registrationRef")},
            "batchQrPayload": b.get("qrPayload") or b["id"], "labels": labels,
            "watermark": WATERMARK, "note": DISCLAIMER}


def require_sheet(ctx: Ctx, batch_id: str) -> dict:
    sheet = label_sheet(ctx, batch_id)
    if sheet is None:
        raise ApiError("not_found", "Batch not found.")
    return sheet


def package_sheet(ctx: Ctx, package_id: str) -> tuple[dict, dict]:
    p = ctx.package(package_id.strip().upper())
    if p is None:
        raise ApiError("not_found", "Carton not found.")
    sheet = label_sheet(ctx, p["batchId"])
    if sheet is None:
        raise ApiError("not_found", "Carton not found.")
    label = next(lab for lab in sheet["labels"] if lab["packageId"] == p["id"])
    return sheet, label


# ===================================================================== PDF


def _draw_label(c, x: float, y: float, w: float, h: float, sheet: dict, label: dict) -> None:
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader

    b, product, mfr = sheet["batch"], sheet["product"], sheet["manufacturer"]
    c.saveState()
    c.setStrokeColorRGB(*NAVY)
    c.setLineWidth(0.8)
    c.roundRect(x, y, w, h, 3 * mm)
    # header band
    c.setFillColorRGB(*NAVY)
    c.roundRect(x, y + h - 9 * mm, w, 9 * mm, 3 * mm, stroke=0, fill=1)
    c.rect(x, y + h - 9 * mm, w, 4 * mm, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(x + 4 * mm, y + h - 6.2 * mm, "PharmaSentinel AI")
    c.setFont("Helvetica", 7)
    c.drawRightString(x + w - 4 * mm, y + h - 6.2 * mm, f"Carton {label['sequence']} of {label['cartonCount']}")
    # QR code (quiet zone included) on the right, its human-readable ID underneath
    qr_size = 36 * mm
    qx, qy = x + w - qr_size - 2 * mm, y + h - 10 * mm - qr_size
    c.drawImage(ImageReader(qr_image(label["qrPayload"], box_size=8)), qx, qy, qr_size, qr_size)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Courier-Bold", 9)
    c.drawCentredString(qx + qr_size / 2, qy - 1.5 * mm, label["qrId"])
    # text block on the left
    tx = x + 4 * mm
    ty = y + h - 15 * mm
    max_w = qx - tx - 1 * mm

    def line(text: str, font="Helvetica", size=7.5, gap=4.1 * mm):
        nonlocal ty
        c.setFont(font, size)
        if c.stringWidth(text, font, size) > max_w:
            while len(text) > 4 and c.stringWidth(text + "…", font, size) > max_w:
                text = text[:-1]
            text = text.rstrip() + "…"
        c.drawString(tx, ty, text)
        ty -= gap

    line(product.get("name") or b["productId"], "Helvetica-Bold", 9, 4.4 * mm)
    if product.get("strength") or product.get("form"):
        line(" · ".join(x for x in [product.get("strength"), product.get("form")] if x), "Helvetica", 7.5, 4.6 * mm)
    c.setFillColorRGB(*TEAL)
    line(f"Carton  {label['packageId']}", "Helvetica-Bold", 9)
    c.setFillColorRGB(0, 0, 0)
    line(f"Batch  {b['id']}  ·  No. {b['batchNumber']}")
    line(f"Quantity  {label['units']:,} units")
    line(f"Mfd  {_fmt(b.get('manufacturedAt'))}   Exp  {_fmt(b.get('expiresAt'))}")
    line(f"Mfr  {mfr.get('name') or b['manufacturerId']}")
    line(f"Ref  {b['manufacturerId']}" + (f" · {mfr['registrationRef']}" if mfr.get("registrationRef") else ""))
    # demo watermark band
    c.setFillColorRGB(0.93, 0.97, 0.97)
    c.rect(x + 0.4 * mm, y + 6 * mm, w - 0.8 * mm, 5 * mm, stroke=0, fill=1)
    c.setFillColorRGB(*TEAL)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawCentredString(x + w / 2, y + 7.7 * mm, WATERMARK)
    # footer
    c.setFont("Helvetica-Oblique", 5.6)
    c.setFillColorRGB(0.35, 0.4, 0.45)
    c.drawCentredString(x + w / 2, y + 2.4 * mm, DISCLAIMER)
    c.restoreState()


def labels_pdf(sheet: dict, only: list[dict] | None = None) -> bytes:
    """A4 sheet, 2 × 4 labels of 95 × 66 mm per page (all cartons), or one label
    on a label-sized page when ``only`` has a single entry."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    labels = only if only is not None else sheet["labels"]
    if not labels:
        raise ApiError("not_found", "This batch has no cartons.")
    buf = io.BytesIO()
    lw, lh = 95 * mm, 66 * mm
    single = len(labels) == 1 and only is not None
    page = (lw + 10 * mm, lh + 10 * mm) if single else A4
    c = canvas.Canvas(buf, pagesize=page, invariant=1, pageCompression=1)
    c.setTitle(f"PharmaSentinel AI demo labels – {sheet['batch']['id']}")
    c.setAuthor("PharmaSentinel AI (academic demo)")
    c.setSubject(WATERMARK)
    if single:
        _draw_label(c, 5 * mm, 5 * mm, lw, lh, sheet, labels[0])
        c.showPage()
    else:
        pw, ph = A4
        mx = (pw - 2 * lw) / 3
        top = ph - 18 * mm
        for i, label in enumerate(labels):
            slot = i % 8
            if slot == 0:
                if i:
                    c.showPage()
                c.setFont("Helvetica-Bold", 10)
                c.setFillColorRGB(*NAVY)
                c.drawString(mx, ph - 11 * mm, f"PharmaSentinel AI · carton labels · {sheet['batch']['id']} "
                                               f"({sheet['batch']['batchNumber']})")
                c.setFont("Helvetica", 7)
                c.drawRightString(pw - mx, ph - 11 * mm, f"Page {i // 8 + 1} of {(len(labels) + 7) // 8} · "
                                                         f"{WATERMARK}")
            col, row = slot % 2, slot // 2
            x = mx + col * (lw + mx)
            y = top - (row + 1) * lh - row * 4 * mm
            _draw_label(c, x, y, lw, lh, sheet, label)
        c.showPage()
    c.save()
    return buf.getvalue()


def batch_qr_png(sheet: dict) -> bytes:
    return qr_png(sheet["batchQrPayload"])
