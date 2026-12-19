"""Evaluate SentenceTransformer + Chroma retrieval Recall@5 vs lexical baseline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import chromadb

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.ai.ml.embeddings import embed_passages  # noqa: E402
from app.config import Settings  # noqa: E402


def _lexical_rank(query: str, corpus: list[dict[str, str]], k: int = 5) -> list[str]:
    q_toks = {t.lower().strip(".,?!") for t in query.split() if len(t) > 2}
    scored = []
    for doc in corpus:
        d_toks = {t.lower().strip(".,?!") for t in doc["text"].split() if len(t) > 2}
        scored.append((len(q_toks & d_toks), doc["id"]))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [doc_id for score, doc_id in scored[:k] if score > 0]


def main() -> None:
    data = json.loads(
        (Path(__file__).resolve().parent / "datasets" / "heldout_benchmark.json").read_text(
            encoding="utf-8"
        )
    )
    corpus = data["retrieval_corpus"]
    queries = data["retrieval_queries"]
    settings = Settings(app_env="test", app_mode="demo")

    client = chromadb.EphemeralClient()
    col = client.get_or_create_collection(name="eval_corpus", metadata={"hnsw:space": "cosine"})
    vecs, rev = embed_passages([d["text"] for d in corpus], settings)
    col.upsert(
        ids=[d["id"] for d in corpus],
        embeddings=vecs,  # type: ignore[arg-type]
        documents=[d["text"] for d in corpus],
    )

    sem_recalls: list[float] = []
    lex_recalls: list[float] = []
    for q in queries:
        gold = set(q["gold_ids"])
        q_vec, _ = embed_passages([q["query"]], settings)
        res = col.query(query_embeddings=q_vec, n_results=5)  # type: ignore[arg-type]
        sem_ids = set((res.get("ids") or [[]])[0])
        lex_ids = set(_lexical_rank(q["query"], corpus, k=5))
        sem_recalls.append(len(gold & sem_ids) / len(gold))
        lex_recalls.append(len(gold & lex_ids) / len(gold))

    print(
        json.dumps(
            {
                "metric": "retrieval_recall_at_5",
                "embedding_revision": rev,
                "queries": len(queries),
                "corpus_size": len(corpus),
                "semantic_recall_at_5": round(sum(sem_recalls) / len(sem_recalls), 4),
                "lexical_baseline_recall_at_5": round(sum(lex_recalls) / len(lex_recalls), 4),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
