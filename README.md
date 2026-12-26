# VeriLens AI

VeriLens AI is a full-stack, evidence-grounded misinformation investigation platform built with FastAPI, React + TypeScript, PostgreSQL, LangChain, LangGraph, five independent FastMCP servers, ChromaDB, SentenceTransformers, DeBERTa MNLI, and EasyOCR.

It accepts a text claim, public URL, or uploaded image, decomposes claims into verifiable units, retrieves and deduplicates evidence through isolated MCP tool boundaries, runs Natural Language Inference (NLI) and deterministic citation verification, pauses for human review when needed, and generates exportable HTML/PDF audit reports.

> **Live deployment:** [https://verilens-ai.malaysiawest.cloudapp.azure.com](https://verilens-ai.malaysiawest.cloudapp.azure.com) (Azure Ubuntu 24.04, Docker Compose, CPU-only inference, Caddy HTTPS reverse proxy). All three supported investigation input modes (text claim, public article URL, uploaded image), report exports (JSON/HTML/PDF), and account management flows have been manually tested on the live deployment. Third-party visual asset clearance remains open before broad redistribution.

## Table of Contents

1. [Problem Statement](#problem-statement)
2. [Solution and Key Capabilities](#solution-and-key-capabilities)
3. [Screenshots](#screenshots)
4. [System Architecture](#system-architecture)
5. [Seven-Node LangGraph Workflow](#seven-node-langgraph-workflow)
6. [Five FastMCP Servers](#five-fastmcp-servers)
7. [RAG Ingestion, Retrieval, and Verification Pipeline](#rag-ingestion-retrieval-and-verification-pipeline)
8. [ML Models and Verified Revisions](#ml-models-and-verified-revisions)
9. [Technology Stack](#technology-stack)
10. [Security Architecture](#security-architecture)
11. [Database Migrations and Durable Background Jobs](#database-migrations-and-durable-background-jobs)
12. [Evaluation Methodology and Benchmark Results](#evaluation-methodology-and-benchmark-results)
13. [Local Demo-Mode Installation](#local-demo-mode-installation)
14. [Live-Mode Configuration](#live-mode-configuration)
15. [Testing and CI](#testing-and-ci)
16. [Deployment Architecture](#deployment-architecture)
17. [Known Limitations](#known-limitations)
18. [Third-Party Assets and Licensing](#third-party-assets-and-licensing)

## Problem Statement

General-purpose LLM assistants often produce plausible-sounding fact-check verdicts without verifiable sources, confuse lack of evidence with contradiction, cite fabricated identifiers, or silently fall back to guesswork when external retrieval fails. VeriLens AI addresses these gaps by separating orchestration, retrieval, statistical inference, and final verification behind auditable tool boundaries and deterministic safety gates.

## Solution and Key Capabilities

- **Supported investigation input modes:**
  - **Text claim:** Submit a written claim directly for decomposition, retrieval, NLI analysis, and verdict verification.
  - **Public article URL:** Submit a public `http`/`https` article URL fetched through IP-pinned SSRF-safe HTTP extraction.
  - **Uploaded image:** Upload a JPEG, PNG, or WebP image (magic-byte and Pillow validated, `<= 10 MB`, `<= 20 MP`) for metadata stripping, EasyOCR extraction, and claim verification.
  - *Note:* **PDF file uploads are not supported** as an investigation input mode. **PDF report export is supported** alongside JSON and escaped HTML exports.
- **Explicit abstention and evidence grounding:** Distinguishes `supported`, `contradicted`, `partially_supported`, `misleading_context`, and `insufficient_evidence` using DeBERTa NLI, relevance/confidence floors, and deterministic verifier checks.
- **Persistent human-in-the-loop review:** Pauses via LangGraph `interrupt()` when claims are ambiguous or conflicting and resumes from PostgreSQL checkpoints (`AsyncPostgresSaver`) after analyst clarification.
- **Protocol-real MCP tooling:** Five independently launchable FastMCP HTTP servers discovered and called via `langchain-mcp-adapters` with out-of-band HMAC-SHA256 scoping headers.
- **Verifiable exports:** Generates owner-scoped JSON, escaped HTML, and local ReportLab PDF reports without fetching remote assets.
- **Explicit demo vs. live separation:** `APP_MODE=demo` uses deterministic fixture providers and displays a persistent `DEMO — fixture data` disclosure; `APP_MODE=live` never silently falls back to demo fixtures.

## Screenshots

No verified screenshots are currently committed to the repository (`docs/assets/` is not populated). To avoid fabricated visuals or stale captures, the owner can capture and add the following screenshots from an isolated local demo run:

| File (recommended) | View |
| --- | --- |
| `docs/assets/01-landing.png` | Cinematic landing page (`/`) |
| `docs/assets/02-login.png` | Vesper authentication screen (`/login`) |
| `docs/assets/03-dashboard.png` | Investigation dashboard (`/dashboard`) |
| `docs/assets/04-new-investigation.png` | New investigation submission form (`/investigations/new`) |
| `docs/assets/05-investigation-evidence.png` | Completed investigation with claims, evidence, and verdict |
| `docs/assets/06-report-preview.png` | Exported HTML/PDF report preview |

## System Architecture

```mermaid
flowchart LR
    U[User Browser] -->|HTTPS + Bearer JWT| FE[React + TypeScript SPA]
    FE -->|/api/v1| API[FastAPI API Service]
    API --> PG[(PostgreSQL 16 / Supabase)]
    API --> ST[(Private Object Storage)]
    W[Durable InvestigationWorker] -->|FOR UPDATE SKIP LOCKED| PG
    W -->|Checkpoints| PG
    W -->|Out-of-band HMAC X-Verilens-Scope| MCP1[web_research :8101]
    W -->|X-Verilens-Scope| MCP2[fact_check :8102]
    W -->|X-Verilens-Scope| MCP3[knowledge :8103]
    W -->|X-Verilens-Scope| MCP4[image_forensics :8104]
    W -->|X-Verilens-Scope| MCP5[investigations :8105]
    MCP3 --> CH[(ChromaDB Local Disk)]
    MCP1 -->|IP-pinned SSRF-safe HTTP| WEB[Public Web / PDFs]
    MCP2 --> FC[Google Fact Check API]
    W -->|Structured LLM Calls| GROQ[Groq API]
    W -->|Local CPU Inference| ML[MiniLM + DeBERTa]
    MCP4 -->|Local CPU Inference| IMG[EasyOCR + Experimental Detector]
```

## Seven-Node LangGraph Workflow

Defined in `backend/app/ai/graph/builder.py` using `StateGraph(InvestigationState)` and compiled with `AsyncPostgresSaver`:

```mermaid
flowchart TD
    S([START]) --> P[planner]
    P -->|has work| CE[claim_extraction]
    P -->|empty / abort| RPT[report]
    CE -->|ambiguous| HR[human_review]
    CE -->|clear| RES[research]
    CE -->|abort| RPT
    HR -->|resumed with clarification| CE
    HR -->|abort / terminal| RPT
    RES --> AN[analysis]
    AN --> VER[verifier]
    VER -->|insufficient & retries left| RES
    VER -->|needs review| HR
    VER -->|verified / budget reached| RPT
    RPT --> E([END])
```

| Node | Responsibility |
| --- | --- |
| `planner` | Validates input payload, sets cooperative `deadline_iso`, and decides whether extraction proceeds. |
| `claim_extraction` | Extracts atomic claims with character spans (demo regex extractor or live Groq structured output with schema validation). |
| `human_review` | Invokes LangGraph `interrupt()` and waits for analyst clarification before resuming from PostgreSQL checkpoint state. |
| `research` | Calls MCP tools (`web_research`, `fact_check`, `image_forensics`, `knowledge`) to gather and index evidence; per-source failures record warnings without aborting valid investigations. |
| `analysis` | Computes MiniLM relevance and DeBERTa NLI probabilities (including auxiliary context-mismatch and partial-support zero-shot checks) plus optional live Groq reasoning. |
| `verifier` | Deterministic gate enforcing valid owned `evidence_id` citations, relevance (`>= 0.25`) and NLI probability (`>= 0.55`) floors, symmetric NLI consistency, and duplicate-proof corroboration. Routes bounded additional research (`max_additional_research = 2`). |
| `report` | Assembles final persisted summary, uncertainty disclosure, timeline qualification, and report metadata via `investigations` MCP server. |

## Five FastMCP Servers

All servers run independently over `streamable_http` (ports `8101`–`8105`, private network only) and enforce `X-Verilens-Scope` HMAC-SHA256 tokens via `ScopeAuthMiddleware`:

| Server | Port | Responsibilities |
| --- | ---: | --- |
| `web_research` | `8101` | Read-only Tavily/fixture web search, IP-pinned SSRF-safe HTML fetching, and isolated subprocess PDF extraction (20 MB, 60 s, 100 pages, 200,000 chars, max 2 concurrent). |
| `fact_check` | `8102` | Read-only Google Fact Check Tools API (or fixture) queries and scoped `fact_check_records` lookup. |
| `knowledge` | `8103` | Text chunking with character offsets, `all-MiniLM-L6-v2` embedding, investigation-scoped ChromaDB ingestion/retrieval, and row-locked deletion checks. |
| `image_forensics` | `8104` | Safe EXIF stripping, EasyOCR English text extraction, authorized local perceptual-hash (`imagehash`) lookup, and gated experimental synthetic-image classification. |
| `investigations` | `8105` | Owner-scoped investigation lookup, trusted verified-evidence persistence, and final report assembly with row-locked cancel/delete guards. |

## RAG Ingestion, Retrieval, and Verification Pipeline

1. **Chunking and offsets:** `chunk_text_with_offsets()` splits documents while preserving exact character start/end offsets for passage locators.
2. **Embedding and isolation:** Chunks are embedded with `sentence-transformers/all-MiniLM-L6-v2` (384-d normalized cosine vectors) and stored in per-investigation ChromaDB collections (`index_revision: sentence-transformers/all-MiniLM-L6-v2@dim384`). Silent hash-embedding fallback is disabled in `live` and `production` modes.
3. **Deduplication:** Whitespace/case-normalized digests collapse near-duplicate passages so repeated syndications cannot inflate corroboration.
4. **Hybrid reranking and diversity:** Combines preserved cosine `semantic_score` with stopword-filtered lexical overlap and promotes the top passage from each distinct `origin_group` before secondary chunks from the same origin.
5. **Evidence verification:** `verifier_node` rejects fabricated citation IDs, enforces relevance and NLI confidence floors, checks symmetric NLI consistency, and counts independent sources via `min(len(origin_groups), len(content_hashes))`.

## ML Models and Verified Revisions

All models are **pretrained off-the-shelf weights** executed locally on CPU by default. None were trained or fine-tuned specifically for VeriLens AI.

| Role | Model / Package | Output / Dim | Cached HF Snapshot SHA | Status / Limitation |
| --- | --- | --- | --- | --- |
| Dense embeddings | `sentence-transformers/all-MiniLM-L6-v2` | 384-d cosine vector | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` | Pretrained; `apache-2.0` confirmed in cached model card. |
| NLI & auxiliary zero-shot | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `{0: entailment, 1: neutral, 2: contradiction}` | `6f5cf0a2b59cabb106aca4c287eed12e357e90eb` | Pretrained; 512-token truncation limit. License not cached locally. |
| Image OCR | `easyocr==1.7.2` | Text + confidence | Local EasyOCR weights | English reader on CPU; sensitive to stylized fonts. |
| Synthetic image detector | `umm-maybe/AI-image-detector` | `{0: artificial, 1: human}` | `c7e223baf11bc40528af364ba7bdea030ef42f9e` | **Experimental / unvalidated.** No licensed held-out calibration dataset in repo. License not cached locally. |
| Structured LLM reasoning (live only) | Groq `llama-3.3-70b-versatile` (configurable) | JSON-validated claims/analysis | External API | Not benchmarked in offline runs (`GROQ_API_KEY` not configured). |

## Technology Stack

- **Frontend:** React 19, TypeScript 5.7, Vite 7, Tailwind CSS 3.4, React Router 7, Three.js / React Three Fiber / Drei, GSAP 3.15, Lenis, Lucide icons, Supabase JS SDK, Vitest + Testing Library.
- **Backend:** Python 3.12 (locked in `backend/requirements.lock` via `uv`, paired with `backend/requirements-cpu.txt` for CPU-only Docker builds), FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, httpx/httpcore, ReportLab, Pillow, ImageHash, Trafilatura, PyJWT.
- **AI / Agentic:** LangChain, LangGraph, `langgraph-checkpoint-postgres`, `mcp` (`FastMCP`), `langchain-mcp-adapters`, ChromaDB, SentenceTransformers, Transformers, PyTorch (CPU build), EasyOCR.
- **Database & Storage:** PostgreSQL 16 (embedded `pgserver` for local dev without external Postgres; Supabase PostgreSQL in live deployments), local private disk or Supabase Storage.

## Security Architecture

- **Authentication & authorization:** Live mode validates Supabase bearer JWT signatures (JWKS RS256/ES256 or HS256 secret), issuer, audience, expiry, and `sub` via `PyJWT`. `APP_MODE=demo` is strictly refused when `APP_ENV=production`. Every database query scopes by `owner_id`; unauthorized reads return `404`.
- **Out-of-band MCP scoping:** Workers attach short-lived HMAC-SHA256 `X-Verilens-Scope` headers (`actor_id`, `investigation_id`, `allowed_server`, `allowed_tools`, `exp`) via `ToolCallInterceptor`. Scope expiry scales with call timeout (`max(120, int(call_timeout) + 30)`).
- **SSRF & DNS rebinding protection (`backend/app/services/url_safety.py`):** `_PinnedPublicNetworkBackend` and `_PinnedPublicTransport` (`trust_env=False`, `max_keepalive_connections=0`) resolve DNS once per redirect hop, reject private/loopback/link-local/CGNAT/multicast/IPv4-mapped IPv6/obfuscated IPv4 literals and Unix sockets, pin TCP dials to validated public IPs, and preserve original hostnames for `Host`, TLS SNI, and certificate checks.
- **PDF subprocess isolation (`backend/mcp_servers/web_research/server.py`):** Bounded multiprocessing subprocess with daemon pipe-reader thread under a monotonic deadline (prevents both large-payload deadlocks and mid-frame pipe stalls), hard `proc.kill()` cleanup, and loop-scoped concurrency limit (`PDF_MAX_CONCURRENT=2`).
- **Uploads & report XSS safety:** Magic-byte + Pillow decode validation (`<= 10 MB`, `<= 20 MP`), sensitive EXIF stripping, `html.escape(..., quote=True)` for HTML exports, and `xml.sax.saxutils.escape` for offline ReportLab PDF exports.
- **Operation-specific timeouts:** Hard timeouts (`HTTP_FETCH_TIMEOUT_SECONDS=15` per-phase inactivity limit between chunks across redirects, `PDF_EXTRACT_TIMEOUT_SECONDS=60`, `LLM_TIMEOUT_SECONDS=25`, `MCP_TOOL_TIMEOUT_SECONDS=45`, `MCP_WEB_FETCH_TIMEOUT_SECONDS=90` resolved default) are separate from the cooperative retry deadline (`JOB_TIMEOUT_SECONDS=180`).

## Database Migrations and Durable Background Jobs

Alembic migrations (`backend/migrations/versions/`):
- `80848af43cf1_initial_schema.py` — core users/investigations/claims/evidence/jobs/audit tables.
- `a1b2c3d4e5f6_fact_check_records.py` — scoped fact-check records storage.
- `b2c3d4e5f6a7_artifact_purge_tasks.py` — durable `artifact_purge_tasks` queue (deliberately without a foreign key to `investigations` so purge tasks survive row deletion).

Worker durability (`backend/app/worker.py`, `backend/app/services/jobs.py`):
- Claims jobs atomically via PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED`.
- Renews leases continuously via a dedicated-session `_LeaseHeartbeat` daemon thread (interval `lease_seconds / 3`) and fences writes with `(worker_id, status == running, expected_attempt)`.
- Drains `artifact_purge_tasks` with exponential backoff across split-filesystem deployments (`CHROMA_PURGE_VIA_WORKER=true` on Render API).
- Exposes aggregate `pending_artifact_purges` and `failed_artifact_purges` counts on `/api/v1/admin/metrics`.

## Evaluation Methodology and Benchmark Results

All offline evaluations ran with real cached weights (`HF_HUB_OFFLINE=1`, zero hash/lexical fallbacks). Separate datasets prevent tuning against held-out targets:
- `evaluation/datasets/heldout_benchmark.json` — legacy v1 snapshot (untouched for continuity).
- `evaluation/datasets/dev_benchmark.json` — 48-case development split used for error analysis.
- `evaluation/datasets/heldout_v2_benchmark.json` — frozen 60-case verdict split (`12` per class), 30 NLI pairs, and 24-document / 12-query retrieval corpus.

| Evaluation Stage | Dataset | Key Results | Notes |
| --- | --- | --- | --- |
| **Final verifier** (`verifier_node` + NLI) | `heldout_v2_frozen` (60 cases) | **85.00% accuracy**, **85.12% macro F1**, **12/12 (100%) correct abstention**, 0/12 false contradiction on insufficient, 100% citation-ID & relevance validity | Controlled offline corpus; `p50=2.41 s`, `p95=4.10 s` on CPU. **Not** general real-world misinformation accuracy. |
| Final verifier (dev) | `development_48` (48 cases) | 93.75% accuracy, 94.13% macro F1, 91.67% abstention | Development split only. |
| Final verifier (legacy) | `legacy_50` (50 cases) | 80.00% accuracy, 78.44% macro F1, 50.00% abstention | Dropped from 90% after removing curve-fitted `"X ... only"` wildcards. |
| **Standalone NLI** | `heldout_v2_frozen` (30 pairs) | **96.67% accuracy**, 96.66% macro F1 | Entailment 10/10, contradiction 10/10, neutral 9/10. |
| **Hybrid retrieval + diversity** | `heldout_v2_frozen` (12q / 24d) | **Recall@3: 100%**, **Recall@5: 100%**, **MRR@5: 100%**, **nDCG@5: 0.9923** | Compared against lexical (`nDCG@5=0.8549`) and semantic (`nDCG@5=0.9927`). |
| Claim extraction | `heldout_benchmark.json` (5 inputs, 8 claims) | P=1.0, R=1.0, F1=1.0 | Measured using the **deterministic demo extractor** only; live Groq extraction is unmeasured. |
| Image OCR & classifier | Synthetic fixture PNG | OCR: `"Metro bus fare $2.25"` (conf `0.7733`); classifier `score=0.494` | Classifier is **experimental and unvalidated** (`calibrated=false`). |

See [docs/evaluation.md](docs/evaluation.md) for full confusion matrices, per-class precision/recall/F1, and reproduction commands.

## Local Demo-Mode Installation

Prerequisites: Python 3.12 (`uv` recommended), Node.js 22+, and Git.

```powershell
# 1. Clone and configure environment
git clone <repository-url>
cd <repository-directory>
Copy-Item .env.example .env

# 2. Backend virtualenv (or reuse existing backend\.venv)
uv venv --python 3.12 backend\.venv
uv pip install --python backend\.venv\Scripts\python.exe -r backend\requirements.lock

# 3. Apply database migrations (auto-starts embedded pgserver if DATABASE_URL is empty)
backend\.venv\Scripts\alembic.exe -c backend\alembic.ini upgrade head

# 4. Launch the 5 MCP servers (separate terminals from backend/)
cd backend
.venv\Scripts\python.exe -m mcp_servers.web_research.server --port 8101
.venv\Scripts\python.exe -m mcp_servers.fact_check.server --port 8102
.venv\Scripts\python.exe -m mcp_servers.knowledge.server --port 8103
.venv\Scripts\python.exe -m mcp_servers.image_forensics.server --port 8104
.venv\Scripts\python.exe -m mcp_servers.investigations.server --port 8105

# 5. Launch API, worker, and frontend (separate terminals)
# From backend/:
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
.venv\Scripts\python.exe -m app.worker
# From frontend/:
cd frontend
npm ci
$env:VITE_APP_MODE = "demo"
npm run dev
```

Open `http://localhost:5173`, confirm the `DEMO — fixture data mode active` banner, and follow [docs/demo.md](docs/demo.md) for the walkthrough.

## Live-Mode Configuration

Set `APP_MODE=live` and configure these secrets/endpoints in your environment (never commit `.env`):

- **Database & Auth:** `DATABASE_URL` (PostgreSQL / Supabase), `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_JWT_ISSUER`, `SUPABASE_JWKS_URL` (or `SUPABASE_JWT_SECRET`), `SUPABASE_SERVER_KEY`, `SUPABASE_STORAGE_BUCKET`.
- **AI & Search:** `GROQ_API_KEY`, `LLM_MODEL` (default `llama-3.3-70b-versatile`), `TAVILY_API_KEY`, `FACT_CHECK_API_KEY`.
- **Production invariants (`APP_ENV=production`):** Strong non-default `MCP_INTERNAL_AUTH_SECRET`, strong non-default `DEMO_AUTH_SECRET` (even though demo mode is rejected in production, all services validate this setting at startup), exact `FRONTEND_ORIGIN`, and `CHROMA_PURGE_VIA_WORKER=true` on API services that do not share the worker's Chroma disk.
- **Frontend build:** `VITE_APP_MODE=live`, `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.

## Testing and CI

```powershell
# Backend lint, typecheck, and test suite (run from backend/ so pyproject.toml is loaded)
cd backend
.venv\Scripts\ruff.exe check .
.venv\Scripts\mypy.exe app mcp_servers
.venv\Scripts\pytest.exe -q tests
cd ..

# Frontend lint, tests, build, and audit
cd frontend
npm ci
npm run lint
npm run test
npm run build
npm audit
cd ..

# Offline ML evaluation suite (run from repository root)
$env:HF_HUB_OFFLINE = "1"
backend\.venv\Scripts\python.exe evaluation\evaluate_claims.py
backend\.venv\Scripts\python.exe evaluation\evaluate_retrieval.py
backend\.venv\Scripts\python.exe evaluation\evaluate_nli.py
backend\.venv\Scripts\python.exe evaluation\evaluate_verdicts.py
backend\.venv\Scripts\python.exe evaluation\evaluate_images.py
```

CI configuration lives in `.github/workflows/ci.yml`.

## Deployment Architecture

### Live Azure Deployment

- **URL:** [https://verilens-ai.malaysiawest.cloudapp.azure.com](https://verilens-ai.malaysiawest.cloudapp.azure.com)
- **Infrastructure:** Ubuntu 24.04 VM (4 vCPUs, 16 GB RAM), CPU-only PyTorch inference, Docker Compose, and Caddy HTTPS reverse proxy terminating TLS and forwarding traffic to the SPA Nginx container (`frontend`).
- **Private networking:** PostgreSQL (`postgres`), ChromaDB (`chroma`), `worker`, and all five MCP servers (`mcp-web:8101`, `mcp-factcheck:8102`, `mcp-knowledge:8103`, `mcp-image:8104`, `mcp-investigations:8105`) run strictly on the private `verilens_internal` Docker bridge network with no public ports exposed. `api` and `frontend` bind to `127.0.0.1` on the host.
- **Automatic recovery:** All long-running services set `restart: unless-stopped`. The one-time `migrate` service (`alembic upgrade head`) sets `restart: "no"` so it exits cleanly after applying migrations.
- **MCP transport security:** Each FastMCP server keeps DNS rebinding protection enabled and explicitly allows its own Docker hostname:port alongside loopback hosts (`127.0.0.1:*`, `localhost:*`, `[::1]:*`), plus mandatory out-of-band `X-Verilens-Scope` HMAC-SHA256 authentication.

### CPU-Only Docker Build (GPU Compatible)

`backend/Dockerfile` defaults to `TORCH_VARIANT=cpu`, installing the SHA-256 verified Linux `x86_64` CPU-only PyTorch and torchvision wheels from `backend/requirements-cpu.txt` together with `backend/requirements.lock` stripped of `torch`, `torchvision`, `triton`, `cuda-*`, and `nvidia-*`. This avoids downloading multi-gigabyte CUDA wheels on CPU servers while leaving `backend/requirements.lock` unmodified for local GPU/CUDA and cross-platform development.

```bash
# Default CPU-only production build (Linux x86_64, Python 3.12)
docker compose build

# Optional CUDA/GPU build using unmodified backend/requirements.lock
docker compose build --build-arg TORCH_VARIANT=cuda
```

### Required Environment Variables

Create a `.env` file alongside `docker-compose.yml` from `.env.example` (never commit real secrets):

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `production` for deployed environments (`APP_MODE=demo` is rejected in production). |
| `APP_MODE` | `live` for production deployments (`demo` for local fixtures only). |
| `FRONTEND_ORIGIN` | Exact public frontend origin (e.g. `https://verilens-ai.malaysiawest.cloudapp.azure.com`); wildcards rejected in production. |
| `POSTGRES_PASSWORD` | Password for the Compose PostgreSQL service and internal `DATABASE_URL`. |
| `DEMO_AUTH_SECRET` | Strong random non-default secret (32+ bytes; validated at startup across all services even in live mode). |
| `MCP_INTERNAL_AUTH_SECRET` | Strong random non-default secret (32+ bytes) used to sign `X-Verilens-Scope` headers. |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | Public Supabase project URL and publishable/anon key (also passed to frontend build args). |
| `SUPABASE_JWT_ISSUER`, `SUPABASE_JWKS_URL` (or `SUPABASE_JWT_SECRET`) | Supabase bearer JWT verification configuration for `APP_MODE=live`. |
| `SUPABASE_SERVER_KEY`, `SUPABASE_STORAGE_BUCKET` | Required when `STORAGE_BACKEND=supabase` (optional when using private local Docker volume storage). |
| `GROQ_API_KEY`, `TAVILY_API_KEY`, `FACT_CHECK_API_KEY` | External LLM, web search, and Google Fact Check API keys for live investigations. |

### Docker Compose Startup and Shutdown

```bash
# Build and start all services (runs Alembic migrations automatically once)
docker compose up -d --build

# Check service status and logs
docker compose ps
docker compose logs -f api worker

# Graceful shutdown while preserving databases, uploads, and model caches
docker compose down
```

Do **not** pass `-v` to `docker compose down` in production unless you intentionally want to wipe all named volumes (databases, uploads, ChromaDB vectors, and cached ML weights).

### Persistence & Non-Root Cache Directories

The backend image runs as the unprivileged `verilens` user and pre-creates `/data/storage`, `/data/chroma`, `/data/hf_cache`, and `/data/easyocr` owned by `verilens:verilens`:

| Docker Volume | Container Path | Purpose |
| --- | --- | --- |
| `pg_data` | `/var/lib/postgresql/data` | PostgreSQL database, job queue, audit records, and LangGraph checkpoints. |
| `chroma_data` | `/data` (on `chroma`) | Persistent ChromaDB vector collections. |
| `upload_data` | `/data/storage` | Private uploaded images (`api`, `worker`, `mcp-image`). |
| `ml_cache` | `/data/hf_cache` | Cached Hugging Face models (`HF_HOME`) shared by `worker`, `mcp-knowledge`, and `mcp-image`. |
| `easyocr_cache` | `/data/easyocr` | Cached EasyOCR weights (`EASYOCR_MODULE_PATH`) on `mcp-image`. |

### Additional Deployment Files

- **`docker-compose.yml`:** Defines `postgres`, `chroma`, `migrate`, five internal `mcp-*` services, `api`, `worker`, and `frontend` (`frontend/Dockerfile`, `frontend/nginx.conf` serving SPA fallback with CSP headers and `server_tokens off`).
- **`render.yaml`:** Alternative Render blueprint configuring `verilens-api`, `verilens-worker-and-mcp` (sharing `DEMO_AUTH_SECRET` via `fromService` and running `CHROMA_PURGE_VIA_WORKER=true` on the API), and static frontend routing.
- **Verification note:** Static config, MCP transport security, and dependency consistency checks run locally; live Docker builds and Render cloud deployments are not executed on the Windows host (`docker` and `nginx` are not installed locally). The Azure Docker Compose deployment itself has been manually verified end-to-end at the live URL above.

## Known Limitations

- **Live-provider gap:** Supabase Auth email delivery/recovery, live Groq, live Tavily, and live Google Fact Check paths have not been executed end-to-end because live credentials are not configured locally.
- **Controlled benchmarks only:** Evaluation scores measure controlled, curated offline splits (`60` verdict cases, `30` NLI pairs, `12` queries). They do not represent open-web real-world misinformation detection accuracy.
- **Unvalidated image classifier:** `umm-maybe/AI-image-detector` uses placeholder parameters (`temperature=1.15`, `threshold=0.52`) and is explicitly marked `experimental=true`, `calibrated=false`.
- **Local perceptual hash only:** Image matching checks authorized local records only, never the public internet.
- **Cold-start latency:** CPU cold-start loading of `all-MiniLM-L6-v2` can approach the 45 s default `MCP_TOOL_TIMEOUT_SECONDS` under heavy CPU contention.
- **No blanket repository license:** No top-level `LICENSE` file has been authorized yet by the project owner.

## Third-Party Assets and Licensing

| Asset / Component | Status | Notes |
| --- | --- | --- |
| Frontend npm dependencies | Documented | Licenses recorded in `frontend/public/THIRD_PARTY_NOTICES.txt` (`MIT`, `ISC`, `0BSD`). |
| Fonts (`Inter`, `Newsreader`, `Instrument Serif`, `JetBrains Mono`) | Cleared (OFL 1.1) | License files included under `frontend/public/fonts/`. |
| `gsap` (`3.15.1`) | Standard License | Uses GSAP Standard "no charge" license; upstream banners retained. Review commercial/redistribution terms before wide distribution. |
| `all-MiniLM-L6-v2` | Apache-2.0 | Confirmed in local cached Hugging Face model card. |
| `DeBERTa-v3-base-mnli-fever-anli`, `AI-image-detector` | Unverified locally | No `README.md` cached locally; verify upstream Hugging Face model cards prior to redistribution. |
| Vesper auth component, ribbon artwork (`ribbons.webp`), favicon (`favicon.svg`), Landing V2 artwork (`frontend/public/landing-assets/*`), ThreeUI / 21st.dev reference material | **Unverified / Pending owner confirmation** | No license or provenance record exists in the repository for these visual/component assets. Do not assume redistribution rights without owner verification. |

## Documentation Index

- [docs/architecture.md](docs/architecture.md) — system boundaries, timeout semantics, and durable deletion
- [docs/api.md](docs/api.md) — REST API overview
- [docs/demo.md](docs/demo.md) — local demo walkthrough
- [docs/evaluation.md](docs/evaluation.md) — benchmark splits, per-class metrics, and confusion matrices
- [docs/security.md](docs/security.md) — authentication, MCP scoping, SSRF, and XSS controls
- [docs/decisions.md](docs/decisions.md) — Architectural Decision Records (ADR-001 through ADR-014)
- [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) — ML and AI engineering interview preparation
- [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) — phase history and release verification log
