"""DeBERTa MNLI inference adapter with dynamic id2label inspection and batching."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import torch

from app.ai.ml.embeddings import resolve_cached_hf_revision
from app.config import Settings

logger = logging.getLogger(__name__)

# Domain-agnostic auxiliary NLI hypotheses for separating context reuse and partial support.
CONTEXT_MISMATCH_HYPOTHESIS = (
    "This photo, video, image, recording, or event comes from a different date "
    "or context than claimed."
)
PARTIAL_SUPPORT_HYPOTHESIS_TEMPLATE = "This text supports or suggests that: {claim}"


class NliModelUnavailableError(RuntimeError):
    """Raised when the configured NLI model cannot be downloaded or loaded."""


@dataclass(frozen=True)
class NliPrediction:
    label: str  # entailment | contradiction | neutral
    probabilities: dict[str, float]
    model_revision: str
    truncated: bool = False


_PINNED_NLI_REVISIONS: dict[str, str] = {
    "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli": "6f5cf0a2b59cabb106aca4c287eed12e357e90eb",
}


@lru_cache(maxsize=2)
def _load_nli_pipeline(model_name: str, device: str) -> tuple[Any, Any, dict[int, str], str]:
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    pinned_rev = _PINNED_NLI_REVISIONS.get(model_name)
    if pinned_rev:
        tokenizer = AutoTokenizer.from_pretrained(model_name, revision=pinned_rev)
        model = AutoModelForSequenceClassification.from_pretrained(model_name, revision=pinned_rev)
    else:
        tokenizer = AutoTokenizer.from_pretrained(model_name)  # nosec B615
        model = AutoModelForSequenceClassification.from_pretrained(model_name)  # nosec B615
    model.to(device)
    model.eval()

    raw_id2label = getattr(model.config, "id2label", None) or {}
    id2label = {int(k): str(v).lower() for k, v in raw_id2label.items()}
    if not id2label:
        raise NliModelUnavailableError(f"NLI model '{model_name}' missing id2label mapping.")
    commit_hash = getattr(model.config, "_commit_hash", None)
    if not commit_hash or str(commit_hash) == "loaded":
        commit_hash = resolve_cached_hf_revision(model_name, fallback="loaded")
    short_hash = str(commit_hash)[:12] if commit_hash and commit_hash != "loaded" else "loaded"
    revision = f"{model_name}@{short_hash}"
    return tokenizer, model, id2label, revision


def _canonical_nli_label(raw_label: str) -> str:
    low = raw_label.lower()
    if "not_entail" in low or "non_entail" in low:
        return "neutral"
    if "entail" in low:
        return "entailment"
    if "contradict" in low:
        return "contradiction"
    return "neutral"


def _offline_lexical_nli(premise: str, hypothesis: str) -> NliPrediction:
    """Explicit offline test-harness fallback only when VERILENS_OFFLINE_LEXICAL_NLI=1."""
    p_low = premise.lower()
    h_low = hypothesis.lower()
    h_toks = {t.strip(".,?!\"'") for t in h_low.split() if len(t) > 2}
    p_toks = {t.strip(".,?!\"'") for t in p_low.split() if len(t) > 2}
    overlap = len(h_toks & p_toks) / max(len(h_toks), 1)
    neg_markers = ("not ", "no ", "never ", "remain $", "did not", "was not", "false", "2019")
    has_neg_conflict = any(m in p_low for m in neg_markers) and not any(
        m in h_low for m in neg_markers
    )
    if overlap >= 0.45 and has_neg_conflict:
        probs = {"entailment": 0.08, "contradiction": 0.82, "neutral": 0.10}
        return NliPrediction("contradiction", probs, "offline-lexical-nli")
    if overlap >= 0.5:
        probs = {"entailment": 0.80, "contradiction": 0.05, "neutral": 0.15}
        return NliPrediction("entailment", probs, "offline-lexical-nli")
    probs = {"entailment": 0.15, "contradiction": 0.15, "neutral": 0.70}
    return NliPrediction("neutral", probs, "offline-lexical-nli")


def score_nli_pairs(
    pairs: list[tuple[str, str]],
    settings: Settings,
    *,
    batch_size: int = 8,
    max_length: int = 512,
) -> list[NliPrediction]:
    """Run batched NLI inference on (premise=evidence, hypothesis=claim) pairs."""
    if not pairs:
        return []

    if os.environ.get("VERILENS_OFFLINE_LEXICAL_NLI") == "1":
        if settings.app_mode == "live" or settings.app_env == "production":
            raise NliModelUnavailableError(
                "Offline lexical NLI fallback is forbidden in live or production mode."
            )
        return [_offline_lexical_nli(p, h) for p, h in pairs]

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        tokenizer, model, id2label, revision = _load_nli_pipeline(settings.nli_model, device)
    except Exception as exc:
        raise NliModelUnavailableError(
            f"Unable to load NLI model '{settings.nli_model}': {type(exc).__name__}"
        ) from exc

    results: list[NliPrediction] = []
    for start in range(0, len(pairs), batch_size):
        batch = pairs[start : start + batch_size]
        premises = [p for p, _ in batch]
        hypotheses = [h for _, h in batch]

        encoded = tokenizer(
            premises,
            hypotheses,
            padding=True,
            truncation=True,
            max_length=max_length,
            return_overflowing_tokens=False,
            return_tensors="pt",
        )
        # Flag any pair whose combined token length likely approached max_length
        input_ids = encoded["input_ids"]
        encoded = {k: v.to(device) for k, v in encoded.items()}

        with torch.no_grad():
            logits = model(**encoded).logits
            probs_tensor = torch.softmax(logits, dim=-1).cpu()

        for row_idx in range(len(batch)):
            row_probs = probs_tensor[row_idx].tolist()
            mapped: dict[str, float] = {"entailment": 0.0, "contradiction": 0.0, "neutral": 0.0}
            for idx, prob in enumerate(row_probs):
                canon = _canonical_nli_label(id2label.get(idx, "neutral"))
                mapped[canon] = round(float(prob), 4)
            best_label = max(mapped, key=lambda k: mapped[k])
            truncated = int(input_ids[row_idx].shape[0]) >= max_length
            if truncated:
                logger.warning("NLI input truncated at %d tokens.", max_length)
            results.append(
                NliPrediction(
                    label=best_label,
                    probabilities=mapped,
                    model_revision=revision,
                    truncated=truncated,
                )
            )
    return results
