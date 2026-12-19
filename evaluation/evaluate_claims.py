"""Evaluate atomic claim extraction precision, recall, and F1 on held-out dataset."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.services.claims import extract_claims  # noqa: E402


def _norm(s: str) -> str:
    return " ".join(s.lower().strip().rstrip(".").split())


async def main() -> None:
    data = json.loads(
        (Path(__file__).resolve().parent / "datasets" / "heldout_benchmark.json").read_text(
            encoding="utf-8"
        )
    )
    settings = Settings(app_env="test", app_mode="demo")
    tp = fp = fn = 0

    for item in data["claim_extraction"]:
        out = await extract_claims(input_text=item["text"], settings=settings)
        pred = {_norm(c.normalized_claim) for c in out.claims if c.checkable}
        gold = {_norm(g) for g in item["gold_claims"]}
        tp += len(pred & gold)
        fp += len(pred - gold)
        fn += len(gold - pred)

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    print(
        json.dumps(
            {
                "metric": "claim_extraction",
                "samples": len(data["claim_extraction"]),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1": round(f1, 4),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
