# VeriLens AI — Phase-Wise Implementation Plan

**Authoritative Specification:** `PRD.md` v1.0  
**Target Environment:** Python 3.12.16 (`backend/.venv` via `uv`), Node.js 22.18 / npm 10.9 (`frontend/`), PostgreSQL (embedded `pgserver` locally / PostgreSQL 16 in Docker & cloud).

## 1. Environment Inspection Summary (Phase 0)
- **Workspace:** Initialized empty repository at `D:\Projects\VeriLens AI-main`.
- **Available Toolchains:** Python 3.12.16 (provisioned via `uv 0.14.0`), Node.js v22.18.0, npm 10.9.3, Git 2.50.1, CodeRabbit CLI 1.4.5.0.
- **Identified Gaps & Mitigations:**
  - Docker Desktop, WSL, system PostgreSQL, and system Tesseract are not installed on this Windows host.
  - Mitigated locally via `pgserver==0.1.4` (real PostgreSQL 16 embedded wheel for Windows `cp312`), `easyocr==1.7.2`, and `reportlab==5.1.3`. Dockerfiles and `docker-compose.yml` will still be authored and validated structurally in Phase 7 (live `docker compose up` flagged as host limitation if Docker remains absent).
  - External API keys (`GROQ_API_KEY`, `TAVILY_API_KEY`, `FACT_CHECK_API_KEY`, Supabase credentials) are not pre-configured; `APP_MODE=demo` exercises real LangChain/LangGraph/MCP/DB/NLI/Chroma pipelines with explicit fixture adapters and visible `DEMO — fixture data` labeling, while `APP_MODE=live` uses real providers and fails explicitly if unconfigured.

## 2. Milestones, Dependencies, Risks & Acceptance Criteria

| Phase | Milestone | Key Dependencies | Primary Risks & Mitigations | Exit / Acceptance Criteria |
|---|---|---|---|---|
| **0 — Planning** | Repo scaffold, locks, ADRs, plan, smoke test | `uv`, Python 3.12, PyPI/npm access | Version mismatch across LangChain 1.x / LangGraph 1.x / MCP 1.x -> Verified & locked in `requirements.lock` | `IMPLEMENTATION_PLAN.md`, `AGENTS.md`, `docs/decisions.md`, `pyproject.toml`, `requirements.lock`, `.env.example`, passing smoke import test |
| **1 — Foundation** | FastAPI API, auth, Alembic DB schema, private storage, durable worker, React shell | Phase 0, `pgserver`/PostgreSQL, Node/Vite | Auth bypass or worker race conditions -> Owner checks at repo/route + `FOR UPDATE SKIP LOCKED` lease transactions | Login/auth guard tests, CRUD + tenant isolation tests, job queue/lease/cancel tests, `/health` & `/ready`, React Vite build + Vitest pass |
| **2 — MCP Servers** | 5 independent `FastMCP` servers, `MultiServerMCPClient`, out-of-band HMAC scope, fixtures | Phase 1, `mcp==1.30.0`, `langchain-mcp-adapters==0.3.2` | Adapter context propagation or SSRF -> `ToolCallInterceptor` header scope + Starlette verification + `url_safety.py` | All 5 servers launchable independently; protocol `list_tools` + real tool calls pass; invalid/cross-tenant scope rejected; missing provider explicit |
| **3 — RAG + Claims** | LangChain LLM factory, claim extraction, SSRF-safe URL loader, search adapters, chunking, SentenceTransformer + Chroma | Phase 2, `chromadb`, `sentence-transformers`, `trafilatura` | Prompt injection or tenant bleed in Chroma -> Untrusted-data delimiting, schema validation + 1 repair, per-investigation Chroma isolation | Multi-claim extraction with spans/offsets; provenance & dedup preserved; Chroma retrieval Recall check & zero cross-tenant leakage |
| **4 — Graph + NLI** | 6 LangGraph nodes, DeBERTa NLI, `AsyncPostgresSaver`, bounded retries, human interrupt/resume, verifier | Phase 3, `langgraph`, `langgraph-checkpoint-postgres`, `transformers` | Infinite loops, invented citations, checkpoint corruption -> `max_additional_research=2`, deterministic citation checks, idempotent pre-interrupt writes | Compiled graph executes supported/contradicted/abstain paths; retry bound enforced; interrupt/resume verified; 100% citation validity |
| **5 — Full Workflow & UI** | Image upload/OCR/EXIF/pHash, timeline, HTML/PDF report export, full React workspace | Phase 4, `easyocr`, `imagehash`, `reportlab` | Dead UI controls, XSS in HTML export, mobile overflow -> Strict HTML escaping, 360px/1440px verification, full API wiring | Text/URL/Image E2E flows pass; partial/unavailable states visible; exported reports match DB; no dead controls |
| **6 — Hardening & Eval** | Security suite, resilience suite, held-out benchmark scripts, `docs/` | Phase 5, `evaluation/` fixtures | Unmeasured claims or missed SSRF/XSS vectors -> Real execution of `evaluate_*.py` on frozen fixtures & CodeRabbit security review | Security, resilience, and E2E suites pass; measured metrics & limitations published in `docs/evaluation.md`; deletion purge verified |
| **7 — Deployment** | Dockerfiles, `docker-compose.yml`, `render.yaml`, GitHub CI, staging verification | Phase 6 | Local lack of Docker daemon / live keys -> Validate config syntax, run full CI test matrix locally, document exact deploy & smoke commands | CI workflow, Compose, Render config complete; staging smoke test run if user supplies keys/Docker, otherwise exact blocker documented |

## 3. Phase Checklist

- [x] **Phase 0:** Inspect environment, provision Python 3.12 (`uv`), resolve/lock `backend/requirements.lock`, verify package APIs (`mcp`, `langchain-mcp-adapters`, `langgraph-checkpoint-postgres`, `pgserver`), create `IMPLEMENTATION_PLAN.md`, `AGENTS.md`, `docs/decisions.md`, `.env.example`, `.gitignore`, run smoke test.
- [x] **Phase 1:** Core backend (`config`, `db`, `auth`, SQLAlchemy models, Alembic migrations, `storage`, `jobs`, `worker`, `api/v1`), frontend Vite+React+Tailwind shell, unit/integration/component tests.
- [x] **Phase 2:** Five independent MCP servers (`web_research`, `fact_check`, `knowledge`, `image_forensics`, `investigations`), common response & auth scope contracts, `mcp_client.py` with `ToolCallInterceptor`, `url_safety.py`, MCP integration & scope-rejection tests.
- [x] **Phase 3:** `llm.py`, prompt templates, claim extraction, URL/search adapters, chunking with offsets, `embeddings.py`, `rag.py` with scoped ChromaDB, retrieval & isolation tests.
- [x] **Phase 4:** `nli.py` (DeBERTa MNLI with verified `id2label`), LangGraph `state.py`, 6 nodes, `routing.py`, `builder.py` with `AsyncPostgresSaver`, interrupt/resume, deterministic verifier, graph integration tests.
- [x] **Phase 5:** `images.py` (Pillow/EXIF/EasyOCR/pHash), timeline endpoint, HTML/PDF report renderer, full React dashboard/detail/timeline/image/report/settings UI + E2E tests.
- [x] **Phase 6:** Comprehensive security tests (cross-tenant, SSRF, XSS, prompt injection, log redaction, deletion purge), resilience tests, `evaluation/*.py` benchmark execution, `docs/{architecture,api,demo,evaluation,security}.md`, CodeRabbit review.
- [x] **Phase 7:** `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `render.yaml`, `.github/workflows/ci.yml`, `README.md`, final validation & regression pass. *(Note: Docker Compose build/up and cloud Render/live-key staging smoke tests were not executed locally due to absence of Docker daemon and external API/cloud credentials on host.)*
