# VeriLens AI — Architecture

## Overview
VeriLens AI separates public API serving, durable background execution, and tool execution across independent protocol boundaries:

1. **Frontend (`frontend/`)**: React + TypeScript + Vite + Tailwind CSS SPA communicating solely with FastAPI `/api/v1` via bearer JWT authentication. Never touches MCP servers, database credentials, or LLM keys.
2. **Public API (`backend/app/main.py`, `api/v1/`)**: FastAPI service handling JWT validation, upload validation, rate limiting, owner-scoped queries, report export (`HTML`/`PDF`), and PostgreSQL job creation.
3. **Durable Worker (`backend/app/worker.py`)**: Claims jobs atomically using PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`, maintains lease heartbeats, recovers expired leases, and runs the compiled LangGraph `StateGraph`.
4. **LangGraph Workflow (`backend/app/ai/graph/`)**:
   - `START -> planner -> claim_extraction -> research -> analysis -> verifier -> report -> END`
   - Conditional routes: `claim_extraction -> human_review` (persistent `interrupt()` / `Command(resume=...)`), `verifier -> research` (bounded `max_additional_research = 2`), `verifier -> human_review`.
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
