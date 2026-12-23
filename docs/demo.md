# VeriLens AI — Local Development & Demo Guide

## Prerequisites
- Backend Python 3.12 virtualenv at `backend\.venv\` (locked via `backend\requirements.lock`).
- Node.js 22+ and `npm` inside `frontend/`.
- Copy `.env.example` to `.env` (keep `APP_MODE=demo` for offline/fixture demonstration, or set `APP_MODE=live` with Supabase + Groq + Tavily + Fact-Check keys).

## Starting Services Locally (Windows PowerShell)
Run database migrations first:
```powershell
cd backend
.venv\Scripts\alembic.exe upgrade head
```

Start the five private MCP servers (separate terminals or background jobs):
```powershell
backend\.venv\Scripts\python.exe -m mcp_servers.web_research.server --port 8101
backend\.venv\Scripts\python.exe -m mcp_servers.fact_check.server --port 8102
backend\.venv\Scripts\python.exe -m mcp_servers.knowledge.server --port 8103
backend\.venv\Scripts\python.exe -m mcp_servers.image_forensics.server --port 8104
backend\.venv\Scripts\python.exe -m mcp_servers.investigations.server --port 8105
```

Start the FastAPI backend, durable worker, and Vite frontend:
```powershell
backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000
backend\.venv\Scripts\python.exe -m app.worker
cd frontend; $env:VITE_APP_MODE = "demo"; npm run dev
```

## Demo Walkthrough (`APP_MODE=demo`)
1. Open `http://localhost:5173`. Confirm the persistent `DEMO — fixture data mode active` banner is visible.
2. Sign in via Demo Access (`demo-analyst-1`).
3. **Supported Claim:** Submit `"Harbor District Utilities Authority commissioned a 12-megawatt solar microgrid pilot serving three public hospitals on April 2, 2026."` Observe real LangGraph stages, MCP `ToolAudit` execution, NLI scoring, corroborated sources, timeline, and HTML/PDF report download with `DEMO — fixture data` watermark.
4. **Contradicted Claim:** Submit `"The Metro Transit Board adopted a citywide free bus fare policy for all adult riders on March 10, 2026."` Observe contradiction evidence and fact-check lead.
5. **Human Review Interrupt & Resume:** Submit `"A city council announced that its bus network will become free next month."` Observe pause at `needs_review`, submit clarification, and verify checkpoint resumption.
6. **Abstention & Bounded Retry:** Submit an unverified claim (e.g. `"Zorgon Lunar Rail opened a helium depot in 2026."`) and observe max 2 additional research passes followed by `insufficient_evidence`.
7. **Image Upload & OCR:** Upload a PNG/JPEG containing text and verify EasyOCR text extraction, safe metadata stripping, perceptual hash matching, and explicit `not_evaluated` classifier status.
