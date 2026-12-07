"""Phase D tests for PrivateFileStorage security, atomicity, checksums, and OCR integration."""

import hashlib
import io
import pytest
from PIL import Image, ImageDraw

from app.storage import PrivateFileStorage, StorageConflictError, StorageError, object_name_for


def test_private_storage_roundtrip_and_idempotency(tmp_path):
    store = PrivateFileStorage(tmp_path / "docs")
    name = object_name_for("ORG-01", "uid-1", "req-1", "pdf")
    payload = b"%PDF-1.4\n%sample test bytes\n"
    digest = hashlib.sha256(payload).hexdigest()

    obj = store.upload(name, payload, "application/pdf", {"docId": "DOC-1"})
    assert obj.name == name
    assert obj.size == len(payload)
    assert store.exists(name) is True
    assert store.download(name) == payload
    assert store.verify_checksum(name, digest) is True
    assert store.verify_checksum(name, "0" * 64) is False

    # Same bytes retry succeeds idempotently
    obj2 = store.upload(name, payload, "application/pdf", {"docId": "DOC-1"})
    assert obj2.size == len(payload)

    # Different bytes for same immutable path must fail
    with pytest.raises(StorageConflictError):
        store.upload(name, b"%PDF-1.4\n%modified\n", "application/pdf")

    listed = store.list()
    assert [o.name for o in listed] == [name]

    assert store.delete(name) is True
    assert store.exists(name) is False
    assert store.delete(name) is False


@pytest.mark.parametrize("bad_name", [
    "",
    "/etc/passwd",
    "documents/../../secret.txt",
    "documents\\ORG-01\\file.pdf",
    "documents/ORG-01/file.pdf\x00.png",
    "C:/Windows/win.ini",
    "documents/ORG-01/file.pdf.meta.json",
    "documents/ORG-01/file.tmp",
])
def test_private_storage_rejects_unsafe_paths(tmp_path, bad_name):
    store = PrivateFileStorage(tmp_path / "docs")
    with pytest.raises(StorageError):
        store.upload(bad_name, b"hello", "text/plain")
    with pytest.raises(StorageError):
        store.download(bad_name)


def test_private_storage_ocr_integration(tmp_path):
    from ocr.engine import run as ocr_run

    img = Image.new("RGB", (400, 120), "white")
    draw = ImageDraw.Draw(img)
    draw.text((20, 40), "PHARMA LICENCE MH-2026-001", fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    store = PrivateFileStorage(tmp_path / "docs")
    name = object_name_for("ORG-01", "uid-1", "ocr-1", "png")
    store.upload(name, png_bytes, "image/png")

    loaded = store.download(name)
    assert loaded == png_bytes
    res = ocr_run(loaded, use_preprocessing=True, profile="light")
    assert res["pages"] == 1
    assert "PHARMA" in res["text"] or "LICENCE" in res["text"]
