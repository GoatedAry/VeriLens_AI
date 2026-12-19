"""Phase 0 environment and dependency smoke tests."""

from __future__ import annotations

import importlib


def test_core_dependencies_importable() -> None:
    """Verify locked Phase 0 dependencies import cleanly on Python 3.12."""
    modules = [
        "fastapi",
        "pydantic",
        "sqlalchemy",
        "alembic",
        "psycopg",
        "pgserver",
        "langchain",
        "langchain_core",
        "langchain_groq",
        "langchain_mcp_adapters",
        "langgraph",
        "langgraph.checkpoint.postgres",
        "mcp.server.fastmcp",
        "chromadb",
        "sentence_transformers",
        "transformers",
        "torch",
        "PIL",
        "imagehash",
        "easyocr",
        "trafilatura",
        "reportlab",
        "jwt",
    ]
    for mod in modules:
        loaded = importlib.import_module(mod)
        assert loaded is not None
