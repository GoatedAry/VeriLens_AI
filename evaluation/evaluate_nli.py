"""Evaluate pretrained DeBERTa NLI macro F1 and confusion matrix on held-out pairs."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.ml.nli import score_nli_pairs  # noqa: E402
from app.config import Settings  # noqa: E402

LABELS = ("entailment", "contradiction", "neutral")


def main() -> None:
    data = json.loads(
        (Path(__file__).resolve().parent / "datasets" / "heldout_benchmark.json").read_text(
            encoding="utf-8"
        )
    )
    items = data["nli_pairs"]
    settings = Settings(app_env="test", app_mode="demo")
    preds = score_nli_pairs([(x["premise"], x["hypothesis"]) for x in items], settings)

    confusion: dict[str, dict[str, int]] = {g: {p: 0 for p in LABELS} for g in LABELS}
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()

    for item, pred in zip(items, preds, strict=True):
        g = item["label"]
        p = pred.label
        confusion[g][p] += 1
        if g == p:
            tp[g] += 1
        else:
            fp[p] += 1
            fn[g] += 1

    per_label: dict[str, dict[str, float]] = {}
    f1s: list[float] = []
    for lbl in LABELS:
        prec = tp[lbl] / (tp[lbl] + fp[lbl]) if (tp[lbl] + fp[lbl]) else 0.0
        rec = tp[lbl] / (tp[lbl] + fn[lbl]) if (tp[lbl] + fn[lbl]) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        f1s.append(f1)
        per_label[lbl] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}

    print(
        json.dumps(
            {
                "metric": "nli_macro_f1",
                "model": preds[0].model_revision if preds else settings.nli_model,
                "samples": len(items),
                "macro_f1": round(sum(f1s) / len(LABELS), 4),
                "per_label": per_label,
                "confusion_matrix": confusion,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
