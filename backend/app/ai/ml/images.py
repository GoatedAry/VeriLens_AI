"""Local image OCR (EasyOCR), perceptual-hash forensics, and synthetic-image classifier."""

from __future__ import annotations

import io
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import imagehash
import numpy as np
import torch
from PIL import Image

from app.ai.ml.embeddings import resolve_cached_hf_revision
from app.config import Settings


class OcrUnavailableError(RuntimeError):
    """Raised when EasyOCR fails to initialize or execute."""


class ImageClassifierUnavailableError(RuntimeError):
    """Raised when the configured synthetic-image classifier cannot be loaded or run."""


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


_PINNED_IMAGE_REVISIONS: dict[str, str] = {
    "umm-maybe/AI-image-detector": "c7e223baf11bc40528af364ba7bdea030ef42f9e",
}


@lru_cache(maxsize=2)
def _load_image_classifier(
    model_name: str, device: str
) -> tuple[Any, Any, dict[int, str], str]:
    from transformers import AutoImageProcessor, AutoModelForImageClassification

    pinned_rev = _PINNED_IMAGE_REVISIONS.get(model_name)
    if pinned_rev:
        processor = AutoImageProcessor.from_pretrained(model_name, revision=pinned_rev)
        model = AutoModelForImageClassification.from_pretrained(model_name, revision=pinned_rev)
    else:
        processor = AutoImageProcessor.from_pretrained(model_name)  # nosec B615
        model = AutoModelForImageClassification.from_pretrained(model_name)  # nosec B615
    model.to(device)
    model.eval()

    raw_id2label = getattr(model.config, "id2label", None) or {}
    id2label = {int(k): str(v).lower() for k, v in raw_id2label.items()}
    if not id2label:
        raise ImageClassifierUnavailableError(
            f"Image classifier '{model_name}' missing id2label mapping."
        )
    commit_hash = getattr(model.config, "_commit_hash", None)
    if not commit_hash or str(commit_hash) == "loaded":
        commit_hash = resolve_cached_hf_revision(model_name, fallback="loaded")
    short_hash = str(commit_hash)[:12] if commit_hash and commit_hash != "loaded" else "loaded"
    revision = f"{model_name}@{short_hash}"
    return processor, model, id2label, revision


def _is_synthetic_label(raw_label: str) -> bool:
    low = raw_label.lower()
    pattern = r"(?:^|[^a-z0-9])(artificial|synthetic|fake|ai|generated|deepfake)(?:[^a-z0-9]|$)"
    return bool(re.search(pattern, low))


_CALIBRATION_PATH = Path(__file__).with_name("image_classifier_calibration.json")


@lru_cache(maxsize=1)
def _load_calibration_profile() -> dict[str, Any]:
    """Load baseline temperature/threshold calibration profile if present."""
    if _CALIBRATION_PATH.exists():
        try:
            data = json.loads(_CALIBRATION_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {"temperature": 1.0, "threshold": 0.5, "calibration_method": "uncalibrated_default"}


def classify_synthetic_image(
    raw_bytes: bytes,
    settings: Settings,
    *,
    temperature: float | None = None,
) -> dict[str, Any]:
    """Run calibrated synthetic-vs-real classification on validated image bytes."""
    if not settings.image_classifier_model:
        raise ImageClassifierUnavailableError("IMAGE_CLASSIFIER_MODEL is not configured.")

    cal = _load_calibration_profile()
    cal_matches_model = cal.get("model") == settings.image_classifier_model
    empirically_validated = bool(
        cal_matches_model
        and cal.get("validated") is True
        and isinstance(cal.get("sample_size"), int)
        and int(cal["sample_size"]) >= 50
        and bool(cal.get("validation_dataset"))
    )
    eff_temp = float(
        temperature
        if temperature is not None
        else (cal.get("temperature", 1.0) if cal_matches_model else 1.0)
    )
    eff_threshold = float(cal.get("threshold", 0.5) if cal_matches_model else 0.5)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        processor, model, id2label, revision = _load_image_classifier(
            settings.image_classifier_model, device
        )
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            inputs = processor(images=rgb, return_tensors="pt")
        inputs = {k: v.to(device) for k, v in inputs.items()}
        with torch.no_grad():
            logits = model(**inputs).logits / max(eff_temp, 1e-3)
            probs = torch.softmax(logits, dim=-1).cpu()[0].tolist()
    except ImageClassifierUnavailableError:
        raise
    except Exception as exc:
        raise ImageClassifierUnavailableError(
            f"Synthetic-image classifier '{settings.image_classifier_model}' failed: "
            f"{type(exc).__name__}"
        ) from exc

    prob_by_label = {
        id2label[idx]: round(float(p), 4) for idx, p in enumerate(probs) if idx in id2label
    }
    synthetic_probs = [
        float(p)
        for idx, p in enumerate(probs)
        if idx in id2label and _is_synthetic_label(id2label[idx])
    ]
    if synthetic_probs:
        synthetic_score = round(sum(synthetic_probs), 4)
    else:
        # Fallback if labels are generic (e.g., LABEL_0 / LABEL_1): treat index 1 as positive class
        synthetic_score = round(float(probs[1]) if len(probs) > 1 else float(probs[0]), 4)

    predicted_label = "synthetic" if synthetic_score >= eff_threshold else "authentic"
    return {
        "score": synthetic_score,
        "label": predicted_label,
        "probabilities": prob_by_label,
        "model_revision": revision,
        "temperature": eff_temp,
        "threshold": eff_threshold,
        "calibrated": empirically_validated,
        "experimental": not empirically_validated,
        "calibration_status": "validated" if empirically_validated else "unvalidated",
    }
