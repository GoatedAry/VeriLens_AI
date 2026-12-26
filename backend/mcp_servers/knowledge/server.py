"""Knowledge and Evidence MCP Server — investigation-scoped Chroma ingestion and retrieval."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse
from uuid import UUID

import chromadb
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app.ai.rag import chunk_text_with_offsets
from app.config import Settings, get_settings
from app.db import get_session_factory
from app.models.entities import Evidence, Investigation, InvestigationJob, Source
from mcp_servers.common.auth import ScopeAuthorizationError, get_verified_scope
from mcp_servers.common.contracts import error_result, ok_result
from mcp_servers.common.runner import (
    build_http_app,
    build_transport_security_settings,
    run_mcp_cli,
)

SERVER_NAME = "knowledge"
INDEX_REVISION = "verilens-chroma-v1"
mcp = FastMCP(
    name=SERVER_NAME,
    stateless_http=True,
    json_response=True,
    transport_security=build_transport_security_settings("mcp-knowledge:8103"),
)


def _get_chroma_client(settings: Settings) -> chromadb.api.ClientAPI:
    if settings.chroma_mode == "http" and settings.chroma_endpoint:
        raw_ep = settings.chroma_endpoint
        parsed = urlparse(raw_ep if "://" in raw_ep else f"http://{raw_ep}")
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if parsed.scheme == "https" else 8000)
        return chromadb.HttpClient(host=host, port=port, ssl=(parsed.scheme == "https"))
    chroma_dir = Path(settings.local_chroma_dir).resolve()
    chroma_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(chroma_dir))


def _collection_name(investigation_id: str) -> str:
    clean = investigation_id.replace("-", "")
    return f"inv_{clean}"


def _deterministic_embed(text: str, dims: int = 64) -> list[float]:
    """Deterministic unit-norm hash embedding fallback when no local HF cache is loaded."""
    vec = [0.0] * dims
    for token in text.lower().split():
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], "big") % dims
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = sum(v * v for v in vec) ** 0.5
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


def _embed_texts(texts: list[str], settings: Settings) -> tuple[list[list[float]], str]:
    """Embed texts using configured SentenceTransformer; forbid hash fallback in live/prod."""
    try:
        from app.ai.ml.embeddings import embed_passages

        vectors, rev = embed_passages(texts, settings)
        return vectors, rev
    except ImportError:
        if settings.app_mode == "live" or settings.app_env == "production":
            raise
        return [_deterministic_embed(t) for t in texts], f"{INDEX_REVISION}:lexical-hash-64"


@mcp.tool()
async def index_evidence(
    source_id: str,
    text: str,
    title: str = "",
    canonical_url: str | None = None,
    origin_group: str = "unknown",
) -> dict[str, Any]:
    """Chunk, store in PostgreSQL, and index passages in investigation-scoped ChromaDB."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="index_evidence", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    clean_text = text.strip()
    if not clean_text:
        return error_result(
            code="empty_text",
            message="Cannot index empty evidence text.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        inv_uuid = UUID(scope.investigation_id)
        src_uuid = UUID(source_id)
    except ValueError:
        return error_result(
            code="invalid_uuid",
            message="Invalid investigation_id or source_id.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    factory = get_session_factory(settings)
    chunk_items = chunk_text_with_offsets(clean_text, chunk_size=900, chunk_overlap=135)
    chunks = [c.text for c in chunk_items]

    created_records: list[dict[str, Any]] = []
    with factory() as db:
        inv = db.scalar(
            select(Investigation).where(
                Investigation.id == inv_uuid,
                Investigation.owner_id == scope.actor_id,
            )
        )
        if inv is None:
            return error_result(
                code="forbidden_investigation",
                message="Investigation not found in caller scope.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        job = db.scalar(
            select(InvestigationJob).where(InvestigationJob.investigation_id == inv_uuid)
        )
        if job is not None and job.cancel_requested:
            return error_result(
                code="investigation_canceled",
                message="Investigation was canceled; refusing to index new evidence.",
                trace_id=scope.trace_id,
                started_at=started,
            )

        src = db.scalar(
            select(Source).where(
                Source.id == src_uuid,
                Source.investigation_id == inv_uuid,
            )
        )
        if src is None:
            src = Source(
                id=src_uuid,
                investigation_id=inv_uuid,
                title=title or canonical_url or "Retrieved source",
                canonical_url=canonical_url,
                origin_group=origin_group,
                content_hash=hashlib.sha256(clean_text.encode("utf-8")).hexdigest(),
                fetch_status="ok",
            )
            db.add(src)
            db.flush()

        vectors, emb_rev = _embed_texts(chunks, settings)
        emb_dim = len(vectors[0]) if vectors else 0
        # Re-check investigation existence and cancellation immediately before Chroma upsert.
        still_active_inv = db.scalar(
            select(Investigation)
            .where(
                Investigation.id == inv_uuid,
                Investigation.owner_id == scope.actor_id,
            )
            .with_for_update()
        )
        # Query cancel_requested directly so SQLAlchemy cannot serve a stale pre-embed entity.
        still_cancel_requested = db.scalar(
            select(InvestigationJob.cancel_requested).where(
                InvestigationJob.investigation_id == inv_uuid
            )
        )
        if still_active_inv is None or bool(still_cancel_requested):
            db.rollback()
            return error_result(
                code="investigation_canceled",
                message="Investigation deleted or canceled prior to vector indexing.",
                trace_id=scope.trace_id,
                started_at=started,
            )

        chroma = _get_chroma_client(settings)
        col_name = _collection_name(scope.investigation_id)
        collection = chroma.get_or_create_collection(
            name=col_name,
            metadata={
                "hnsw:space": "cosine",
                "index_revision": emb_rev,
                "embedding_dim": emb_dim,
            },
        )
        col_meta = collection.metadata or {}
        existing_rev = col_meta.get("index_revision")
        existing_dim = col_meta.get("embedding_dim")
        if collection.count() > 0 and (
            (existing_rev and existing_rev != emb_rev)
            or (existing_dim is not None and int(existing_dim) != emb_dim)
        ):
            return error_result(
                code="index_revision_mismatch",
                message=(
                    f"Existing collection uses index_revision='{existing_rev}' "
                    f"(dim={existing_dim}), incompatible with '{emb_rev}' (dim={emb_dim})."
                ),
                trace_id=scope.trace_id,
                started_at=started,
            )

        ids: list[str] = []
        metadatas: list[dict[str, Any]] = []
        for idx, item in enumerate(chunk_items):
            chunk = item.text
            locator = item.locator
            c_hash = item.content_hash

            ev = Evidence(
                investigation_id=inv_uuid,
                source_id=src.id,
                passage=chunk,
                locator=locator,
                content_hash=c_hash,
                retrieval_score=0.0,
                quality_signals={"origin_group": src.origin_group, "index_revision": emb_rev},
                embedding_ref=f"{_collection_name(scope.investigation_id)}:{idx}",
            )
            db.add(ev)
            db.flush()
            ev.embedding_ref = str(ev.id)
            ids.append(str(ev.id))
            metadatas.append(
                {
                    "owner_id": scope.actor_id,
                    "investigation_id": scope.investigation_id,
                    "source_id": str(src.id),
                    "locator": locator,
                    "origin_group": src.origin_group,
                    "index_revision": emb_rev,
                }
            )
            created_records.append(
                {"evidence_id": str(ev.id), "locator": locator, "content_hash": c_hash}
            )

        collection.upsert(ids=ids, embeddings=vectors, documents=chunks, metadatas=metadatas)  # type: ignore[arg-type]
        db.commit()

    return ok_result(
        data={
            "indexed_ids": [r["evidence_id"] for r in created_records],
            "chunks": created_records,
            "index_revision": emb_rev,
        },
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def search_evidence(query: str, k: int = 5) -> dict[str, Any]:
    """Retrieve ranked evidence passages strictly from the caller's investigation scope."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="search_evidence", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    if not query.strip():
        return error_result(
            code="invalid_query",
            message="query must not be empty.",
            trace_id=scope.trace_id,
            started_at=started,
        )
    if not (1 <= k <= 10):
        return error_result(
            code="invalid_k",
            message="k must be between 1 and 10.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    chroma = _get_chroma_client(settings)
    col_name = _collection_name(scope.investigation_id)
    try:
        collection = chroma.get_collection(name=col_name)
    except Exception:
        return ok_result(
            data={"records": [], "index_revision": INDEX_REVISION},
            trace_id=scope.trace_id,
            started_at=started,
        )

    count = collection.count()
    if count == 0:
        return ok_result(
            data={"records": [], "index_revision": INDEX_REVISION},
            trace_id=scope.trace_id,
            started_at=started,
        )

    q_vecs, emb_rev = _embed_texts([query.strip()], settings)
    q_dim = len(q_vecs[0]) if q_vecs else 0
    col_meta = collection.metadata or {}
    existing_rev = col_meta.get("index_revision")
    existing_dim = col_meta.get("embedding_dim")
    if (existing_rev and existing_rev != emb_rev) or (
        existing_dim is not None and int(existing_dim) != q_dim
    ):
        return error_result(
            code="index_revision_mismatch",
            message=(
                f"Vector index revision mismatch: indexed='{existing_rev}' (dim={existing_dim}), "
                f"query='{emb_rev}' (dim={q_dim}). Rebuild derived index before querying."
            ),
            trace_id=scope.trace_id,
            started_at=started,
        )
    where_filter = cast(
        Any,
        {
            "$and": [
                {"owner_id": {"$eq": scope.actor_id}},
                {"investigation_id": {"$eq": scope.investigation_id}},
            ]
        },
    )
    res = collection.query(
        query_embeddings=q_vecs,  # type: ignore[arg-type]
        n_results=min(k, count),
        where=where_filter,
    )
    ids = (res.get("ids") or [[]])[0]
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]

    records: list[dict[str, Any]] = []
    for idx, ev_id in enumerate(ids):
        dist = float(dists[idx]) if idx < len(dists) else 1.0
        score = round(max(0.0, 1.0 - dist), 4)
        meta = metas[idx] if idx < len(metas) else {}
        records.append(
            {
                "evidence_id": ev_id,
                "investigation_id": scope.investigation_id,
                "source_id": meta.get("source_id"),
                "passage": docs[idx] if idx < len(docs) else "",
                "locator": meta.get("locator", ""),
                "origin_group": meta.get("origin_group", "unknown"),
                "retrieval_score": score,
            }
        )

    return ok_result(
        data={"records": records, "index_revision": emb_rev},
        sources=records,
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def retrieve_document(document_id: str) -> dict[str, Any]:
    """Retrieve an evidence or source document strictly within caller's investigation scope."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="retrieve_document", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        doc_uuid = UUID(document_id)
        inv_uuid = UUID(scope.investigation_id)
    except ValueError:
        return error_result(
            code="invalid_uuid",
            message="Invalid document_id UUID.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    factory = get_session_factory(settings)
    with factory() as db:
        ev = db.scalar(
            select(Evidence)
            .join(Investigation, Investigation.id == Evidence.investigation_id)
            .where(
                Evidence.id == doc_uuid,
                Evidence.investigation_id == inv_uuid,
                Investigation.owner_id == scope.actor_id,
            )
        )
        if ev is None:
            return error_result(
                code="document_not_found",
                message="Document not found in current investigation scope.",
                trace_id=scope.trace_id,
                started_at=started,
            )
        return ok_result(
            data={
                "evidence_id": str(ev.id),
                "source_id": str(ev.source_id),
                "passage": ev.passage,
                "locator": ev.locator,
                "content_hash": ev.content_hash,
                "quality_signals": ev.quality_signals,
            },
            trace_id=scope.trace_id,
            started_at=started,
        )


@mcp.tool()
async def find_similar_evidence(text: str, k: int = 5) -> dict[str, Any]:
    """Find candidate similar evidence passages inside the current investigation scope."""
    res: dict[str, Any] = await search_evidence(query=text, k=k)
    return res


@mcp.tool()
async def get_evidence_metadata(document_id: str) -> dict[str, Any]:
    """Return source and indexing metadata for a scoped evidence document."""
    started = time.perf_counter()
    res: dict[str, Any] = await retrieve_document(document_id=document_id)
    if res["status"] != "ok":
        return res
    d = res["data"]
    return ok_result(
        data={
            "evidence_id": d["evidence_id"],
            "source_id": d["source_id"],
            "locator": d["locator"],
            "content_hash": d["content_hash"],
            "quality_signals": d["quality_signals"],
        },
        trace_id=res["trace_id"],
        started_at=started,
    )


def create_app() -> Any:
    return build_http_app(mcp, server_name=SERVER_NAME)


if __name__ == "__main__":
    run_mcp_cli(mcp, server_name=SERVER_NAME, default_port=8103)
