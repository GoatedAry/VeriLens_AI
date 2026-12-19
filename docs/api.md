# VeriLens AI — REST API Reference

Base prefix: `/api/v1`. All business endpoints require `Authorization: Bearer <jwt>` except `/health`, `/ready`, and development-only `/auth/demo-login`. Errors return structured JSON: `{"code": "...", "message": "...", "trace_id": "..."}`.

| Method & Path | Description | Status Codes |
|---|---|---|
| `GET /api/v1/health` | Liveness check (`status`, `mode`, `env`) | `200` |
| `GET /api/v1/ready` | PostgreSQL readiness check (no secrets) | `200`, `503` |
| `POST /api/v1/auth/demo-login` | Explicit demo JWT issuance (disabled in `live` & `production`) | `200`, `404` |
| `GET /api/v1/me` | Authenticated user profile and capability flags | `200`, `401` |
| `POST /api/v1/uploads` | Multipart JPEG/PNG/WebP upload (max 10 MB, 20 MP) | `201`, `401`, `413`, `422` |
| `GET /api/v1/uploads/{id}` | Owner-scoped upload metadata | `200`, `401`, `404` |
| `GET /api/v1/uploads/{id}/content` | Owner-scoped private image stream | `200`, `401`, `404` |
| `DELETE /api/v1/uploads/{id}` | Delete unreferenced upload | `204`, `401`, `404`, `409` |
| `POST /api/v1/investigations` | Validate & queue investigation (`text`, `url`, `image`) | `202`, `401`, `404`, `422`, `429` |
| `GET /api/v1/investigations` | Cursor-paginated owner-scoped list (`status`, `input_type`) | `200`, `401` |
| `GET /api/v1/investigations/{id}` | Status, stage, claims, limitations, pending review | `200`, `401`, `404` |
| `GET /api/v1/investigations/{id}/events` | Ordered safe progress events (`after_sequence`) | `200`, `401`, `404` |
| `GET /api/v1/investigations/{id}/claims` | Claims, verified verdicts, and linked evidence | `200`, `401`, `404` |
| `GET /api/v1/investigations/{id}/evidence` | Evidence records filtered by `claim_id` / `stance` | `200`, `401`, `404` |
| `GET /api/v1/investigations/{id}/timeline` | Chronological dated sources + unknown-date sources | `200`, `401`, `404` |
| `GET /api/v1/investigations/{id}/image` | OCR text, safe EXIF, pHash matches, classifier state | `200`, `401`, `404` |
| `POST /api/v1/investigations/{id}/review` | Submit clarification & resume paused checkpoint | `202`, `401`, `404`, `409` |
| `POST /api/v1/investigations/{id}/cancel` | Idempotent cancellation request | `202`, `401`, `404` |
| `GET /api/v1/investigations/{id}/report` | Persisted structured report JSON | `200`, `401`, `404`, `409` |
| `GET /api/v1/investigations/{id}/report/download` | Escaped HTML or local PDF export (`?format=html\|pdf`) | `200`, `401`, `404`, `409`, `422` |
| `DELETE /api/v1/investigations/{id}` | Purge investigation, Chroma collection, and checkpoints | `204`, `401`, `404` |
| `GET /api/v1/admin/metrics` | Admin-only aggregate counts and service status | `200`, `401`, `403` |
