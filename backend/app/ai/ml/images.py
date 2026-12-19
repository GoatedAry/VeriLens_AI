"""Local image OCR (EasyOCR) and perceptual-hash forensics utilities."""

from __future__ import annotations

import io
from functools import lru_cache
from typing import Any

import imagehash
import numpy as np
import torch
from PIL import Image


class OcrUnavailableError(RuntimeError):
    """Raised when EasyOCR fails to initialize or execute."""


@lru_cache(maxsize=1)
def _get_easyocr_reader() -> Any:
    import easyocr

    return easyocr.Reader(["en"], gpu=torch.cuda.is_available(), verbose=False)


def run_ocr_on_bytes(raw_bytes: bytes) -> dict[str, Any]:
    """Extract text spans and average confidence from validated image bytes."""
    try:
        reader = _get_easyocr_reader()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            arr = np.asarray(rgb)
        raw_results = reader.readtext(arr)
    except Exception as exc:
        raise OcrUnavailableError(f"EasyOCR failed: {type(exc).__name__}") from exc

    spans: list[dict[str, Any]] = []
    texts: list[str] = []
    confidences: list[float] = []
    for item in raw_results:
        if len(item) >= 3:
            bbox, txt, conf = item[0], str(item[1]).strip(), float(item[2])
            if txt:
                texts.append(txt)
                confidences.append(conf)
                spans.append(
                    {
                        "text": txt,
                        "confidence": round(conf, 4),
                        "bbox": [[int(pt[0]), int(pt[1])] for pt in bbox],
                    }
                )

    avg_conf = round(sum(confidences) / len(confidences), 4) if confidences else None
    return {
        "text": " ".join(texts),
        "spans": spans,
        "confidence": avg_conf,
        "language": "en",
        "engine_revision": "easyocr==1.7.2",
    }


def compute_phash_hex(raw_bytes: bytes) -> str:
    """Compute perceptual hash hex digest from image bytes."""
    with Image.open(io.BytesIO(raw_bytes)) as img:
        return str(imagehash.phash(img.convert("RGB")))
