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
- **SSRF (`backend/app/services/url_safety.py`):** Restricts to `http`/`https`, ports `80`/`443`, blocks embedded credentials, local hostnames, loopback, RFC1918 private, link-local, CGNAT, multicast, and IPv4-mapped IPv6 addresses; validates every redirect hop manually (`<= 5` hops) and caps body size at 2 MB.
- **Uploads (`backend/app/services/storage.py`):** Checks JPEG/PNG/WebP magic bytes, decodes with Pillow (`<= 10 MB`, `<= 20 MP`), generates non-guessable owner-scoped object keys, and strips sensitive EXIF (GPS/serial tags) from analysis summaries.
- **XSS & PDF Safety (`backend/app/services/reports.py`):** Escapes all dynamic text/URLs with `html.escape(..., quote=True)` in HTML reports and `xml.sax.saxutils.escape` in local ReportLab PDF rendering without fetching remote assets.
- **Prompt Injection:** Untrusted webpage, OCR, and user text are delimited as data; LLM prose cannot execute tools or pass `verifier_node` with unowned `evidence_id` values.
- **Deletion Purge:** `DELETE /api/v1/investigations/{id}` deletes database rows, Chroma vector collections, and LangGraph PostgreSQL checkpoint artifacts.
