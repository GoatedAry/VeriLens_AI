# VeriLens AI — Phase-Wise Implementation Plan

**Authoritative Specification:** `IMPLEMENTATION_PLAN.md`, `docs/architecture.md`, and `docs/decisions.md` (`PRD.md` is absent from this checkout; see Phase 1 Frontend Modernization audit note below)  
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

## 4. Frontend modernization

This sequence is scoped to the `frontend-modernization` branch. The application phases above describe the original implementation.

- [x] **Phase 1 — Audit.** Inventoried the six routes, API and authentication contracts, reference assets, and regression coverage. `PRD.md` was absent from the checkout and accessible history.
- [x] **Phase 2 — Integration foundation.** Captured the prototype landing and auth at 360, 768, and 1440 px and the desktop scroll chapters. Added scoped design tokens, local Inter and Newsreader with notices, and shared controls, surfaces, tabs, badges, and loading feedback. Split all six existing pages into lazy chunks. Production output contains no animation-library modules or WebGL renderer in this phase.
- [x] **Phase 3 — Cinematic landing.** Port the reference landing, preserve mobile, reduced-motion and no-WebGL poster paths, wire the real investigation and dashboard CTAs, and verify visual parity and animation isolation.
- [ ] **Phase 4 — Vesper authentication.** Implementation and local verification are complete. Staging Supabase email, session, and recovery verification remains open.
- [x] **Phase 5 — Workspace shell, dashboard, creation, and settings.** Applied shared primitives and passed frontend and isolated demo API acceptance checks.
- [x] **Phase 6 — Investigation detail.** Modernized all five panels and passed the frontend, isolated demo integration, and browser checks.
- [ ] **Phase 7 — Release verification.** Local verification is complete. The production gate remains open for staging authentication and providers, deployment smoke tests, and asset rights.

### Phase 2 verification

- Node 22.18.0 and npm clean install with strict peer checks passed. Five pinned animation packages added 56 lockfile entries without changing any existing locked version. React and React DOM resolve to one version. Vite 7, Tailwind 3.4 and TypeScript 5.7 remain in use.
- Lint, TypeScript checks, seven Vitest tests, and the production build passed. The new tests verify native field and button behavior, status text, and tab activation, roving focus, and ARIA associations.
- Headless Chromium exercised all existing routes against real FastAPI and an isolated temporary PostgreSQL demo database. Verified protected return, text validation and creation, all five detail tabs, cancellation, dashboard search/filter/delete, settings, sign-out, and 360 px detail width. The smoke API exercised the current queue and UI contracts. Live Supabase and worker execution were outside this gate. The temporary server and database were stopped.
- Browser checks verified both font faces, the keyboard focus ring, and static controls under reduced motion. Sampled design token text contrast was 7.79:1 or higher. The reference used its working poster with no canvas on a 360 px viewport and a reduced-motion desktop viewport.

### Bundle measurements

Figures are JavaScript and CSS bytes from equivalent Vite production builds. Gzip is calculated per file. First-load route totals include the SPA entry and each route’s static JavaScript dependencies. Fonts, public assets, and HTML are outside these figures.

| Output | Pre-Phase 2 raw / gzip | Phase 2 raw / gzip |
| --- | ---: | ---: |
| Shared JavaScript entry | 311,024 / 95,797 | 273,587 / 87,242 |
| Landing route JavaScript | 311,024 / 95,797 | 277,830 / 88,924 |
| Login route JavaScript | 311,024 / 95,797 | 277,914 / 88,754 |
| Largest first-load route JavaScript (investigation detail) | 311,024 / 95,797 | 292,097 / 93,074 |
| All emitted JavaScript | 311,024 / 95,797 | 314,389 / 101,223 |
| Shared CSS | 16,494 / 3,708 | 24,254 / 5,132 |

The reference prototype’s existing lens chunk is 935,744 bytes raw. Phase 3 adds its renderer and therefore requires new bundle measurements. Verify module isolation in that build, including the transitive `stats-gl` dependency’s separate Three.js copy. Asset and component provenance and any social-provider configuration remain open as recorded in ADR-007.

### Phase 3 verification

- The live-mode landing was compared with the approved prototype in Chromium at 360, 768, and 1440 px. Hero, lens, headline, header, and primary CTA bounds matched at all three widths. Supporting copy and the AI chapter describe the existing workflow. The privacy and limitations notice sits below the closing CTA. The fixture banner remains visible in demo mode, and the dashboard link appears for signed-in visitors.
- An isolated real demo API and Chromium verified signed-out CTA handoff through login, signed-in dashboard and investigation links, the mobile menu and Escape focus, section navigation and browser Back, audio opt-in and release, and Lenis cleanup. The lens poster was verified for mobile, reduced motion, data saver, unavailable WebGL, and context loss.
- Lint, typecheck, eight regression tests, and the production build passed. The original lens poster, favicon, and shader match the reference by SHA-256. The temporary browser and test API processes were stopped.
- Rollup output isolates the renderer and scroll effects in two lazy landing chunks. The browser requested neither on fresh login and workspace routes. The lens remains roughly 256 kB gzip and triggers Vite’s size advisory. The scroll chunk is roughly 52 kB gzip. The emitted bundle excludes `stats-gl` and its second Three.js copy.
- Confirm third-party provenance before production redistribution as recorded in ADR-007. Phase 4 requires separate approval.

### Phase 4 verification

- Ported the Vesper glass card, responsive scene, ribbon background, password visibility, and form transitions to `/login`. The shorter live card reflects the removal of trial, social-provider, and Remember me controls. Compared the built interface against the approved reference at 360, 768, and 1440 px.
- Lint, typecheck, production build, and all 26 regression tests passed. The 18 added tests use a mocked Supabase SDK and API for auth scenarios and verify redirect and public configuration rules. A build configured with a synthetic secret key failed without printing the value.
- Chromium exercised the actual bundled Supabase SDK with local mocked HTTP responses. Separately, the explicit demo build authenticated against the existing FastAPI API and an isolated temporary PostgreSQL database. The browser fetched neither landing animation chunk on login or the protected workspace.
- A real staging Supabase project, disposable account, and working email inbox were unavailable. Live sign-in, registration, confirmation delivery, recovery delivery and update, restore, refresh, and sign-out remain unverified against Supabase. No social provider has been enabled.
- For direct frontend development with the demo API, set `VITE_APP_MODE=demo`. Live builds require the matching Supabase project URL and browser publishable or legacy anon key. Configure the staging project’s redirect allowlist for the exact frontend-origin `/login` and `/login?intent=recovery` destinations before exercising real email delivery and callbacks. [Supabase redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls)

### Phase 5 verification

- Modernized the authenticated shell, dashboard, submission form, and settings with Phase 2 primitives. The shell provides responsive navigation, active states, visible focus, a skip link, and reduced-motion support. The investigation detail component retains its existing light surfaces inside the dark shell.
- Lint, TypeScript, production build, and 33 frontend tests passed. Seven new workspace tests use a mocked API for stale responses, loading and error handling, search/filter behavior, deletion, keyboard tabs, duplicate submission prevention, retry keys, upload reuse, and settings.
- Chromium with a real isolated FastAPI and PostgreSQL demo environment verified text, URL, and image job creation, rejection of a malformed image, dashboard search/filter/open/delete, detail loading and cancellation, account settings, and sign-out. Checked 360 and 1440 px layouts, keyboard tab selection and focus, and absence of landing animation requests. The isolated run used a higher rate limit to allow rapid consecutive workflows. Test processes exited.
- The prior 26 tests passed and the emitted landing and login styles and Vesper ribbon were byte-identical to Phase 4. Backend, API contract, and investigation detail files were outside the Phase 5 diff.
- Live Supabase staging remains pending from Phase 4. The Phase 5 browser run exercised queue creation and cancellation. It did not run worker processing or live providers.

### Phase 6 verification

- Restyled the investigation header, progress history, five tab panels, and clarification and cancellation controls with the shared dark workspace design. Kept the persisted claim associations, verification status, uncertainty, timeline qualifications, methodology, limitations, and demo disclosures. The API does not expose a numeric verdict confidence.
- Lint, TypeScript, production build, and all 48 frontend tests passed. Fifteen new mocked-API tests cover all lifecycle states, evidence and timeline, keyboard tab navigation, recoverable errors, clarification and cancellation, serial polling, stale requests, preview cleanup, and HTML and PDF downloads.
- Four existing backend integration tests passed against isolated PostgreSQL in explicit demo mode. They exercised real worker and MCP workflows for a URL case, timeline and both exports, an image case and OCR, LangGraph human review and resume, and cross-tenant isolation.
- Chromium verified the detail at 360 and 1440 px with reduced motion against the isolated demo API. It opened claims, evidence, and timeline, downloaded and checked both authenticated report formats, opened a protected image, canceled a queued case, submitted clarification to requeue a review case, and changed tabs by keyboard. The workspace requested no landing animation chunks. The test API, database, and browser were stopped.
- The production build emits a separate investigation detail chunk of 20.50 kB JavaScript and 2.08 kB CSS before gzip. No dependencies, backend files, or database schema changes were required. The previously documented landing lens advisory remains.
- The local gate uses fixture sources and demo accounts. Live Supabase staging verification and live provider workflows remain open.

### Phase 7 release verification

**Verdict: NOT READY for production.** Local functional, visual, and build checks passed. Supabase email delivery and callbacks, live provider completion, and deployed API connectivity require staging. Docker and Nginx executables were unavailable. Render and Compose YAML parsed and their frontend routing and build settings passed static review. The npm advisory endpoint was unreachable and the offline clean install was missing a cached package. Re-run the locked clean install and production dependency audit with registry access. Public redistribution also requires clearing the prototype asset provenance in ADR-007.

- Frontend lint, TypeScript, both production build configurations, and all 48 Vitest tests passed. The auth, workspace, and detail tests mock the SDK or API as applicable. The browser used the actual Supabase SDK with mocked HTTP for sign-in, signup, confirmation, recovery across reload, password update, session restoration and refresh, and sign-out.
- All 36 existing backend regression tests passed in explicit demo/test mode with isolated PostgreSQL and offline model caches. They cover the worker, LangGraph, retrieval, MCP, reports, and security and resilience paths. An additional FastAPI check using settings overrides verified the real demo endpoint returns 404 in live mode and production.
- Chromium checked all six routes at 360, 768, and 1440 px, including protected deep links and reloads through a local SPA fallback. The isolated demo API browser runs verified creation and upload validation, history and deletion, case panels, review and requeue, cancellation, protected images, both report downloads, and sign-out. Keyboard navigation, visible focus, reduced motion, poster fallbacks, and audio and scroll cleanup passed targeted checks. These runs did not exercise a screen reader or a deployed origin.
- Landing hero, lens, title, CTA and navigation geometry matched the reference. The desktop footer differed by less than one CSS pixel. The Vesper layout retains the glass and ribbons. The shorter card reflects the removal of prototype trial, social sign-in and Remember me controls. No Phase 7 page redesign was needed.
- The Git review found no backend, schema, dependency, or route changes in Phase 7. A frontend Docker ignore file excludes host dependencies, generated build output and local environment files from the image build context. The production distribution now includes notices for the emitted third-party packages and retains the two font notices and GSAP banners. The standalone prototype remained read-only.

#### Production bundle comparison

JavaScript bytes are measured before compression and with per-file gzip. Route totals include the shared entry and static JavaScript imports. Landing totals exclude deferred optics and scroll chunks. The like-for-like build omits Supabase configuration, as did the recorded original baseline. The configured measurement uses placeholder public endpoints and a synthetic publishable key.

| Output | Original raw / gzip | Phase 7 like-for-like raw / gzip | Phase 7 configured raw / gzip |
| --- | ---: | ---: | ---: |
| Shared JavaScript | 311,024 / 95,797 | 281,187 / 89,650 | 511,773 / 150,335 |
| Landing initial JavaScript | 311,024 / 95,797 | 294,339 / 95,079 | 524,925 / 155,766 |
| Login initial JavaScript | 311,024 / 95,797 | 298,102 / 95,820 | 528,688 / 156,505 |
| Detail initial JavaScript | 311,024 / 95,797 | 303,385 / 97,619 | 533,971 / 158,303 |
| All emitted JavaScript | 311,024 / 95,797 | 1,440,225 / 423,240 | 1,670,811 / 483,929 |
| All emitted CSS | 16,494 / 3,708 | 51,705 / 14,476 | 51,705 / 14,476 |

The configured shared entry includes the Supabase SDK used for session restoration. The separate landing-only lens and scroll chunks are about 256 and 53 kB gzip. The lens and configured entry trigger Vite's size advisory. The module graph and clean browser route loads confirmed the animation chunks stay out of login and workspace. The build excludes the unused `stats-gl` branch and its second Three.js copy.

#### Manual deployment and rollback

1. Clear the rights questions, run `npm ci`, `npm audit --omit=dev` and the release checks on a network-enabled build host, and retain the last known-good frontend artifact, immutable commit or container tag and matching public build settings.
2. Configure the Render static frontend to build with `VITE_APP_MODE=live`, `VITE_API_BASE_URL` pointing at the HTTPS API origin, and matching `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`. Docker/Nginx can leave `VITE_API_BASE_URL` empty for same-origin `/api/` proxying. Preserve the SPA fallback to `index.html`. Use the existing backend deployment settings in `render.yaml`, set `FRONTEND_ORIGIN` to the exact frontend origin, and keep database, storage, MCP and provider secrets on their server services. [Render SPA rewrites](https://render.com/docs/redirects-rewrites)
3. Set the Supabase Site URL and allowlist the exact frontend-origin `/login` and `/login?intent=recovery` URLs. Configure production SMTP and test both email deliveries with a disposable staging account. Smoke test token refresh, protected reloads, cross-origin API connectivity, completed live investigations, authenticated downloads, and sign-out. Run Compose build/up and direct-route smoke checks where Docker is available. [Supabase redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls) · [Supabase SMTP](https://supabase.com/docs/guides/auth/auth-smtp)
4. Roll back the frontend to the retained artifact or rebuild the retained commit with its matching configuration. Restore the previous static version or switch Nginx to the retained image tag, then verify the root, protected deep link, auth, and API health. The frontend rollout introduces no database migration, so this rollback leaves current backend services and data in place.

## 5. Backend Reliability, Security & Deployment Hardening (Audit Phase 1)

Scoped to backend reliability, security, and deployment configuration defects from reference commit `ca3e814bc251e932c478b7e03e1095eb0496bec8`. Zero frontend files, ML model weights, local databases, or Git history were modified.

- [x] **Task 1 — Production configuration:** Added `DEMO_AUTH_SECRET` to `verilens-worker-and-mcp` in `render.yaml` (via `fromService` referencing `verilens-api`) and added `DEMO_AUTH_SECRET` across `migrate`, all five `mcp-*` services, and `worker` (plus `env_file` and `MCP_INTERNAL_AUTH_SECRET` on `migrate`) in `docker-compose.yml`, keeping production validation invariants strict. Static YAML parsing and `Settings` validation passed; live Docker/Render execution was not run due to absent tooling/credentials.
- [x] **Task 2 — PDF subprocess reliability:** Rewrote `_extract_pdf_bounded_process` in `backend/mcp_servers/web_research/server.py` to drain the multiprocessing pipe with a monotonic deadline before calling `proc.join()`, preventing pipe deadlocks on payloads exceeding OS pipe buffers while preserving hard `proc.kill()` termination, `BaseException` cleanup, and all five configurable defaults (`20 MB`, `60 s`, `100 pages`, `200,000 chars`, `2` concurrent subprocesses via loop-scoped semaphore).
- [x] **Task 3 — Timeout coordination:** Added operation-specific settings in `backend/app/config.py` (`HTTP_FETCH_TIMEOUT_SECONDS=15`, `LLM_TIMEOUT_SECONDS=25`, `MCP_TOOL_TIMEOUT_SECONDS=45`, `MCP_WEB_FETCH_TIMEOUT_SECONDS` defaulting to `http_fetch + pdf_extract + 15 = 90s`, `PDF_MAX_CONCURRENT=2`, cooperative `JOB_TIMEOUT_SECONDS=180`), wired timeouts into `web_research`, `fact_check`, `TavilyClient`, `llm.py`, and `mcp_client.py` (with scope token lifetime scaled to exceed call timeout), removed blind retries on `TimeoutError`, and recorded per-source fetch/index warnings in `research_node` so individual source failures never abort an investigation.
- [x] **Task 4 — Worker lease & heartbeat reliability:** Added `renew_job_lease()` and attempt-token fencing in `JobService` (`finalize_job` checks `worker_id`, `status == running`, and `expected_attempt`), plus a dedicated-session background `_LeaseHeartbeat` thread in `InvestigationWorker` renewing every `lease_seconds / 3`, detecting lost leases and deleted/canceled jobs, aborting stale writes (`LeaseLostError`), and cleaning up heartbeat threads in `finally:` on completion, failure, or cancellation.
- [x] **Task 5 — SSRF & DNS rebinding protection:** Added `_PinnedPublicNetworkBackend` and `_PinnedPublicTransport` (`trust_env=False`, `max_keepalive_connections=0`) in `backend/app/services/url_safety.py` to pin TCP connections strictly to validated public IP literals while keeping original hostnames for HTTP `Host`, TLS SNI, and certificate verification; added obfuscated IPv4 literal rejection (`socket.inet_aton`), fail-closed unpinned lookups, and Unix socket rejection; preserved hop-by-hop redirect revalidation and legitimate public PDF/HTML fetching.
- [x] **Task 6 — Complete investigation data deletion:** Added `ArtifactPurgeTask` ORM model and Alembic migration `b2c3d4e5f6a7_artifact_purge_tasks.py` (no FK to `investigations` so tasks survive deletion), set `CHROMA_PURGE_VIA_WORKER="true"` on `verilens-api` in `render.yaml`, atomically enqueued purge tasks inside the delete transaction, drained pending purges in `InvestigationWorker` with `SKIP LOCKED` and exponential backoff, surfaced aggregate `pending_artifact_purges`/`failed_artifact_purges` in `/api/v1/admin/metrics`, and added row-locked cancellation/deletion guards in `index_evidence`, `save_verified_evidence`, and `generate_report` to prevent post-deletion artifact recreation.

## 6. ML Reasoning, Retrieval, Abstention & Evaluation Hardening (Audit Phase 2)

Preserves all Phase 1 changes and existing ML models/weights without fine-tuning, upgrades, or frontend changes.

- [x] **Task 1 — Reproducible baseline:** Ran all 5 evaluation scripts against real cached model weights (`HF_HUB_OFFLINE=1`, no fallbacks) and recorded immutable HF snapshot SHAs (`all-MiniLM-L6-v2`: `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, `DeBERTa-v3-base-mnli-fever-anli`: `6f5cf0a2b59cabb106aca4c287eed12e357e90eb`, `umm-maybe/AI-image-detector`: `c7e223baf11bc40528af364ba7bdea030ef42f9e`).
- [x] **Task 2 & 3 — Abstention, auxiliary NLI & deterministic verifier:** Removed curve-fitted `"X only"` absence wildcards and `old_context_phrases`; added semantic relevance and NLI confidence floors (`0.25`, `0.55`); added domain-agnostic auxiliary DeBERTa NLI checks for `misleading_context` and conflicting `partially_supported` evidence; enforced symmetric NLI consistency and duplicate-proof corroboration (`origin_group` + `content_hash`) in `verifier_node`; strengthened `ANALYSIS_PROMPT`. On frozen `heldout_v2_benchmark.json` (60 cases), `final_verifier` improved from `0.6000` → **`0.8500`** accuracy (`0.8512` macro F1), **`1.0000`** correct abstention (`0.0000` false contradiction on insufficient), `0.7500` misleading-context recall, and `0.7500` partially-supported recall.
- [x] **Task 4 — RAG retrieval & locators:** Reused `chunk_text_with_offsets()` in `knowledge/server.py` (fixing repeated-chunk offsets), filtered stopwords in lexical overlap, collapsed normalized near-duplicates, preserved `semantic_score`, and added origin-group diversity promotion. Frozen `heldout_v2` retrieval reached `R@3=1.0`, `R@5=1.0`, `MRR=1.0`, `nDCG@5=0.9923` with `Hybrid + Diversity`.
- [x] **Task 5 — Evaluation methodology:** Created separate `dev_benchmark.json` (48 cases) and frozen `heldout_v2_benchmark.json` (60 verdict cases, 30 NLI pairs, 24-doc / 12-query retrieval corpus) while keeping `heldout_benchmark.json` untouched; upgraded `evaluate_verdicts.py`, `evaluate_nli.py`, `evaluate_retrieval.py`, and `evaluate_images.py` to separate `_demo_analyze_claim`, `verifier_node`, standalone NLI, retrieval, citation-ID validity, and semantic grounding.
- [x] **Task 6 — Image forensics honesty:** Marked `image_classifier_calibration.json` as empirically unvalidated (`validated: false`), fixed word-boundary matching for `"ai"` in `_is_synthetic_label()`, and surfaced `calibrated=false`, `experimental=true`, and `calibration_status="unvalidated"` from both `images.py` and `image_forensics/server.py`.
- [x] **Task 7 — Reproducibility & fallback safety:** Added `resolve_cached_hf_revision()` and `get_embedding_model_metadata()`, kept Chroma `index_revision` backward-compatible, closed the silent `ImportError` hash-embedding fallback in `knowledge/server.py` for `live`/`production` mode, and added `test_phase2_ml_hardening.py`.

## 7. Release Verification (Audit Phase 3) & Documentation / Portfolio Prep (Phase 4)

- [x] **Phase 3 — Release verification:** Confirmed `HEAD` (`ca3e814bc251e932c478b7e03e1095eb0496bec8`), empty `frontend/` diff, clean backend `ruff`/`mypy`/`pytest` (68 passed prior to PDF fix; final full rerun executed in Phase 4), frontend `npm ci`/`lint`/`test` (48 passed)/`build`/`npm audit` (0 vulnerabilities), isolated DB migrations (`b2c3d4e5f6a7`), offline ML evaluation reproduction (`heldout_v2` `final_verifier`: 85.00% acc / 85.12% macro F1 / 100% abstention), isolated demo E2E (8/8 checks OK; Windows Chroma mmap teardown note), and added daemon pipe-reader thread fix for PDF mid-frame stalls with regression test.
- [x] **Phase 4 — Documentation & portfolio preparation:** Rewrote `README.md`, created `docs/INTERVIEW_GUIDE.md`, updated `AGENTS.md`, `docs/architecture.md`, `docs/security.md`, `docs/demo.md`, `evaluation/README.md`, and `IMPLEMENTATION_PLAN.md` to reflect the 7-node LangGraph workflow, 5 FastMCP servers, timeout/heartbeat/purge hardening, honest ML limits, asset provenance status, and absent `PRD.md`. No screenshots committed (documented in `README.md` for manual owner capture). No top-level `LICENSE` added without owner authorization.

