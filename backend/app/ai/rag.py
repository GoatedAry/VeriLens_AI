"""LangChain chunking, scoped retriever, deduplication, and quality-aware reranking."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.ai.mcp_client import ScopedMcpToolkit
from app.schemas.common import ToolStatus


@dataclass(frozen=True)
class ChunkWithOffset:
    text: str
    ordinal: int
    start_offset: int
    end_offset: int
    locator: str
    content_hash: str


def chunk_text_with_offsets(
    text: str,
    *,
    chunk_size: int = 900,
    chunk_overlap: int = 135,
) -> list[ChunkWithOffset]:
    """Split text with RecursiveCharacterTextSplitter while retaining exact character offsets."""
    clean = text.strip()
    if not clean:
        return []

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    raw_chunks = splitter.split_text(clean)
    results: list[ChunkWithOffset] = []
    cursor = 0
    for idx, chunk in enumerate(raw_chunks):
        pos = clean.find(chunk, cursor)
        if pos < 0:
            pos = clean.find(chunk)
        start_off = pos if pos >= 0 else cursor
        end_off = start_off + len(chunk)
        cursor = max(cursor, start_off + 1)
        locator = f"chunk:{idx};chars:{start_off}-{end_off}"
        digest = hashlib.sha256(chunk.encode("utf-8")).hexdigest()
        results.append(
            ChunkWithOffset(
                text=chunk,
                ordinal=idx,
                start_offset=start_off,
                end_offset=end_off,
                locator=locator,
                content_hash=digest,
            )
        )
    return results


def _lexical_overlap(query: str, passage: str) -> float:
    q_toks = {t.lower().strip(".,?!\"'") for t in query.split() if len(t) > 2}
    p_toks = {t.lower().strip(".,?!\"'") for t in passage.split() if len(t) > 2}
    if not q_toks or not p_toks:
        return 0.0
    return len(q_toks & p_toks) / len(q_toks)


def deduplicate_and_rerank_evidence(
    query: str,
    records: list[dict[str, Any]],
    *,
    max_records: int = 40,
) -> list[dict[str, Any]]:
    """Deduplicate by content_hash/URL and rerank using semantic + lexical + origin diversity."""
    seen_hashes: set[str] = set()
    seen_url_passages: set[tuple[str, str]] = set()
    deduped: list[dict[str, Any]] = []

    for rec in records:
        passage = str(rec.get("passage") or "").strip()
        if not passage:
            continue
        c_hash = str(
            rec.get("content_hash") or hashlib.sha256(passage.encode("utf-8")).hexdigest()
        )
        canon_url = str(rec.get("canonical_url") or "")
        url_key = (canon_url, c_hash)
        if c_hash in seen_hashes or (canon_url and url_key in seen_url_passages):
            continue
        seen_hashes.add(c_hash)
        if canon_url:
            seen_url_passages.add(url_key)

        sem_score = float(rec.get("retrieval_score") or 0.0)
        lex_score = _lexical_overlap(query, passage)
        fetch_ok = 1.0 if rec.get("fetch_status", "ok") == "ok" else 0.5
        combined = round((0.65 * sem_score + 0.35 * lex_score) * fetch_ok, 4)
        deduped.append({**rec, "content_hash": c_hash, "rerank_score": combined})

    deduped.sort(key=lambda r: float(r.get("rerank_score", 0.0)), reverse=True)
    return deduped[:max_records]


class ScopedEvidenceRetriever(BaseRetriever):
    """LangChain BaseRetriever querying the investigation-scoped Knowledge MCP server."""

    toolkit: Any
    k: int = 5

    model_config = {"arbitrary_types_allowed": True}

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        import asyncio

        return asyncio.run(self._aget_relevant_documents(query, run_manager=run_manager))

    async def _aget_relevant_documents(
        self,
        query: str,
        *,
        run_manager: Any = None,
    ) -> list[Document]:
        assert isinstance(self.toolkit, ScopedMcpToolkit)
        res = await self.toolkit.call_tool(
            "knowledge", "search_evidence", {"query": query, "k": self.k}
        )
        if res.status not in {ToolStatus.OK, ToolStatus.PARTIAL}:
            return []
        raw_records = list(res.data.get("records", []))
        reranked = deduplicate_and_rerank_evidence(query, raw_records, max_records=self.k)
        docs: list[Document] = []
        for rec in reranked:
            docs.append(
                Document(
                    page_content=str(rec.get("passage") or ""),
                    metadata={
                        "evidence_id": rec.get("evidence_id"),
                        "source_id": rec.get("source_id"),
                        "locator": rec.get("locator"),
                        "origin_group": rec.get("origin_group"),
                        "retrieval_score": rec.get("rerank_score", rec.get("retrieval_score")),
                    },
                )
            )
        return docs
