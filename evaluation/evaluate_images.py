"""Evaluate image OCR and perceptual-hash pipeline; honestly report classifier status."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.ml.images import (
    ImageClassifierUnavailableError,
    classify_synthetic_image,
    compute_phash_hex,
    run_ocr_on_bytes,
)
from app.config import Settings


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

    classifier_status = "not_evaluated"
    classifier_result: dict[str, object] | None = None
    if settings.enable_image_classifier and settings.image_classifier_model:
        try:
            classifier_result = classify_synthetic_image(raw, settings)
            classifier_status = "evaluated"
        except ImageClassifierUnavailableError as exc:
            classifier_status = f"unavailable ({exc})"

    print(
        json.dumps(
            {
                "metric": "image_forensics",
                "ocr_engine": ocr_res.get("engine_revision"),
                "ocr_extracted": ocr_res.get("text"),
                "ocr_confidence": ocr_res.get("confidence"),
                "phash": phash,
                "synthetic_image_classifier_enabled": settings.enable_image_classifier,
                "synthetic_image_classifier_model": settings.image_classifier_model,
                "synthetic_image_classifier_status": classifier_status,
                "synthetic_image_classifier_result": classifier_result,
                "limitations": [
                    "Synthetic fixture PNG only; no licensed real-vs-synthetic calibration "
                    "dataset is present in the repository.",
                    "Perceptual hashing covers authorized local records only.",
                    "Classifier outputs are experimental/unvalidated and never prove authenticity.",
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
