"""Safe document loading, OpenCV preprocessing and Tesseract OCR (Stage 9, Modules O + P).

Safety (documents are untrusted):
* the file type is decided from its first bytes (``%PDF``, PNG, JPEG signatures) – never from the name;
* at most ``MAX_PAGES`` pages are rendered (pypdfium2, no JavaScript / forms executed), at ≤ 200 dpi and
  ≤ ``MAX_PIXELS`` per page; Pillow's decompression-bomb limit is enforced for images;
* Tesseract runs as a separate process with a timeout per page; nothing in the document is executed;
* extracted text is treated as untrusted data and is never written to logs.

Preprocessing is ADAPTIVE (evaluated in docs/OCR_ARCHITECTURE.md): measured image quality decides the steps –
deskew only for a detected skew, contrast stretching (CLAHE) only for low contrast, denoising only for noise,
sharpening + upscaling only for blur, adaptive thresholding only for low contrast or noise.
"""

from __future__ import annotations

import io
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

CONFIG_VERSION = "ocr-config-1.0"
REPO = Path(__file__).resolve().parents[2]
TESSERACT = Path(os.environ.get("PHARMA_TESSERACT") or REPO / "tools" / "tesseract" / "tesseract.exe")
MAX_PAGES = 2
MAX_PIXELS = 12_000_000
DPI = 200
PAGE_TIMEOUT_S = 45
LANG = "eng"
TESS_CONFIG = "--psm 6 --oem 1"
Image.MAX_IMAGE_PIXELS = 40_000_000      # decompression-bomb guard


class OcrError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def engine_version() -> str:
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT)
    return f"tesseract {pytesseract.get_tesseract_version()}"


def sniff(data: bytes) -> str:
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    raise OcrError("unsupported_file", "The file is not a PDF, PNG or JPEG (checked by content, not by name).")


def load_pages(data: bytes) -> list[np.ndarray]:
    kind = sniff(data)
    pages = []
    if kind == "pdf":
        import pypdfium2 as pdfium

        try:
            pdf = pdfium.PdfDocument(data)
        except Exception as exc:  # noqa: BLE001
            raise OcrError("unreadable_file", f"The PDF cannot be opened ({type(exc).__name__}).") from exc
        for i in range(min(len(pdf), MAX_PAGES)):
            page = pdf[i]
            w, h = page.get_size()
            scale = DPI / 72.0
            if w * h * scale * scale > MAX_PIXELS:
                scale = (MAX_PIXELS / (w * h)) ** 0.5
            pil = page.render(scale=scale).to_pil().convert("L")
            pages.append(np.array(pil))
        pdf.close()
    else:
        try:
            img = Image.open(io.BytesIO(data))
            img.verify()
            img = Image.open(io.BytesIO(data))
            img = ImageOps.exif_transpose(img).convert("L")
        except Exception as exc:  # noqa: BLE001
            raise OcrError("unreadable_file", f"The image cannot be decoded ({type(exc).__name__}).") from exc
        if img.width * img.height > MAX_PIXELS:
            f = (MAX_PIXELS / (img.width * img.height)) ** 0.5
            img = img.resize((int(img.width * f), int(img.height * f)))
        pages.append(np.array(img))
    if not pages:
        raise OcrError("unreadable_file", "The document has no pages.")
    return pages


# ---------------------------------------------------------------------------- quality + preprocessing
def quality(gray: np.ndarray) -> dict:
    small = cv2.resize(gray, None, fx=0.5, fy=0.5) if gray.shape[1] > 1600 else gray
    lap = float(cv2.Laplacian(small, cv2.CV_64F).var())
    # ink vs paper: a document page is mostly white, so the 1st / 99th percentiles measure the text contrast
    contrast = float(np.percentile(gray, 99) - np.percentile(gray, 1))
    noise = float(np.mean(np.abs(gray.astype(np.int16) - cv2.medianBlur(gray, 3).astype(np.int16))))
    return {"sharpness": round(lap, 1), "contrast": round(contrast, 1), "noise": round(noise, 2),
            "skewDeg": round(estimate_skew(gray), 2), "width": int(gray.shape[1]), "height": int(gray.shape[0])}


def estimate_skew(gray: np.ndarray) -> float:
    """Projection-profile search: the angle whose horizontal projection is sharpest (text lines aligned)."""
    small = cv2.resize(gray, (min(800, gray.shape[1]), int(gray.shape[0] * min(800, gray.shape[1]) / gray.shape[1])))
    bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = bw.shape
    best, best_score = 0.0, -1.0
    for a in np.arange(-10, 10.01, 0.5):
        m = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
        r = cv2.warpAffine(bw, m, (w, h), flags=cv2.INTER_NEAREST)
        prof = r.sum(axis=1).astype(np.float64)
        score = float(np.var(prof))
        if score > best_score:
            best, best_score = float(a), score
    return best


# Preprocessing profiles compared in the OCR evaluation (docs/OCR_ARCHITECTURE.md). The DEFAULT profile was
# chosen on the DEVELOPMENT set only (template family B); the final test set (families A + C) is used once.
PROFILES = {
    "none": set(),
    "full": {"deskew", "sharpen", "denoise", "contrast"},
    "light": {"deskew", "sharpen", "denoise"},
}
DEFAULT_PROFILE = os.environ.get("PHARMA_OCR_PROFILE", "light")


def preprocess(gray: np.ndarray, q: dict | None = None, profile: str = "full") -> tuple[np.ndarray, list[str]]:
    q = q or quality(gray)
    allowed = PROFILES[profile]
    img = gray
    steps = []
    if "deskew" in allowed and abs(q["skewDeg"]) >= 0.75:
        h, w = img.shape
        m = cv2.getRotationMatrix2D((w / 2, h / 2), q["skewDeg"], 1.0)
        img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
        steps.append(f"deskew {q['skewDeg']}°")
    if "sharpen" in allowed and q["sharpness"] < 150:
        img = cv2.resize(img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        blur = cv2.GaussianBlur(img, (0, 0), 2.0)
        img = cv2.addWeighted(img, 1.8, blur, -0.8, 0)
        steps.append("upscale ×1.5 + unsharp mask (blur detected)")
    if "denoise" in allowed and q["noise"] > 6:
        img = cv2.fastNlMeansDenoising(img, None, h=15, templateWindowSize=7, searchWindowSize=21)
        steps.append("non-local means denoising (noise detected)")
    if "contrast" in allowed and q["contrast"] < 120:
        img = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(img)
        steps.append("CLAHE contrast enhancement (low contrast)")
    if "contrast" in allowed and (q["contrast"] < 120 or q["noise"] > 6):
        img = cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 15)
        steps.append("adaptive Gaussian threshold")
    if not steps:
        steps.append("none needed (clean page)")
    return img, steps


# ---------------------------------------------------------------------------- tesseract
@dataclass
class OcrPage:
    text: str
    words: list[tuple[str, float, int]] = field(default_factory=list)   # (word, confidence, line key)
    steps: list[str] = field(default_factory=list)
    quality: dict = field(default_factory=dict)
    seconds: float = 0.0


def tesseract(img: np.ndarray) -> tuple[str, list[tuple[str, float, int]]]:
    import pytesseract

    if not TESSERACT.exists():
        raise OcrError("ocr_engine_missing", "The OCR engine (Tesseract) is not installed on the server – run "
                                             r"scripts\ocr-setup.ps1, then press Retry.")
    pytesseract.pytesseract.tesseract_cmd = str(TESSERACT)
    try:
        d = pytesseract.image_to_data(img, lang=LANG, config=TESS_CONFIG, output_type=pytesseract.Output.DICT,
                                      timeout=PAGE_TIMEOUT_S)
    except RuntimeError as exc:                         # pytesseract raises RuntimeError on timeout
        raise OcrError("ocr_timeout", f"OCR exceeded {PAGE_TIMEOUT_S} s for one page.") from exc
    words, lines = [], {}
    for i, w in enumerate(d["text"]):
        if not w.strip():
            continue
        key = d["block_num"][i] * 10000 + d["par_num"][i] * 100 + d["line_num"][i]
        conf = float(d["conf"][i])
        words.append((w, conf, key))
        lines.setdefault(key, []).append(w)
    text = "\n".join(" ".join(v) for _, v in sorted(lines.items()))
    return text, words


def run(data: bytes, use_preprocessing: bool = True, profile: str | None = None) -> dict:
    t0 = time.perf_counter()
    pages = load_pages(data)
    profile = profile or (DEFAULT_PROFILE if use_preprocessing else "none")
    out_pages = []
    for gray in pages:
        tp = time.perf_counter()
        q = quality(gray)
        img, steps = preprocess(gray, q, profile) if profile != "none" else (gray, ["none (comparison run)"])
        text, words = tesseract(img)
        out_pages.append(OcrPage(text, words, steps, q, round(time.perf_counter() - tp, 2)))
    confs = [c for p in out_pages for _, c, _ in p.words if c >= 0]
    return {"text": "\n".join(p.text for p in out_pages), "pages": len(out_pages),
            "words": [w for p in out_pages for w in p.words],
            "meanConfidence": round(float(np.mean(confs)), 1) if confs else 0.0,
            "steps": [p.steps for p in out_pages], "quality": [p.quality for p in out_pages],
            "seconds": round(time.perf_counter() - t0, 2), "configVersion": CONFIG_VERSION,
            "preprocessing": profile}
