"""Evaluate image OCR and perceptual-hash pipeline; honestly report classifier status."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.ml.images import compute_phash_hex, run_ocr_on_bytes  # noqa: E402
from app.config import Settings  # noqa: E402


def main() -> None:
    settings = Settings(app_env="test", app_mode="demo")
    img = Image.new("RGB", (640, 160), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=28)
    draw.text((24, 55), "Metro bus fare $2.25", fill=(15, 23, 42), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()

    ocr_res = run_ocr_on_bytes(raw)
    phash = compute_phash_hex(raw)

    print(
        json.dumps(
            {
                "metric": "image_forensics",
                "ocr_engine": ocr_res.get("engine_revision"),
                "ocr_extracted": ocr_res.get("text"),
                "ocr_confidence": ocr_res.get("confidence"),
                "phash": phash,
                "synthetic_image_classifier_enabled": settings.enable_image_classifier,
                "synthetic_image_classifier_status": "not_evaluated",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
