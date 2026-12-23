"""Research node: query planning, MCP search/fetch/fact-check, and scoped Chroma indexing."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import UUID, uuid4

from sqlalchemy import select

from app.ai.graph.state import GraphRuntimeContext, InvestigationState
from app.ai.rag import deduplicate_and_rerank_evidence
from app.models.entities import Evidence, Investigation, Source
from app.schemas.common import ToolStatus
from app.services.claims import plan_research_queries
from app.services.jobs import append_event


def _parse_optional_dt(raw: Any) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        cleaned = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _derive_origin_group(url: str | None, explicit_group: str | None) -> str:
    if explicit_group:
        return explicit_group[:200]
    if url:
        host = (urlparse(url).hostname or "").lower()
        return host.removeprefix("www.") or "web"
    return "unknown"


async def research_node(
    state: InvestigationState, *, ctx: GraphRuntimeContext
) -> dict[str, Any]:
    """Search, fetch, index into ChromaDB, and retrieve deduplicated scoped evidence."""
    inv_id = state["investigation_id"]
    research_pass = int(state.get("research_pass") or 0) + 1
    claims = list(state.get("claims", []))
    warnings = list(state.get("warnings", []))
    errors = list(state.get("errors", []))
    search_warnings = list(state.get("search_warnings", []))

    with ctx.session_factory() as db:
        inv = db.get(Investigation, UUID(inv_id))
        if inv is not None:
            inv.stage = f"research_pass_{research_pass}"
            inv.version += 1
        append_event(
            db,
            investigation_id=UUID(inv_id),
            stage=f"research_pass_{research_pass}",
            event_type="node_stage",
            safe_message=f"Running evidence research pass {research_pass}.",
        )
        db.commit()

    checkable_claims = [c for c in claims if c.get("checkable", True)]
    if not checkable_claims:
        return {
            "stage": f"research_pass_{research_pass}",
            "research_pass": research_pass,
            "search_completed": True,
            "warnings": warnings,
            "errors": errors,
        }

    # On retry passes (>1), target claims that currently lack supporting/contradicting verdicts
    prior_verdicts = state.get("verdicts", {})
    target_claims = [
        c
        for c in checkable_claims
        if research_pass == 1
        or prior_verdicts.get(c["id"], {}).get("label") == "insufficient_evidence"
    ] or checkable_claims

    try:
        query_plan = await plan_research_queries(claims=target_claims, settings=ctx.settings)
        plan_map = {p.claim_index: p.queries for p in query_plan.plans}
    except Exception as exc:
        plan_map = {
            i: [str(c["normalized_claim"])[:160]] for i, c in enumerate(target_claims)
        }
        warnings.append(f"Query planner fallback used ({type(exc).__name__}).")

    per_claim_queries = dict(state.get("per_claim_queries", {}))
    existing_urls: set[str] = set()
    with ctx.session_factory() as db:
        for src in db.scalars(select(Source).where(Source.investigation_id == UUID(inv_id))).all():
            if src.canonical_url:
                existing_urls.add(src.canonical_url)

    candidate_urls: list[tuple[str, str]] = []
    for idx, c in enumerate(target_claims):
        queries = plan_map.get(idx, [str(c["normalized_claim"])[:160]])[:3]
        if research_pass > 1:
            queries = [f"{q} archive verification"[:160] for q in queries[:2]]
        per_claim_queries[c["id"]] = queries

        for q in queries:
            if ctx.cancel_check and ctx.cancel_check():
                break
            web_res = await ctx.toolkit.call_tool(
                "web_research", "search_web", {"query": q, "limit": 4}
            )
            if web_res.status == ToolStatus.OK:
                for hit in web_res.data.get("hits", []):
                    u = str(hit.get("url") or "").strip()
                    if u and u not in existing_urls and all(u != cu[0] for cu in candidate_urls):
                        candidate_urls.append((u, str(hit.get("title") or "")))
            elif web_res.status == ToolStatus.UNAVAILABLE and web_res.error:
                msg = f"Web search unavailable: {web_res.error.message}"
                if msg not in search_warnings:
                    search_warnings.append(msg)

        # Also query Fact-Check MCP once per claim
        fc_res = await ctx.toolkit.call_tool(
            "fact_check",
            "search_fact_checks",
            {"claim": str(c["normalized_claim"])[:400], "limit": 3},
        )
        if fc_res.status == ToolStatus.OK:
            for rec in fc_res.data.get("records", []):
                summary = str(rec.get("summary") or rec.get("claim_text") or "").strip()
                if not summary:
                    continue
                fc_url = str(rec.get("review_url") or "")
                if fc_url and fc_url not in existing_urls:
                    src_id = uuid4()
                    pub = str(rec.get("publisher") or "Fact-Check")
                    with ctx.session_factory() as db:
                        db.add(
                            Source(
                                id=src_id,
                                investigation_id=UUID(inv_id),
                                title=f"Fact-Check ({pub}): {rec.get('rating', '')}",
                                canonical_url=fc_url,
                                publisher=pub,
                                published_at=_parse_optional_dt(rec.get("published_at")),
                                origin_group=_derive_origin_group(fc_url, pub.lower()),
                                content_hash=hashlib.sha256(summary.encode("utf-8")).hexdigest(),
                                fetch_status="ok",
                                attribution=f"Third-party fact-check rating: {rec.get('rating')}",
                            )
                        )
                        db.commit()
                    existing_urls.add(fc_url)
                    await ctx.toolkit.call_tool(
                        "knowledge",
                        "index_evidence",
                        {
                            "source_id": str(src_id),
                            "text": summary,
                            "title": f"Fact-Check ({pub})",
                            "canonical_url": fc_url,
                            "origin_group": _derive_origin_group(fc_url, pub.lower()),
                        },
                    )
        elif fc_res.status == ToolStatus.UNAVAILABLE and fc_res.error:
            msg = f"Fact-check API unavailable: {fc_res.error.message}"
            if msg not in search_warnings:
                search_warnings.append(msg)

    # Fetch and index top candidate URLs (cap to keep budget predictable)
    for url, fallback_title in candidate_urls[:6]:
        if ctx.cancel_check and ctx.cancel_check():
            break
        art_res = await ctx.toolkit.call_tool("web_research", "fetch_article", {"url": url})
        if art_res.status != ToolStatus.OK or not art_res.data.get("text"):
            if art_res.status in {ToolStatus.UNAVAILABLE, ToolStatus.ERROR} and art_res.error:
                msg = f"Source fetch skipped ({art_res.error.code}): {art_res.error.message}"
                if msg not in search_warnings:
                    search_warnings.append(msg)
            continue

        canonical = str(art_res.data.get("canonical_url") or url)
        if canonical in existing_urls:
            continue
        existing_urls.add(canonical)
        art_text = str(art_res.data["text"])
        origin_grp = _derive_origin_group(canonical, art_res.data.get("origin_group"))
        src_id = uuid4()
        with ctx.session_factory() as db:
            db.add(
                Source(
                    id=src_id,
                    investigation_id=UUID(inv_id),
                    title=str(art_res.data.get("title") or fallback_title or canonical),
                    canonical_url=canonical,
                    publisher=art_res.data.get("publisher"),
                    author=art_res.data.get("author"),
                    published_at=_parse_optional_dt(art_res.data.get("published_at")),
                    origin_group=origin_grp,
                    content_hash=str(
                        art_res.data.get("content_hash")
                        or hashlib.sha256(art_text.encode("utf-8")).hexdigest()
                    ),
                    fetch_status=str(art_res.data.get("fetch_status") or "ok"),
                )
            )
            db.commit()

        idx_res = await ctx.toolkit.call_tool(
            "knowledge",
            "index_evidence",
            {
                "source_id": str(src_id),
                "text": art_text,
                "title": str(art_res.data.get("title") or fallback_title or canonical),
                "canonical_url": canonical,
                "origin_group": origin_grp,
            },
        )
        if idx_res.status != ToolStatus.OK and idx_res.error:
            msg = f"Evidence indexing skipped ({idx_res.error.code}): {idx_res.error.message}"
            if msg not in search_warnings:
                search_warnings.append(msg)

    # Retrieve and rank scoped evidence for all checkable claims via Knowledge MCP
    collected: list[dict[str, Any]] = list(state.get("evidence_records", []))
    source_meta_map: dict[str, dict[str, Any]] = {}
    with ctx.session_factory() as db:
        for src in db.scalars(select(Source).where(Source.investigation_id == UUID(inv_id))).all():
            source_meta_map[str(src.id)] = {
                "title": src.title,
                "canonical_url": src.canonical_url,
                "published_at": src.published_at.isoformat() if src.published_at else None,
                "retrieved_at": src.retrieved_at.isoformat(),
                "origin_group": src.origin_group,
                "fetch_status": src.fetch_status,
            }
        db_ev_hashes = {
            str(ev.id): ev.content_hash
            for ev in db.scalars(
                select(Evidence).where(Evidence.investigation_id == UUID(inv_id))
            ).all()
        }

    for c in checkable_claims:
        search_res = await ctx.toolkit.call_tool(
            "knowledge",
            "search_evidence",
            {"query": str(c["normalized_claim"]), "k": 5},
        )
        if search_res.status == ToolStatus.OK:
            for rec in search_res.data.get("records", []):
                ev_id = str(rec.get("evidence_id") or "")
                s_meta = source_meta_map.get(str(rec.get("source_id") or ""), {})
                collected.append(
                    {
                        **rec,
                        "title": s_meta.get("title", "Retrieved source"),
                        "canonical_url": s_meta.get("canonical_url"),
                        "published_at": s_meta.get("published_at"),
                        "retrieved_at": s_meta.get("retrieved_at"),
                        "origin_group": s_meta.get("origin_group", rec.get("origin_group", "web")),
                        "fetch_status": s_meta.get("fetch_status", "ok"),
                        "content_hash": db_ev_hashes.get(ev_id, ""),
                    }
                )

    combined_query = " ".join(str(c["normalized_claim"]) for c in checkable_claims)
    deduped = deduplicate_and_rerank_evidence(combined_query, collected, max_records=40)
    origin_groups = sorted({str(r.get("origin_group") or "unknown") for r in deduped})

    return {
        "stage": f"research_pass_{research_pass}",
        "research_pass": research_pass,
        "per_claim_queries": per_claim_queries,
        "evidence_records": deduped,
        "source_groups": origin_groups,
        "search_warnings": search_warnings,
        "search_completed": True,
        "warnings": warnings,
        "errors": errors,
        "tool_calls": ctx.toolkit.ctx.tool_calls_used,
    }
