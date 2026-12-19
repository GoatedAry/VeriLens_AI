# Architectural Decision Records (ADR) — VeriLens AI

## ADR-001: Python 3.12 Isolated Environment & Locked Dependencies
- **Status:** Accepted (Phase 0)
- **Context:** Host system has Python 3.13.5 and Python 3.11.9 installed; PRD §2.1 selects Python 3.12 for ML package compatibility (`torch`, `transformers`, `chromadb`, `easyocr`, `langgraph-checkpoint-postgres`).
- **Decision:** Provision Python 3.12.16 via `uv` and maintain an isolated environment at `backend/.venv` with exact locked versions in `backend/requirements.lock` compiled from `backend/pyproject.toml`.
- **Consequences:** Reproducible builds across local Windows and Linux Docker containers; avoids Python 3.13 ABI incompatibilities.

## ADR-002: PostgreSQL Strategy for Local Windows & Deployment
- **Status:** Accepted (Phase 0)
- **Context:** Docker, WSL, and system PostgreSQL are not installed on the current Windows host, yet PRD §5 and §9.1 require real PostgreSQL persistence, row-level job locking, Alembic migrations, and `langgraph-checkpoint-postgres`.
- **Decision:** Use standard PostgreSQL / Supabase PostgreSQL via `DATABASE_URL` in CI, Docker, and deployed environments. In local Windows development/test environments where `DATABASE_URL` is unset, automatically manage an embedded real PostgreSQL 16 instance via `pgserver==0.1.4` (`cp312-win_amd64`).
- **Consequences:** All SQLAlchemy models, Alembic migrations, `FOR UPDATE SKIP LOCKED` job leases, and `AsyncPostgresSaver` checkpoints execute against real PostgreSQL without SQLite dialect divergence.

## ADR-003: MCP Transport & Out-of-Band Scoped Authorization
- **Status:** Accepted (Phase 0)
- **Context:** PRD §7 mandates five independently launchable MCP servers (`mcp==1.30.0` `FastMCP`) discovered and called via `langchain-mcp-adapters==0.3.2` (`MultiServerMCPClient`), with tenant/investigation scope enforced out-of-band rather than trusted from LLM arguments.
- **Decision:** Use `streamable_http` as the default MCP transport (`FastMCP.streamable_http_app()` over localhost/private network ports 8101–8105) with `stdio` supported for standalone subprocess testing. Propagate an HMAC-SHA256 signed, short-lived `X-Verilens-Scope` token (actor ID, investigation ID, permitted server/tools, expiry) via `ToolCallInterceptor` headers in `MultiServerMCPClient` and verify it in Starlette middleware on every MCP server.
- **Consequences:** Real MCP protocol framing, tool discovery, and fail-closed scope enforcement; LLM prompts and tool arguments never carry secrets or forged owner IDs.

## ADR-004: OCR & Local PDF Report Rendering
- **Status:** Accepted (Phase 0)
- **Context:** System Tesseract binary is absent on Windows host; WeasyPrint requires GTK3 native libraries on Windows.
- **Decision:** Use `easyocr==1.7.2` (with Pillow decode/pixel validation) as the local OCR engine and `reportlab==5.1.3` for deterministic, zero-network local PDF report generation alongside Jinja2/escaped HTML export.
- **Consequences:** Pure pip-installable OCR and PDF generation on both Windows and Linux containers with no remote asset fetching during PDF rendering.

## ADR-005: ML Model Defaults, CPU Execution & Classifier Gate
- **Status:** Accepted (Phase 0)
- **Context:** Installed `torch==2.16.0` on Windows resolved CPU build (`torch.cuda.is_available() == False`). PRD §10 requires verified license/id2label mapping for DeBERTa NLI and disables un-evaluated synthetic-image classifiers by default.
- **Decision:** Lazy-load and revision-cache `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` (inspecting `config.id2label` dynamically) and `sentence-transformers/all-MiniLM-L6-v2` on CPU by default (GPU if available). Keep `ENABLE_IMAGE_CLASSIFIER=false` by default so image forensics returns `not_evaluated` unless an evaluated model is explicitly enabled.
- **Consequences:** Predictable local memory/latency behavior and strict adherence to honesty/calibration requirements.

## ADR-006: Auth Verification & Explicit Demo Mode Boundary
- **Status:** Accepted (Phase 0)
- **Context:** PRD §12 and §13 require full Supabase JWT verification (signature, issuer, audience, expiry, subject) in live mode and strict isolation of demo mode.
- **Decision:** Support Supabase JWKS (`RS256`/`ES256`) and optional HS256 JWT verification via `PyJWT[crypto]` when `APP_MODE=live`. Allow explicit `APP_MODE=demo` local test tokens + local fixture providers only when `APP_ENV != production`; startup fails fast in `production` if `APP_MODE=demo` or required secrets are missing.
- **Consequences:** Live mode never silently falls back to demo fixtures, and development remains runnable without cloud keys.
