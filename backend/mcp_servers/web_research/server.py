"""Web Research MCP Server — read-only search and SSRF-safe article extraction."""

from __future__ import annotations

import asyncio
import hashlib
import io
import multiprocessing
import time
from datetime import UTC, datetime
from multiprocessing.connection import Connection
from typing import Any

import trafilatura
from bs4 import BeautifulSoup
from mcp.server.fastmcp import FastMCP
from tavily import TavilyClient

from app.config import get_settings
from app.services.url_safety import (
    FetchLimitError,
    UnsafeUrlError,
    assert_safe_public_url,
    safe_fetch_public_url,
)
from mcp_servers.common.auth import ScopeAuthorizationError, get_verified_scope
from mcp_servers.common.contracts import error_result, ok_result, unavailable_result
from mcp_servers.common.fixtures import FIXTURE_ARTICLES, search_fixture_articles
from mcp_servers.common.runner import build_http_app, run_mcp_cli

SERVER_NAME = "web_research"
mcp = FastMCP(name=SERVER_NAME, stateless_http=True, json_response=True)


def _extract_html_article(html: str, final_url: str) -> dict[str, Any]:
    """Extract clean article text and metadata without executing JS or rendering HTML."""
    extracted = trafilatura.extract(
        html,
        url=final_url,
        include_comments=False,
        include_tables=True,
        output_format="txt",
    )
    soup = BeautifulSoup(html, "lxml")
    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()

    canonical_url = final_url
    canon_tag = soup.find("link", rel=lambda v: v and "canonical" in v)
    if canon_tag and canon_tag.get("href"):
        candidate = str(canon_tag["href"]).strip()
        try:
            canonical_url = assert_safe_public_url(candidate)
        except UnsafeUrlError:
            canonical_url = final_url

    author: str | None = None
    author_meta = soup.find("meta", attrs={"name": "author"})
    if author_meta and author_meta.get("content"):
        author = str(author_meta["content"]).strip()[:200]

    published_at: str | None = None
    for attr_name, attr_val in (
        ("property", "article:published_time"),
        ("name", "pubdate"),
        ("name", "date"),
    ):
        tag = soup.find("meta", attrs={attr_name: attr_val})
        if tag and tag.get("content"):
            published_at = str(tag["content"]).strip()[:64]
            break

    text = (extracted or "").strip()
    if not text and soup.body:
        text = " ".join(soup.body.get_text(" ", strip=True).split())[:8000]

    return {
        "title": title or canonical_url,
        "text": text,
        "canonical_url": canonical_url,
        "author": author,
        "published_at": published_at,
        "retrieved_at": datetime.now(UTC).isoformat(),
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "fetch_status": "ok" if text else "empty",
    }


MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_PDF_TEXT_CHARS = 200_000
PDF_EXTRACT_TIMEOUT_SECONDS = 60.0
_PDF_EXTRACT_SEMAPHORE = asyncio.Semaphore(2)


def _extract_pdf_article(
    raw_bytes: bytes,
    final_url: str,
    *,
    max_bytes: int = MAX_PDF_BYTES,
    max_pages: int = MAX_PDF_PAGES,
    max_text_chars: int = MAX_PDF_TEXT_CHARS,
) -> dict[str, Any]:
    """Extract clean text and metadata from a bounded, unencrypted PDF payload."""
    text_parts: list[str] = []
    title = final_url
    total_chars = 0
    if raw_bytes and len(raw_bytes) <= max_bytes and raw_bytes.lstrip().startswith(b"%PDF-"):
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
            if not reader.is_encrypted:
                if reader.metadata and reader.metadata.title:
                    title = str(reader.metadata.title).strip()[:300] or final_url
                for page in reader.pages[:max_pages]:
                    extracted = (page.extract_text() or "").strip()
                    if extracted:
                        remaining = max_text_chars - total_chars
                        if remaining <= 0:
                            break
                        snippet = extracted[:remaining]
                        text_parts.append(snippet)
                        total_chars += len(snippet)
                        if total_chars >= max_text_chars:
                            break
        except Exception:
            text_parts = []

    text = "\n\n".join(text_parts).strip()[:max_text_chars]
    return {
        "title": title,
        "text": text,
        "canonical_url": final_url,
        "author": None,
        "published_at": None,
        "retrieved_at": datetime.now(UTC).isoformat(),
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "fetch_status": "ok" if text else "empty",
    }


def _pdf_extract_worker(
    raw_bytes: bytes,
    final_url: str,
    conn: Connection,
    max_bytes: int = MAX_PDF_BYTES,
    max_pages: int = MAX_PDF_PAGES,
    max_text_chars: int = MAX_PDF_TEXT_CHARS,
) -> None:
    """Child-process entrypoint so PDF parsing can be hard-killed on timeout."""
    try:
        conn.send(
            _extract_pdf_article(
                raw_bytes,
                final_url,
                max_bytes=max_bytes,
                max_pages=max_pages,
                max_text_chars=max_text_chars,
            )
        )
    finally:
        conn.close()


def _extract_pdf_bounded_process(
    raw_bytes: bytes,
    final_url: str,
    *,
    timeout_seconds: float = PDF_EXTRACT_TIMEOUT_SECONDS,
    max_bytes: int = MAX_PDF_BYTES,
    max_pages: int = MAX_PDF_PAGES,
    max_text_chars: int = MAX_PDF_TEXT_CHARS,
    worker_fn: Any = _pdf_extract_worker,
) -> dict[str, Any]:
    """Run PDF extraction in an isolated subprocess and kill it if timeout expires."""
    ctx = multiprocessing.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=worker_fn,
        args=(raw_bytes, final_url, child_conn, max_bytes, max_pages, max_text_chars),
        daemon=True,
    )
    proc.start()
    child_conn.close()
    try:
        proc.join(timeout=timeout_seconds)
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=2.0)
            raise TimeoutError("PDF text extraction exceeded timeout.")
        if parent_conn.poll():
            result = parent_conn.recv()
            if isinstance(result, dict):
                return result
        return _extract_pdf_article(b"", final_url)
    finally:
        parent_conn.close()


def _tavily_extract_fallback(safe_url: str, tavily_api_key: str) -> dict[str, Any] | None:
    """Fallback to Tavily extract for JS-rendered or bot-protected public pages."""
    if not tavily_api_key:
        return None
    try:
        client = TavilyClient(api_key=tavily_api_key)
        resp = client.extract(urls=[safe_url], format="text")
        results = resp.get("results", []) if isinstance(resp, dict) else []
        for item in results:
            raw_text = str(item.get("raw_content") or item.get("content") or "").strip()
            if raw_text:
                final_url = str(item.get("url") or safe_url)
                return {
                    "title": str(item.get("title") or final_url),
                    "text": raw_text,
                    "canonical_url": final_url,
                    "author": None,
                    "published_at": None,
                    "retrieved_at": datetime.now(UTC).isoformat(),
                    "content_hash": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
                    "fetch_status": "ok",
                }
    except Exception:
        return None
    return None


@mcp.tool()
async def search_web(
    query: str,
    limit: int = 5,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Search public web sources for factual leads (read-only)."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="search_web", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    clean_query = query.strip()
    if not clean_query or len(clean_query) > 400:
        return error_result(
            code="invalid_query",
            message="Query must be between 1 and 400 characters.",
            trace_id=scope.trace_id,
            started_at=started,
        )
    if not (1 <= limit <= 10):
        return error_result(
            code="invalid_limit",
            message="limit must be between 1 and 10.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    if scope.mode == "demo":
        hits = search_fixture_articles(clean_query, limit=limit)
        return ok_result(
            data={"query": clean_query, "hits": hits, "provider": "demo_fixture"},
            sources=hits,
            warnings=["DEMO — fixture search results; search snippets are leads, not proof."],
            trace_id=scope.trace_id,
            started_at=started,
        )

    if not settings.tavily_api_key:
        return unavailable_result(
            code="missing_search_provider_key",
            message="Live search requires TAVILY_API_KEY configuration.",
            trace_id=scope.trace_id,
            started_at=started,
        )

    try:
        client = TavilyClient(api_key=settings.tavily_api_key)
        resp = client.search(query=clean_query, max_results=limit, search_depth="basic")
        raw_results = resp.get("results", []) if isinstance(resp, dict) else []
        hits = []
        for item in raw_results[:limit]:
            hits.append(
                {
                    "title": str(item.get("title") or ""),
                    "url": str(item.get("url") or ""),
                    "snippet": str(item.get("content") or "")[:400],
                    "published_at": item.get("published_date"),
                    "provider": settings.search_provider,
                }
            )
        return ok_result(
            data={"query": clean_query, "hits": hits, "provider": settings.search_provider},
            sources=hits,
            warnings=["Search snippets are leads; fetch full pages before citing."],
            trace_id=scope.trace_id,
            started_at=started,
        )
    except Exception as exc:
        return unavailable_result(
            code="search_provider_error",
            message=f"Search provider failed: {type(exc).__name__}",
            retryable=True,
            trace_id=scope.trace_id,
            started_at=started,
        )


@mcp.tool()
async def fetch_article(url: str) -> dict[str, Any]:
    """Fetch a public article URL safely (SSRF-checked) and extract clean text."""
    started = time.perf_counter()
    settings = get_settings()
    try:
        scope = get_verified_scope(
            expected_server=SERVER_NAME, tool_name="fetch_article", settings=settings
        )
    except ScopeAuthorizationError as exc:
        return error_result(code="forbidden_scope", message=str(exc), started_at=started)

    try:
        safe_url = assert_safe_public_url(url, allow_demo_local=(scope.mode == "demo"))
    except UnsafeUrlError as exc:
        return error_result(
            code="unsafe_url",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )

    if scope.mode == "demo" and safe_url in FIXTURE_ARTICLES:
        art = FIXTURE_ARTICLES[safe_url]
        data = {
            "title": art.title,
            "text": art.text,
            "canonical_url": art.url,
            "publisher": art.publisher,
            "author": art.author,
            "published_at": art.published_at,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "origin_group": art.origin_group,
            "content_hash": hashlib.sha256(art.text.encode("utf-8")).hexdigest(),
            "fetch_status": "ok",
        }
        return ok_result(
            data=data,
            sources=[{"canonical_url": art.url, "title": art.title}],
            warnings=["DEMO — fixture article content."],
            trace_id=scope.trace_id,
            started_at=started,
        )

    fallback_err: dict[str, Any] | None = None
    try:
        fetched = await safe_fetch_public_url(safe_url, pdf_max_bytes=settings.pdf_max_bytes)
    except UnsafeUrlError as exc:
        return error_result(
            code="unsafe_url",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )
    except FetchLimitError as exc:
        fallback_err = error_result(
            code="fetch_limit_exceeded",
            message=str(exc),
            trace_id=scope.trace_id,
            started_at=started,
        )
        fetched = None
    except Exception as exc:
        fallback_err = unavailable_result(
            code="fetch_failed",
            message=f"Unable to fetch URL safely: {type(exc).__name__}",
            retryable=True,
            trace_id=scope.trace_id,
            started_at=started,
        )
        fetched = None

    if fetched is not None and fetched.status_code >= 400:
        fallback_err = unavailable_result(
            code=f"http_{fetched.status_code}",
            message=f"Target URL returned HTTP {fetched.status_code}.",
            retryable=fetched.status_code >= 500,
            trace_id=scope.trace_id,
            started_at=started,
        )
        fetched = None

    if fetched is not None:
        if fetched.content_type == "application/pdf":
            try:
                async with _PDF_EXTRACT_SEMAPHORE:
                    article_data = await asyncio.to_thread(
                        _extract_pdf_bounded_process,
                        fetched.raw_bytes,
                        fetched.final_url,
                        timeout_seconds=settings.pdf_extract_timeout_seconds,
                        max_bytes=settings.pdf_max_bytes,
                        max_pages=settings.pdf_max_pages,
                        max_text_chars=settings.pdf_max_text_chars,
                    )
            except TimeoutError:
                return unavailable_result(
                    code="pdf_extract_timeout",
                    message="PDF text extraction exceeded timeout.",
                    retryable=False,
                    trace_id=scope.trace_id,
                    started_at=started,
                )
            if article_data["text"]:
                warnings = (
                    [f"PDF body truncated at {settings.pdf_max_bytes} byte limit."]
                    if fetched.truncated
                    else []
                )
                return ok_result(
                    data=article_data,
                    sources=[
                        {
                            "canonical_url": article_data["canonical_url"],
                            "title": article_data["title"],
                        }
                    ],
                    warnings=warnings,
                    trace_id=scope.trace_id,
                    started_at=started,
                )
        else:
            article_data = _extract_html_article(fetched.text, fetched.final_url)
            if article_data["text"]:
                warnings = ["Response body truncated at 2 MB limit."] if fetched.truncated else []
                return ok_result(
                    data=article_data,
                    sources=[
                        {
                            "canonical_url": article_data["canonical_url"],
                            "title": article_data["title"],
                        }
                    ],
                    warnings=warnings,
                    trace_id=scope.trace_id,
                    started_at=started,
                )

    if scope.mode != "demo" and settings.tavily_api_key:
        tavily_data = _tavily_extract_fallback(safe_url, settings.tavily_api_key)
        if tavily_data is not None:
            return ok_result(
                data=tavily_data,
                sources=[
                    {
                        "canonical_url": tavily_data["canonical_url"],
                        "title": tavily_data["title"],
                    }
                ],
                warnings=["Fetched via Tavily extract fallback after direct fetch limitation."],
                trace_id=scope.trace_id,
                started_at=started,
            )

    if fallback_err is not None:
        return fallback_err

    # Direct fetch succeeded with HTTP < 400 but extracted empty text and no fallback applied.
    assert fetched is not None
    empty_data = (
        article_data
        if fetched.content_type == "application/pdf"
        else _extract_html_article(fetched.text, fetched.final_url)
    )
    return ok_result(
        data=empty_data,
        sources=[{"canonical_url": empty_data["canonical_url"], "title": empty_data["title"]}],
        warnings=[],
        trace_id=scope.trace_id,
        started_at=started,
    )


@mcp.tool()
async def extract_article_metadata(url: str) -> dict[str, Any]:
    """Extract safe article metadata and provenance from a public URL."""
    res: dict[str, Any] = await fetch_article(url)
    if res["status"] != "ok":
        return res
    data = res["data"]
    return ok_result(
        data={
            "title": data.get("title"),
            "canonical_url": data.get("canonical_url"),
            "publisher": data.get("publisher"),
            "author": data.get("author"),
            "published_at": data.get("published_at"),
            "retrieved_at": data.get("retrieved_at"),
            "content_hash": data.get("content_hash"),
        },
        sources=res["sources"],
        warnings=res["warnings"],
        trace_id=res["trace_id"],
    )


def create_app() -> Any:
    return build_http_app(mcp, server_name=SERVER_NAME)


if __name__ == "__main__":
    run_mcp_cli(mcp, server_name=SERVER_NAME, default_port=8101)
