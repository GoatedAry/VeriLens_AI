"""Evaluate standalone pretrained DeBERTa NLI on legacy (15) and frozen v2 (30) datasets."""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.ml.nli import score_nli_pairs  # noqa: E402
from app.config import Settings  # noqa: E402

LABELS = ("entailment", "contradiction", "neutral")


def _evaluate_split(path: Path, settings: Settings) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data["nli_pairs"]
    t0 = time.perf_counter()
    preds = score_nli_pairs([(x["premise"], x["hypothesis"]) for x in items], settings)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    confusion: dict[str, dict[str, int]] = {g: {p: 0 for p in LABELS} for g in LABELS}
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    support: Counter[str] = Counter()

    for item, pred in zip(items, preds, strict=True):
        g = item["label"]
        p = pred.label
        support[g] += 1
        confusion[g][p] += 1
        if g == p:
            tp[g] += 1
        else:
            fp[p] += 1
            fn[g] += 1

    per_label: dict[str, dict[str, float]] = {}
    f1s: list[float] = []
    weighted_f1 = 0.0
    total = len(items)
    for lbl in LABELS:
        prec = tp[lbl] / (tp[lbl] + fp[lbl]) if (tp[lbl] + fp[lbl]) else 0.0
        rec = tp[lbl] / (tp[lbl] + fn[lbl]) if (tp[lbl] + fn[lbl]) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        f1s.append(f1)
        weighted_f1 += f1 * (support[lbl] / max(total, 1))
        per_label[lbl] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}

    accuracy = sum(tp.values()) / max(total, 1)
    return {
        "dataset": path.name,
        "model": preds[0].model_revision if preds else settings.nli_model,
        "samples": total,
        "accuracy": round(accuracy, 4),
        "macro_f1": round(sum(f1s) / len(LABELS), 4),
        "weighted_f1": round(weighted_f1, 4),
        "total_latency_ms": round(elapsed_ms, 2),
        "per_label": per_label,
        "confusion_matrix": confusion,
    }


def main() -> None:
    ds_dir = Path(__file__).resolve().parent / "datasets"
    settings = Settings(app_env="test", app_mode="demo")
    print(
        json.dumps(
            {
                "metric": "standalone_nli",
                "legacy_heldout": _evaluate_split(ds_dir / "heldout_benchmark.json", settings),
                "heldout_v2_frozen": _evaluate_split(
                    ds_dir / "heldout_v2_benchmark.json", settings
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
