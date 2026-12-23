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

## ADR-007 — Frontend modernization foundation

**Status** Accepted in frontend modernization Phase 2.

The target remains a React Router SPA on Vite 7.3.8, Tailwind 3.4.19, and TypeScript 5.7.3. Preserve the six route URLs and keep Supabase and the API client above the route-specific view boundaries. Landing, auth, and workspace have separate route style scopes. Page modules load lazily, and workspace page chunks load after the existing session guard. The shared layout owns the route loading state.

Use scoped CSS custom properties for surface hierarchy, typography, spacing, radii, focus, and semantic status. Load the prototype’s local Inter and Newsreader faces with their license notices. Keep legacy visuals active until each screen’s port. Shared controls use native elements, and tabs support keyboard navigation and carry explicit relationships to their panels. Reduced-motion users receive a static loading indicator and controls without transitions.

Pin the prototype’s versions of Three.js, React Three Fiber, Drei, GSAP, and Lenis. The current product build contains none of their modules. In Phase 3, keep heading and navigation rendering independent of WebGL, load landing motion from the landing route, and preserve the poster for mobile, reduced motion, data-saving mode, and unavailable WebGL. Drei’s transitive `stats-gl` installs Three.js 0.170.0 alongside the application’s 0.188.0. Verify that the unused `stats-gl` path and second Three.js copy are absent from the emitted landing chunks. The installed tree resolves one React and React DOM version.

### Authentication decisions for Phase 4

- Preserve the existing Supabase email/password flow and the API’s server-verified session and account identity.
- Complete password recovery, including the new-password state after a valid recovery redirect.
- Hide Apple sign-in unless explicitly configured and tested. Enable Google sign-in after provider configuration and successful callback testing.
- Hide Remember me until its persistence behavior is implemented and tested.
- Preserve demo authentication only in explicitly configured demo environments. Remove the prototype’s simulated authentication and investigation handlers from the production build.

### Redistribution gate

The copied Inter and Newsreader font files are covered by SIL OFL 1.1 and ship with both included notices. The lockfile identifies Three.js, Fiber, Drei, and Lenis as MIT. The application’s Lucide package is ISC, with additional notices in its upstream license. GSAP uses its Standard License, which allows implementation in web applications subject to its terms and requires retaining proprietary notices. Review shipped transitive packages and preserve the notices for the actual Phase 3 bundle. [SIL OFL FAQ](https://openfontlicense.org/ofl-faq/) · [Lucide license](https://lucide.dev/license) · [GSAP Standard License](https://gsap.com/community/standard-license/)

The reference has no overall license or provenance record for the Vesper component, lens poster, ribbon background, favicon, and optical artwork or shader. Confirm rights for any third-party material before production redistribution. Confirm provider branding requirements if enabling OAuth. These materials were kept in the read-only prototype during Phase 2, apart from the separately licensed fonts.

## ADR-008 — Cinematic landing integration

**Status** Accepted in frontend modernization Phase 3.

The public landing owns its full-screen layout inside the existing SPA. It uses the shared typography and palette tokens with the reference layout, artwork, and scoped styles. Signed-out investigation links pass the existing creation route as the login return destination. Signed-in links open the creation form or dashboard. Product copy describes the current evidence workflow and the limits of its source timeline. The prototype’s local checklist was excluded.

Load GSAP and Lenis from the landing route and the Three.js renderer from a separate conditional import. Use the original Drei orthographic camera module directly so the build can exclude the unused `stats-gl` branch. The landing owns the effects, listeners, renderer, and opt-in audio lifecycles. The static poster is available throughout initialization and on mobile, reduced motion, data saver, unavailable WebGL, and context loss. The build retains upstream license banners. Confirm artwork provenance and complete redistribution review before production release.

## ADR-009 — Vesper authentication and session verification

**Status** Implemented in frontend modernization Phase 4. Staging Supabase verification is pending.

Use the original Vesper optics, scoped styles, and ribbon asset with the shared fonts. Email sign-in and registration use Supabase. Google, Apple, Remember me, and prototype simulation controls are omitted. Browser demo mode requires explicit configuration, keeps the existing demo endpoint and disclosure, and verifies the demo session through `/me`. The development Compose frontend uses the same configured mode as its API.

Follow the Supabase SDK’s existing session storage and subscribe to session events for restoration, refresh, and sign-out. The workspace receives only a bearer and profile verified by `/api/v1/me`. A same-account refresh can keep the existing verified view mounted until the replacement token is verified. Account and mode mismatches fail closed. Sign-out rejection is visible and preserves the existing session so the user can try again.

Scope the existing Supabase email callbacks to `/login` and remove callback credentials from the URL after handling. A recovery session can survive reload while the app keeps it out of the workspace. Updating the password requires a backend-verified profile and the still-current Supabase recovery session. Post-login navigation accepts known workspace paths and preserves their query and fragment. The frontend build rejects secret and service-role keys and URLs containing embedded credentials. [Supabase auth events](https://supabase.com/docs/reference/javascript/auth-onauthstatechange) · [Password recovery](https://supabase.com/docs/reference/javascript/auth-resetpasswordforemail) · [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys)

## ADR-010 — Workspace shell and submission retries

**Status** Accepted in frontend modernization Phase 5.

Use the shared design tokens and primitives for the authenticated shell, dashboard, new investigation, and settings routes. Retain the existing investigation detail component inside a light workspace surface until its scheduled redesign. History search continues to operate on the fetched results, with status and input-type filters passed to the existing API. Account and capability values come from the verified profile.

Keep the form drafts in memory while switching input tabs. A duplicate-submit guard protects the active operation. Retry an unchanged create payload with its original idempotency key and reuse a successful image upload if creation fails. If the API reports the upload missing, retry starts a fresh upload. Preview URLs are revoked on replacement or exit. Retry state is scoped to the open form and does not survive reload. The existing backend limits and upload-before-create contract remain in force.

## ADR-011 — Investigation detail, progress polling, and protected files

**Status** Accepted in frontend modernization Phase 6.

Render the five investigation panels with the shared dark workspace primitives. Place execution history alongside the results on desktop and below them on smaller screens. Show the recorded verdict, verification status, and uncertainty. The current API exposes no numeric verdict confidence. Evidence stance and claim association come from persisted evidence IDs. The timeline retains the API’s qualification and identifies sources with unknown publication dates.

For queued and running cases, request new events after the last sequence and wait for each cycle to finish before scheduling another. Reload the detail and panels when progress changes or a read needs retrying. Serialize clarification and cancellation with refreshes, and stop polling while review is pending or the case is terminal. Recoverable section errors keep previously loaded results available. Access errors clear the displayed case. Changes to the investigation, account, or bearer end the previous request scope.

Keep previews and exports behind the existing bearer-authenticated endpoints. Reject redirects on protected files, allow JPEG, PNG, and WebP for inline previews, and permit only credential-free HTTP and HTTPS citation links. Render report JSON as text and download the existing HTML and PDF bytes as files. Abort pending reads and release temporary preview and download URLs when their owning scope closes.

## ADR-012 — Local sign-off and production release gate

**Status** Phase 7 local verification complete. Production release blocked.

Use the existing Render static SPA rewrite or Docker/Nginx fallback and API proxy. The only image-context change excludes host dependencies, incremental build files, local environment files and generated output. Browser builds take only public Vite settings. Keep the prior frontend artifact or image and its build settings available. If the rollout fails, restore that frontend version and verify a protected deep link, sign-in and the API health endpoint against the existing backend. Retain the existing database and storage.

The browser ran the bundled Supabase SDK against mocked HTTP and the investigation workflows against real isolated demo services. Production sign-off requires a network-enabled clean install and dependency advisory scan, staging Supabase confirmation and recovery email delivery, session verification, a completed live provider investigation, and deployment smoke checks. Validate Docker and Nginx on a host with those tools. The build graph keeps the landing-only animation modules out of authentication and workspace routes. The live-configured entry includes the Supabase SDK, so its size is reported separately from the original unconfigured baseline.

The distribution includes the installed runtime package notices, Fiber's tagged MIT attribution, the Inter and Newsreader OFL notices, and the preserved GSAP banners. The approved prototype's Vesper component, ribbon art, lens poster, favicon and shader still need provenance and redistribution confirmation. [Fiber tagged license](https://github.com/pmndrs/react-three-fiber/blob/v9.8.2/LICENSE) · [GSAP Standard License](https://gsap.com/standard-license/)

## ADR-013 — Backend Hardening: Timeouts, Leasing, DNS Pinning & Cross-Service Purge

**Status** Accepted (Backend Audit Phase 1).

- **Production configuration parity:** Keep `Settings.validate_security_invariants()` strict in `production` (never relax default-secret rejection). Supply `DEMO_AUTH_SECRET` to `verilens-worker-and-mcp` via `fromService` in `render.yaml` and across all backend services in `docker-compose.yml` so every service importing `get_settings()` satisfies identical production invariants.
- **PDF subprocess pipe handling:** Drain `parent_conn` before `proc.join()` under a monotonic deadline so payloads up to `PDF_MAX_TEXT_CHARS=200,000` cannot deadlock OS pipe buffers, while keeping `proc.kill()` + reap cleanup and loop-scoped concurrency cap (`PDF_MAX_CONCURRENT=2`).
- **Hard timeouts vs. cooperative deadlines:**
  - *Hard timeouts* abort the specific operation: `HTTP_FETCH_TIMEOUT_SECONDS` (15s per-phase `httpx.Timeout` inactivity limit between chunks, not a total wall-clock fetch deadline), `PDF_EXTRACT_TIMEOUT_SECONDS` (60s hard subprocess kill timeout), `LLM_TIMEOUT_SECONDS` (25s), `MCP_TOOL_TIMEOUT_SECONDS` (45s), and `MCP_WEB_FETCH_TIMEOUT_SECONDS` (defaults to `http_fetch + pdf_extract + 15 = 90s` for `fetch_article`/`extract_article_metadata` so MCP never cancels an in-flight 60s PDF extraction prematurely). `ScopedMcpToolkit.call_tool` does not blindly retry `TimeoutError`, and MCP scope tokens expire at `max(120, int(call_timeout) + 30)`.
  - *Cooperative deadlines* (`JOB_TIMEOUT_SECONDS`, raised from 90s to 180s) are stored as `deadline_iso` and consulted between research retry passes in `verifier_node`; they do **not** impose a restrictive hard kill on an active investigation. Individual source failures append warnings and do not abort the investigation.
- **Worker lease heartbeat & fencing:** Renew active job leases on a dedicated short-lived DB session inside a daemon thread (`lease_seconds / 3` interval). Use `(worker_id, status == running, attempts)` as a fencing token in `renew_job_lease()` and `finalize_job()`. When a lease is lost or the job/investigation is deleted mid-flight, stop heartbeating, abort execution via `LeaseLostError`, and skip `finalize_job()` so stale workers cannot overwrite newer state. Always join/clean up the heartbeat thread in `finally:`.
- **IP-pinned SSRF protection:** Replace double-lookup validation with `_PinnedPublicNetworkBackend` + `_PinnedPublicTransport` (`trust_env=False`, `max_keepalive_connections=0`). Resolve DNS once per redirect hop, validate all returned IPs (plus obfuscated IPv4 literals via `socket.inet_aton`), pin TCP dials strictly to validated public IP literals, and preserve the original hostname for HTTP `Host`, TLS SNI, and certificate verification.
- **Durable cross-service deletion:** Because Render's `verilens-api` cannot mount `verilens-worker-and-mcp`'s `/data/chroma` disk, PostgreSQL is the sole shared durable coordination channel. Add `artifact_purge_tasks` (migration `b2c3d4e5f6a7`, deliberately without an FK to `investigations`) enqueued atomically inside the delete transaction. Set `CHROMA_PURGE_VIA_WORKER="true"` on `verilens-api` in `render.yaml`; the worker drains pending tasks with `SKIP LOCKED` and exponential backoff, and `/api/v1/admin/metrics` reports aggregate `pending_artifact_purges` and `failed_artifact_purges`. Row-locked checks in `index_evidence`, `save_verified_evidence`, and `generate_report` block post-deletion/post-cancellation artifact recreation without touching unrelated investigations, uploads, or model caches.

## ADR-014 — Principled NLI Abstention, Verifier Fencing & Evaluation Separation

**Status** Accepted (Phase 2 ML & Evaluation Hardening).

- **Remove curve-fitted wildcard absence regexes:** Drop `cover|document|list|measure ... only` from `_ABSENCE_PATTERNS` and drop `old_context_phrases` from `_has_misleading_context_signal` because they matched legacy benchmark phrasing while silently suppressing genuine factual `"X only"` refutations. Retain only unambiguous epistemic-silence patterns alongside semantic relevance and NLI confidence floors (`MIN_STANCE_RELEVANCE=0.25`, `MIN_NLI_PROBABILITY=0.55`).
- **Zero-shot auxiliary DeBERTa NLI:** Reuse the already-cached `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli@6f5cf0a2b59c` for two domain-agnostic auxiliary checks rather than adding new model weights:
  - *Context mismatch* (`CONTEXT_MISMATCH_HYPOTHESIS`, threshold `0.60`): invoked only on `contradiction` candidates; cleanly separated `misleading_context` from direct `contradicted` (`0.29` max vs `0.80` min on dev; `10/12` recall, `1.0` precision on frozen `heldout_v2`).
  - *Partial/attributed support* (`PARTIAL_SUPPORT_HYPOTHESIS_TEMPLATE`, threshold `0.60`): invoked only when another passage directly contradicts the claim and a `neutral` passage has relevance `>= 0.45`, preventing false positives on standalone `insufficient_evidence`.
- **Verifier symmetry & duplicate-proof corroboration:** Enforce symmetric NLI consistency (`contradicts` vs `entailment` downgraded to `context`; `neutral` without auxiliary partial support cannot substantiate a verdict), strip fabricated IDs even when `context_conflicts` is set, gate on semantic relevance + NLI probability, and count independent corroborating sources by `min(len(origin_groups), len(content_hashes))`.
- **RAG hygiene without new models:** Reuse `chunk_text_with_offsets()` inside `knowledge/server.py` (fixing repeated-chunk offset calculation), close the silent `ImportError` hash-embedding fallback in `live`/`production`, filter stopwords in lexical overlap, collapse whitespace/punctuation near-duplicates, preserve `semantic_score`, and promote the best chunk per distinct `origin_group` before secondary chunks.
- **Image classifier honesty:** Treat `image_classifier_calibration.json` parameters (`temperature=1.15`, `threshold=0.52`) as unvalidated placeholders (`calibrated=false`, `experimental=true`, `calibration_status="unvalidated"`) until a licensed held-out real-vs-synthetic evaluation dataset (`validated=true`, `sample_size >= 50`, `validation_dataset`) exists. Resolve immutable HF snapshot SHAs from local cache (`resolve_cached_hf_revision`) while keeping Chroma `index_revision` (`sentence-transformers/all-MiniLM-L6-v2@dim384`) backward-compatible.
- **Separate frozen splits:** Keep `dev_benchmark.json` (48 cases) strictly separate from frozen `heldout_v2_benchmark.json` (60 verdict cases, 30 NLI pairs, 24-doc / 12-query retrieval corpus) and legacy `heldout_benchmark.json`. Report `_demo_analyze_claim`, `verifier_node`, standalone NLI, retrieval, and claim extraction separately, distinguishing citation-ID validity from semantic grounding.
