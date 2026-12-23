# VeriLens AI — Security & Privacy Architecture

## Authentication & Tenant Isolation
- **Live Mode:** Validates Supabase bearer JWT cryptographic signatures (JWKS RS256/ES256 or HS256 secret), issuer, audience, expiry, and `sub` via `PyJWT`. Never uses unverified claims or client-supplied `owner_id` / `role`.
- **Demo Mode Isolation:** `APP_MODE=demo` is strictly refused at startup when `APP_ENV=production`. Live mode never silently falls back to demo fixtures.
- **Repository & Cross-Tenant Rules:** Every PostgreSQL query scopes by `owner_id`; unauthorized reads return `404` to prevent resource enumeration.
- **Admin Role (FR-15):** `/api/v1/admin/metrics` exposes aggregate service counts only with zero access to private investigation inputs, claims, or evidence.

## Out-of-Band MCP Scoping
- Workers inject short-lived HMAC-SHA256 `X-Verilens-Scope` tokens (`actor_id`, `investigation_id`, `allowed_server`, `allowed_tools`, `exp`) out-of-band via `ToolCallInterceptor` headers (never via LLM prompts or tool arguments).
- All five FastMCP HTTP servers validate `X-Verilens-Scope` in `ScopeAuthMiddleware` before executing any tool and re-verify `investigation_id` / `owner_id` against PostgreSQL and ChromaDB metadata filters.

## SSRF, Upload, XSS & Prompt-Injection Controls
- **SSRF & DNS Rebinding (`backend/app/services/url_safety.py`):** Restricts to `http`/`https`, ports `80`/`443`, blocks embedded credentials, local hostnames, obfuscated IPv4 literals (`socket.inet_aton`), Unix sockets, loopback, RFC1918 private, link-local, CGNAT, multicast, and IPv4-mapped IPv6 addresses. Uses `_PinnedPublicNetworkBackend` + `_PinnedPublicTransport` (`trust_env=False`, `max_keepalive_connections=0`) to resolve DNS once per hop, pin TCP dials to validated public IPs, and preserve original hostnames for `Host`, TLS SNI, and certificate checks; validates every redirect hop manually (`<= 5` hops).
- **PDF Subprocess Safety (`backend/mcp_servers/web_research/server.py`):** Extracts PDFs in an isolated multiprocessing subprocess (`20 MB`, `60 s`, `100 pages`, `200,000 chars`, `PDF_MAX_CONCURRENT=2`) using a daemon pipe-reader thread under a monotonic deadline with hard `proc.kill()` cleanup to prevent pipe deadlocks and mid-frame stalls.
- **Uploads (`backend/app/services/storage.py`):** Checks JPEG/PNG/WebP magic bytes, decodes with Pillow (`<= 10 MB`, `<= 20 MP`), generates non-guessable owner-scoped object keys, and strips sensitive EXIF (GPS/serial tags) from analysis summaries.
- **XSS & PDF Safety (`backend/app/services/reports.py`):** Escapes all dynamic text/URLs with `html.escape(..., quote=True)` in HTML reports and `xml.sax.saxutils.escape` in local ReportLab PDF rendering without fetching remote assets.
- **Prompt Injection:** Untrusted webpage, OCR, and user text are delimited as data; LLM prose cannot execute tools or pass `verifier_node` with unowned `evidence_id` values.
- **Durable Deletion Purge:** `DELETE /api/v1/investigations/{id}` atomically enqueues an `artifact_purge_tasks` row (no FK to `investigations`, migration `b2c3d4e5f6a7`) to delete database rows, Chroma vector collections, and LangGraph PostgreSQL checkpoint artifacts. Split-filesystem deployments (`CHROMA_PURGE_VIA_WORKER=true`) drain purge tasks in `InvestigationWorker` with `SKIP LOCKED` and exponential backoff.
- **Worker Lease & Heartbeat Fencing:** `InvestigationWorker` renews active leases every `lease_seconds / 3` on a dedicated DB session and fences writes with `(worker_id, status == running, expected_attempt)` to prevent stale workers from overwriting newer state.
