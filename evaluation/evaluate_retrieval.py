"""Evaluate retrieval across lexical, semantic (MiniLM+Chroma), and hybrid+diversity reranking."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import chromadb

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.ml.embeddings import embed_passages, get_embedding_model_metadata  # noqa: E402
from app.ai.rag import deduplicate_and_rerank_evidence  # noqa: E402
from app.config import Settings  # noqa: E402


def _lexical_rank(query: str, corpus: list[dict[str, Any]], k: int = 10) -> list[str]:
    q_toks = {t.lower().strip(".,?!\"'") for t in query.split() if len(t) > 2}
    scored: list[tuple[int, str]] = []
    for doc in corpus:
        d_toks = {t.lower().strip(".,?!\"'") for t in doc["text"].split() if len(t) > 2}
        scored.append((len(q_toks & d_toks), str(doc["id"])))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [doc_id for score, doc_id in scored[:k] if score > 0]


def _score_ranking(
    ranked_ids: list[str],
    gold_ids: set[str],
    rel_map: dict[str, int] | None,
    k: int,
) -> tuple[float, float, float]:
    top = ranked_ids[:k]
    recall = len(set(top) & gold_ids) / len(gold_ids) if gold_ids else 0.0
    mrr = 0.0
    for idx, doc_id in enumerate(top, start=1):
        if doc_id in gold_ids:
            mrr = 1.0 / idx
            break
    if rel_map is None:
        rel_map = {gid: 1 for gid in gold_ids}
    dcg = sum(
        (2 ** rel_map.get(doc_id, 0) - 1) / math.log2(idx + 1)
        for idx, doc_id in enumerate(top, start=1)
    )
    ideal_rels = sorted(rel_map.values(), reverse=True)[:k]
    idcg = sum((2**r - 1) / math.log2(idx + 1) for idx, r in enumerate(ideal_rels, start=1))
    ndcg = dcg / idcg if idcg > 0 else 0.0
    return recall, mrr, ndcg


def _evaluate_dataset(path: Path, col_name: str, settings: Settings) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    corpus: list[dict[str, Any]] = data["retrieval_corpus"]
    queries: list[dict[str, Any]] = data["retrieval_queries"]

    client = chromadb.EphemeralClient()
    col = client.get_or_create_collection(name=col_name, metadata={"hnsw:space": "cosine"})
    vecs, rev = embed_passages([str(d["text"]) for d in corpus], settings)
    col.upsert(
        ids=[str(d["id"]) for d in corpus],
        embeddings=vecs,  # type: ignore[arg-type]
        documents=[str(d["text"]) for d in corpus],
        metadatas=[
            {
                "url": str(d.get("url", "")),
                "origin_group": str(d.get("origin_group", d["id"])),
            }
            for d in corpus
        ],
    )

    metrics: dict[str, dict[str, list[float]]] = {
        mode: {"r3": [], "r5": [], "mrr": [], "ndcg5": []}
        for mode in ("lexical", "semantic", "hybrid_reranked")
    }
    for q in queries:
        gold = {str(g) for g in q["gold_ids"]}
        rel_map = {str(k): int(v) for k, v in q["relevance"].items()} if "relevance" in q else None

        lex_ids = _lexical_rank(str(q["query"]), corpus, k=10)
        q_vec, _ = embed_passages([str(q["query"])], settings)
        res = col.query(query_embeddings=q_vec, n_results=min(10, len(corpus)))  # type: ignore[arg-type]
        s_ids = [str(x) for x in (res.get("ids") or [[]])[0]]
        s_docs = [str(x) for x in (res.get("documents") or [[]])[0]]
        s_metas = (res.get("metadatas") or [[]])[0]
        s_dists = (res.get("distances") or [[]])[0]

        hyb_input = [
            {
                "evidence_id": doc_id,
                "passage": s_docs[i],
                "canonical_url": str(s_metas[i].get("url", "")),
                "origin_group": str(s_metas[i].get("origin_group", doc_id)),
                "retrieval_score": max(0.0, 1.0 - float(s_dists[i])),
                "fetch_status": "ok",
            }
            for i, doc_id in enumerate(s_ids)
        ]
        hyb_out = deduplicate_and_rerank_evidence(str(q["query"]), hyb_input, max_records=10)
        h_ids = [str(r["evidence_id"]) for r in hyb_out]

        for mode, ranked in (
            ("lexical", lex_ids),
            ("semantic", s_ids),
            ("hybrid_reranked", h_ids),
        ):
            r3, _, _ = _score_ranking(ranked, gold, rel_map, k=3)
            r5, mrr, ndcg5 = _score_ranking(ranked, gold, rel_map, k=5)
            metrics[mode]["r3"].append(r3)
            metrics[mode]["r5"].append(r5)
            metrics[mode]["mrr"].append(mrr)
            metrics[mode]["ndcg5"].append(ndcg5)

    def _avg(xs: list[float]) -> float:
        return round(sum(xs) / len(xs), 4) if xs else 0.0

    return {
        "dataset": path.name,
        "embedding_revision": rev,
        "queries": len(queries),
        "corpus_size": len(corpus),
        "results": {
            mode: {
                "recall_at_3": _avg(vals["r3"]),
                "recall_at_5": _avg(vals["r5"]),
                "mrr_at_5": _avg(vals["mrr"]),
                "ndcg_at_5": _avg(vals["ndcg5"]),
            }
            for mode, vals in metrics.items()
        },
    }


def main() -> None:
    ds_dir = Path(__file__).resolve().parent / "datasets"
    settings = Settings(app_env="test", app_mode="demo")
    meta = get_embedding_model_metadata(settings)
    legacy = _evaluate_dataset(ds_dir / "heldout_benchmark.json", "eval_legacy", settings)
    heldout_v2 = _evaluate_dataset(ds_dir / "heldout_v2_benchmark.json", "eval_v2", settings)
    print(
        json.dumps(
            {
                "metric": "retrieval_evaluation",
                "model_metadata": meta,
                "legacy_heldout": legacy,
                "heldout_v2_frozen": heldout_v2,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
