# AGENTS.md — VeriLens AI Coding Agent Guide

## Authoritative Specification
- Read `IMPLEMENTATION_PLAN.md`, `docs/architecture.md`, and `docs/decisions.md` before modifying code (note: `PRD.md` is not present in this checkout; do not invent its contents).
- Follow the phase order in `IMPLEMENTATION_PLAN.md` and do not skip acceptance gates.

## Environment & Commands (Windows PowerShell)
- **Backend Python 3.12 virtualenv:** `backend\.venv\Scripts\python.exe` (managed via `uv` and locked in `backend/requirements.lock`).
- **Backend tests (from `backend/`):** `.venv\Scripts\pytest.exe -q tests`
- **Backend lint & typecheck (from `backend/` so `pyproject.toml` is loaded):**
  - `.venv\Scripts\ruff.exe check .`
  - `.venv\Scripts\mypy.exe app mcp_servers`
- **Frontend commands (from `frontend/`):**
  - `npm ci`
  - `npm run lint`
  - `npm run test`
  - `npm run build`

## Engineering Rules
- Use real `langchain`, `langgraph`, and `mcp` (`FastMCP` + `langchain-mcp-adapters`) protocol calls; never simulate MCP servers or graph execution with plain wrapper functions.
- Enforce owner-scoped authorization at API, repository, database, storage, Chroma, checkpoint, and MCP tool layers.
- Never hard-code secrets, fabricate evidence/citations, or silently fall back from `live` mode to `demo` fixtures.
- Keep `IMPLEMENTATION_PLAN.md` and `docs/decisions.md` updated as phases complete.
