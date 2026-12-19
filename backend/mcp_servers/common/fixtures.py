"""Controlled deterministic fixture data for explicit demo mode and MCP tests."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FixtureArticle:
    url: str
    title: str
    publisher: str
    author: str | None
    published_at: str | None
    origin_group: str
    text: str


FIXTURE_ARTICLES: dict[str, FixtureArticle] = {
    "https://demo.verilens.local/articles/transit-fare-2026": FixtureArticle(
        url="https://demo.verilens.local/articles/transit-fare-2026",
        title="Metro Transit Board Approves Youth Pass Extension, Keeps Standard Fares",
        publisher="Metro Civic Record (Demo Fixture)",
        author="Demo Civic Desk",
        published_at="2026-03-10T14:30:00Z",
        origin_group="metro-civic-record",
        text=(
            "At its March 10, 2026 public meeting, the Metro Transit Board voted 7-2 to extend "
            "free bus passes for students aged 18 and under through December 2026. "
            "Board Chair Elena Vance confirmed that standard adult bus fares remain $2.25 "
            "and that no citywide free-fare policy has been adopted for general riders. "
            "Budget projections released alongside the resolution note that universal fare "
            "elimination would require an additional $48 million in annual municipal funding."
        ),
    ),
    "https://demo.verilens.local/articles/solar-microgrid-pilot": FixtureArticle(
        url="https://demo.verilens.local/articles/solar-microgrid-pilot",
        title="Harbor District Launches 12 MW Municipal Solar Microgrid Pilot",
        publisher="Regional Energy Monitor (Demo Fixture)",
        author="Demo Energy Reporter",
        published_at="2026-04-02T09:00:00Z",
        origin_group="regional-energy-monitor",
        text=(
            "The Harbor District Utilities Authority commissioned a 12-megawatt solar microgrid "
            "pilot serving three public hospitals on April 2, 2026. Engineering logs show the "
            "battery array provides up to 6 hours of backup power during grid outages. "
            "Official filings confirm the project cost $18.4 million funded through a state "
            "resilience grant."
        ),
    ),
    "https://demo.verilens.local/articles/harbor-grant-audit": FixtureArticle(
        url="https://demo.verilens.local/articles/harbor-grant-audit",
        title="State Resilience Grant Disbursement Summary Q2 2026",
        publisher="State Comptroller Bulletin (Demo Fixture)",
        author=None,
        published_at="2026-04-15T12:00:00Z",
        origin_group="state-comptroller",
        text=(
            "Audit bulletin 2026-14 verifies that Harbor District Utilities Authority received "
            "$18.4 million for a 12 MW hospital microgrid installation completed in April 2026."
        ),
    ),
    "https://demo.verilens.local/articles/flood-photo-context": FixtureArticle(
        url="https://demo.verilens.local/articles/flood-photo-context",
        title="Archive Clarification: 2019 Riverfront Flood Photo Resurfaces Online",
        publisher="Civic Archive Wire (Demo Fixture)",
        author="Demo Archive Team",
        published_at="2026-05-01T10:15:00Z",
        origin_group="civic-archive-wire",
        text=(
            "A widely shared photograph showing submerged vehicles near Oak Street Station was "
            "originally captured during the October 2019 storm, not during last week's rainfall. "
            "Municipal emergency logs confirm Oak Street underpass remained open and dry "
            "throughout the May 2026 rain event."
        ),
    ),
}

FIXTURE_FACT_CHECKS: list[dict[str, Any]] = [
    {
        "record_id": "fc-demo-001",
        "claim_text": "Metro city bus network becomes completely free for all riders next month.",
        "publisher": "Demo Fact-Check Desk",
        "review_url": "https://demo.verilens.local/factchecks/fc-demo-001",
        "rating": "False",
        "published_at": "2026-03-12T16:00:00Z",
        "summary": (
            "The March 10, 2026 transit resolution extended free passes only for students "
            "aged 18 and under; standard adult fares remain $2.25."
        ),
    },
    {
        "record_id": "fc-demo-002",
        "claim_text": "Oak Street Station flooded in May 2026 as shown in viral street photo.",
        "publisher": "Demo Fact-Check Desk",
        "review_url": "https://demo.verilens.local/factchecks/fc-demo-002",
        "rating": "Misleading Context",
        "published_at": "2026-05-02T11:00:00Z",
        "summary": "The photograph dates from October 2019 rather than May 2026.",
    },
]

# Optional authorized perceptual-hash reference corpus for demo image forensics
FIXTURE_IMAGE_HASH_CORPUS: list[dict[str, Any]] = [
    {
        "reference_id": "demo-ref-flood-2019",
        "title": "Oak Street Flood Archive Photo (2019)",
        "phash": "8f373c2d4a5b6c1e",
        "source_url": "https://demo.verilens.local/articles/flood-photo-context",
        "provenance": "Controlled demo archive corpus",
    }
]


def search_fixture_articles(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Rank controlled fixture articles by token overlap with the query."""
    tokens = {tok.lower().strip(".,?!\"'") for tok in query.split() if len(tok) > 2}
    scored: list[tuple[int, FixtureArticle]] = []
    for article in FIXTURE_ARTICLES.values():
        haystack = f"{article.title} {article.text}".lower()
        score = sum(1 for tok in tokens if tok in haystack)
        if score > 0:
            scored.append((score, article))
    scored.sort(key=lambda item: item[0], reverse=True)
    hits: list[dict[str, Any]] = []
    for _, art in scored[:limit]:
        hits.append(
            {
                "title": art.title,
                "url": art.url,
                "snippet": art.text[:220],
                "published_at": art.published_at,
                "provider": "demo_fixture",
                "content_hash": hashlib.sha256(art.text.encode("utf-8")).hexdigest(),
            }
        )
    return hits
