# VeriLens AI

AI-powered misinformation investigation and digital evidence verification platform built with FastAPI, React + TypeScript, PostgreSQL, LangChain, LangGraph, five independent FastMCP servers, ChromaDB, DeBERTa MNLI, and EasyOCR.

## Repository Structure
- `backend/` — FastAPI REST API, SQLAlchemy + Alembic migrations, durable PostgreSQL job worker, LangChain RAG, LangGraph 6-node stateful workflow, ML adapters, and tests.
- `backend/mcp_servers/` — Five independently launchable FastMCP servers (`web_research`, `fact_check`, `knowledge`, `image_forensics`, `investigations`).
- `frontend/` — React + TypeScript + Vite + Tailwind CSS investigation workspace.
- `evaluation/` — Held-out evaluation scripts and benchmark dataset (`evaluate_claims.py`, `evaluate_retrieval.py`, `evaluate_nli.py`, `evaluate_verdicts.py`, `evaluate_images.py`).
- `docs/` — Architecture, API, demo, evaluation, security, and ADR documentation.

## Setup & Commands (Windows PowerShell)
1. **Backend tests, lint, and type-check:**
   ```powershell
   backend\.venv\Scripts\pytest.exe -q backend\tests
   backend\.venv\Scripts\ruff.exe check backend
   backend\.venv\Scripts\mypy.exe backend\app backend\mcp_servers
   ```
2. **Frontend install, lint, test, and build:**
   ```powershell
   cd frontend
   npm ci
   npm run lint
   npm run test
   npm run build
   ```
3. **Docker Compose (Linux / Docker Desktop hosts):**
   ```bash
   docker compose up --build
   ```

## Rollout, Rollback & Known Limitations
- **Rollout:** Run `alembic upgrade head` before starting updated API/worker/MCP containers. Keep MCP servers strictly on internal private networks.
- **Rollback:** Roll back image tags and execute `alembic downgrade -1` only if a schema migration must be reverted; rebuild derived Chroma collections from PostgreSQL if embedding models change.
- **Limitations:**
  - `APP_MODE=demo` uses explicit fixture providers and displays a `DEMO — fixture data` banner/watermark; `APP_MODE=live` requires external Supabase, Groq, Tavily, and optional Fact-Check API keys (with Tavily `extract` fallback when direct article fetches are blocked or JS-rendered).
  - Synthetic-image classification (`ENABLE_IMAGE_CLASSIFIER=true`, `umm-maybe/AI-image-detector`) provides a probabilistic score; full held-out GenImage calibration is still pending.
  - Perceptual-hash image matching queries only the authorized local index, never the public web.
