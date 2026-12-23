# VeriLens AI — Architecture

## Overview
VeriLens AI separates public API serving, durable background execution, and tool execution across independent protocol boundaries:

1. **Frontend (`frontend/`)**: React + TypeScript + Vite + Tailwind CSS SPA communicating solely with FastAPI `/api/v1` via bearer JWT authentication. Never touches MCP servers, database credentials, or LLM keys.
2. **Public API (`backend/app/main.py`, `api/v1/`)**: FastAPI service handling JWT validation, upload validation, rate limiting, owner-scoped queries, report export (`HTML`/`PDF`), and PostgreSQL job creation.
3. **Durable Worker (`backend/app/worker.py`)**: Claims jobs atomically using PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`, maintains lease heartbeats, recovers expired leases, and runs the compiled LangGraph `StateGraph`.
4. **LangGraph Workflow (`backend/app/ai/graph/`) — 7 nodes:**
   - Nodes: `planner`, `claim_extraction`, `human_review`, `research`, `analysis`, `verifier`, `report`.
   - Core flow: `START -> planner -> claim_extraction -> research -> analysis -> verifier -> report -> END`.
   - Conditional routes: `planner -> report` (empty/abort), `claim_extraction -> human_review | report`, `human_review -> claim_extraction | report` (persistent `interrupt()` / `Command(resume=...)`), `verifier -> research` (bounded `max_additional_research = 2`) or `verifier -> human_review | report`.
   - Checkpointed at node boundaries using `AsyncPostgresSaver`.
5. **Five Independent MCP Servers (`backend/mcp_servers/`)**:
   - `web_research` (8101): read-only search & SSRF-safe public article fetching.
   - `fact_check` (8102): read-only Google Fact Check Tools / fixture search & scoped record retrieval.
   - `knowledge` (8103): ChromaDB ingestion & investigation-scoped retrieval.
   - `image_forensics` (8104): safe EXIF metadata, EasyOCR text extraction, authorized perceptual-hash matching, gated synthetic-image classifier (`not_evaluated` by default).
   - `investigations` (8105): owner-scoped investigation retrieval, trusted verified-evidence writes, and report assembly.
6. **ML Inference (`backend/app/ai/ml/`)**:
   - Embeddings: `sentence-transformers/all-MiniLM-L6-v2` (384-d normalized cosine vectors).
   - NLI: `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` (CPU default, dynamic `id2label`).
   - OCR: `easyocr==1.7.2`.

## Timeout Semantics
VeriLens AI distinguishes **hard per-operation timeouts** from **cooperative deadlines**:
- **Hard timeouts** terminate the individual operation when exceeded:
  - `HTTP_FETCH_TIMEOUT_SECONDS` (default `15s`): per-phase `httpx.Timeout` inactivity limit between data chunks across redirects (not a total wall-clock fetch deadline), plus Fact-Check API and Tavily fallback timeouts.
  - `PDF_EXTRACT_TIMEOUT_SECONDS` (default `60s`): hard `proc.kill()` on isolated PDF extraction subprocesses (`PDF_MAX_BYTES=20 MB`, `PDF_MAX_PAGES=100`, `PDF_MAX_TEXT_CHARS=200,000`, `PDF_MAX_CONCURRENT=2`).
  - `LLM_TIMEOUT_SECONDS` (default `25s`): per-request `ChatGroq` timeout.
  - `MCP_TOOL_TIMEOUT_SECONDS` (default `45s`): default per-call `asyncio.wait_for` and HTTP transport timeout for MCP tools.
  - `MCP_WEB_FETCH_TIMEOUT_SECONDS` (default unset -> `max(MCP_TOOL_TIMEOUT_SECONDS, HTTP_FETCH_TIMEOUT_SECONDS + PDF_EXTRACT_TIMEOUT_SECONDS + 15)` = `90s`): applied to `web_research.fetch_article` and `web_research.extract_article_metadata` so MCP never cuts off valid 60s PDF extractions. `TimeoutError` is not blindly retried.
- **Cooperative deadlines** guide loop termination without hard-killing an active investigation:
  - `JOB_TIMEOUT_SECONDS` (default `180s`): recorded as `deadline_iso` and checked by `verifier_node` before scheduling additional research retry passes.
  - Cancellation and lost-lease signals are checked between tool calls, nodes, and DB commits. Individual source fetch or indexing failures append warnings and allow valid investigations to proceed.

## Durable Artifact Deletion
`DELETE /api/v1/investigations/{id}` atomically enqueues an `artifact_purge_tasks` row in the same transaction as deleting the `Investigation`. Non-running investigations run immediate cleanup when the host owns ChromaDB; split-filesystem deployments (`CHROMA_PURGE_VIA_WORKER=true`, as on Render `verilens-api`) and in-flight `running` deletions are drained by `InvestigationWorker` using `FOR UPDATE SKIP LOCKED` with bounded exponential backoff. Aggregate counts (`pending_artifact_purges`, `failed_artifact_purges`) are exposed on `/api/v1/admin/metrics`.
