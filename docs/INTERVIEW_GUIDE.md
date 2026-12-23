# VeriLens AI — ML & AI Engineering Interview Guide

This guide prepares you to explain VeriLens AI clearly in undergraduate ML engineering, applied NLP, and AI systems interviews. Every claim matches the actual repository implementation and verified benchmark results.

## 1. Elevator Pitch: What VeriLens AI Does

VeriLens AI is an evidence-grounded misinformation investigation platform. A user submits a text claim, public URL, or image. Rather than asking a single LLM to guess "true or false," the system decomposes claims, retrieves and deduplicates evidence through five isolated FastMCP servers, runs local MiniLM semantic retrieval and DeBERTa Natural Language Inference (NLI), applies a deterministic citation verifier, pauses for human review when ambiguous, and produces escaped HTML/PDF audit reports.

## 2. Why This Architecture Was Selected

- **Decoupled API, worker, and tools:** Long-running ML/web work runs inside `InvestigationWorker` rather than blocking FastAPI request handlers.
- **Explicit protocol boundaries (MCP):** Five independent `FastMCP` HTTP servers isolate web scraping, fact-check lookup, ChromaDB vector storage, image forensics, and database writes. The LLM never holds database credentials or secrets.
- **Deterministic guardrails around probabilistic models:** LLMs and NLI models propose stances and reasoning; a deterministic `verifier` node enforces citation existence, relevance/confidence thresholds, and independent-source counting.
- **Honest uncertainty:** Missing or unrelated evidence produces `insufficient_evidence` instead of guessing `contradicted`.

## 3. End-to-End Execution of an Investigation

1. User submits text, URL, or image via React SPA → FastAPI `/api/v1/investigations`.
2. FastAPI validates JWT (`owner_id`), validates uploads/URLs, persists the investigation, and enqueues a PostgreSQL job.
3. `InvestigationWorker` claims the job atomically with `SELECT ... FOR UPDATE SKIP LOCKED` and spawns a background `_LeaseHeartbeat` thread.
4. Worker runs the 7-node LangGraph `StateGraph` (`planner → claim_extraction → [human_review] → research → analysis → verifier → report`) checkpointed to PostgreSQL via `AsyncPostgresSaver`.
5. MCP calls carry short-lived HMAC-SHA256 `X-Verilens-Scope` tokens out-of-band.
6. Verifier validates citations, checks NLI consistency, optionally loops back to `research` (up to `max_additional_research = 2`), or triggers `human_review`.
7. Worker finalizes the DB row (fenced by `(worker_id, status == running, expected_attempt)`), and the user downloads JSON, HTML, or PDF reports.

## 4. Model Selection and Roles

### Why `all-MiniLM-L6-v2` for Embeddings?
- Produces compact 384-dimensional normalized cosine vectors suitable for fast CPU inference and small ChromaDB indexes.
- Strong paraphrase retrieval on our frozen v2 benchmark (`Recall@5 = 100%`, `nDCG@5 = 0.9927` semantic-only, `0.9923` hybrid+diversity), outperforming lexical baseline (`nDCG@5 = 0.8549`).
- **Trade-off:** Trained on general English pairs, so it does not perform cross-lingual matching or deep logical reasoning by itself.

### Why `DeBERTa-v3-base-mnli-fever-anli` for NLI?
- Fine-tuned upstream on MNLI, FEVER, and ANLI — specifically designed for premise-hypothesis entailment, contradiction, and neutrality classification.
- Runs locally on CPU with deterministic outputs (`{0: entailment, 1: neutral, 2: contradiction}`) and zero per-call API cost.
- Reused zero-shot for two auxiliary checks: `misleading_context` (on contradiction candidates) and `partially_supported` (only when conflicting evidence exists).
- **Trade-off:** 512-token context cap and ~2.4 s median CPU latency per verdict case.

### How Groq Contributes to Structured Reasoning
- Used only in `APP_MODE=live` (`llama-3.3-70b-versatile` by default) for structured claim extraction and synthesis reasoning.
- Outputs are schema-validated and cannot bypass `verifier_node` or invent unowned `evidence_id` values.
- **Honest note:** Live Groq latency and accuracy have not been benchmarked locally because no `GROQ_API_KEY` is configured.

## 5. How RAG Improves Evidence Retrieval

- Splits source documents into chunks with exact character offsets (`chunk_text_with_offsets`).
- Stores embeddings inside **per-investigation** ChromaDB collections so tenants cannot leak evidence across investigations.
- Combines semantic cosine similarity with stopword-filtered lexical overlap and collapses whitespace/case near-duplicates.
- Promotes the best passage from each distinct `origin_group` before adding secondary chunks from the same domain, preventing a single syndicated article from dominating the top-k results.

## 6. LangChain vs. LangGraph vs. MCP

| Layer | Role in VeriLens AI |
| --- | --- |
| **LangChain** | LLM abstraction (`ChatGroq`), structured output parsing, message formatting, and adapter integration. |
| **LangGraph** | Stateful, cyclic workflow orchestration (`StateGraph`), conditional edges, bounded retry loops, persistent PostgreSQL checkpointing (`AsyncPostgresSaver`), and `interrupt()`/`Command(resume=...)` human review. |
| **MCP (`FastMCP`)** | Standardized tool protocol exposing the five isolated tool servers over `streamable_http` with schema discovery and out-of-band HMAC authorization middleware. |

## 7. Human-in-the-Loop Verification

- When claims are ambiguous or evidence remains unresolved, `human_review` calls LangGraph's `interrupt()`.
- Because the graph uses `AsyncPostgresSaver`, state survives worker restarts without holding a thread or memory open.
- Submitting analyst clarification requeues the job and resumes the exact checkpoint via `Command(resume=...)`.

## 8. PostgreSQL vs. ChromaDB Responsibilities

- **PostgreSQL (source of truth):** Users/auth ownership, investigations, claims, evidence metadata, fact-check records, durable job queue/leases, LangGraph checkpoints, tool audit logs, and `artifact_purge_tasks`.
- **ChromaDB (derived index):** Normalized 384-d embeddings for fast approximate nearest-neighbor retrieval per investigation. Can always be rebuilt or purged from PostgreSQL state.

## 9. Authentication, Tenant Isolation & Security

- **Live auth:** Supabase JWT signature verification via `PyJWT` (JWKS RS256/ES256 or HS256), validating issuer, audience, expiry, and `sub`.
- **Tenant isolation:** `owner_id` enforced at API, repository, database, storage, Chroma, and MCP layers; unauthorized reads return `404`.
- **SSRF & DNS rebinding:** `_PinnedPublicNetworkBackend` resolves DNS once per redirect hop, blocks private/obfuscated IPs, pins TCP connections to validated IP literals, and keeps original hostnames for TLS SNI/certificate validation.
- **Deletion safety:** Split-filesystem deployments enqueue `artifact_purge_tasks` inside the delete transaction; the worker owning ChromaDB drains them with exponential backoff.

## 10. Background Job Processing

- Atomic claiming with PostgreSQL `FOR UPDATE SKIP LOCKED` prevents double execution.
- `_LeaseHeartbeat` renews leases every `lease_seconds / 3` on a dedicated DB session so long investigations are not reclaimed prematurely.
- Attempt-token fencing (`worker_id`, `status == running`, `expected_attempt`) prevents stale workers from overwriting newer results if a lease is lost.

## 11. Model Evaluation & Metrics

- **Why separate splits matter:** Legacy 50 was kept untouched, `dev_benchmark.json` (48 cases) guided error analysis, and `heldout_v2_benchmark.json` (60 verdict cases, 30 NLI pairs, 24-doc / 12-query retrieval corpus) was frozen before tuning.
- **Key verified offline results:**
  - Final verifier (`heldout_v2_frozen`, 60 cases): **85.00% accuracy**, **85.12% macro F1**, **12/12 (100%) correct abstention**, **0% false contradiction on insufficient evidence**, **100% citation-ID and relevance validity**.
  - Standalone NLI (`heldout_v2_frozen`, 30 pairs): **96.67% accuracy**.
  - Hybrid retrieval (`heldout_v2_frozen`, 12q / 24d): **Recall@5 = 100%**, **nDCG@5 = 0.9923**.
- **Crucial caveat:** These are **controlled benchmark** metrics, not general open-web misinformation accuracy.

## 12. Key Engineering Challenges & Trade-Offs

1. **Abstention vs. curve-fitting:** Removing brittle `"X ... only"` absence regexes lowered legacy-50 abstention (`0.90 → 0.50`) while raising frozen `heldout_v2` accuracy from `0.60 → 0.85` and `correct_abstention_rate` from `0.8333 → 1.0000`.
2. **PDF pipe deadlocks:** Waiting on `proc.join()` before draining stdout/pipes deadlocks on large PDFs. Solved with a daemon pipe-reader thread under a monotonic deadline and hard `proc.kill()`.
3. **Timeout coordination:** A 45 s MCP timeout previously conflicted with a 60 s PDF extraction allowance. Fixed with operation-specific timeouts (`MCP_WEB_FETCH_TIMEOUT_SECONDS = 90 s` default) distinct from the cooperative 180 s retry deadline.
4. **Split-filesystem deletion:** Render's API cannot mount the worker's local ChromaDB disk, solved via the PostgreSQL `artifact_purge_tasks` queue without introducing Redis/RabbitMQ.

## 13. Known Limitations

- Live external providers (Supabase, Groq, Tavily, Google Fact Check) are not yet verified end-to-end with production credentials.
- `umm-maybe/AI-image-detector` is experimental and unvalidated (placeholder `temperature=1.15`, `threshold=0.52`).
- Claim extraction F1 (`1.0`) reflects the deterministic demo extractor, not Groq.
- CPU cold-start loading of MiniLM can approach the 45 s default MCP timeout under heavy load.

## 14. Common Interview Questions & Concise Answers

1. **Why not just prompt GPT/Llama with web search?**
   Single-prompt pipelines conflate retrieval, stance classification, and citation generation, making hallucinations hard to catch. Separating them with NLI and a deterministic verifier enforces citation validity, independent-source counting, and explicit abstention.
2. **What prevents a model from citing a fake source ID?**
   `verifier_node` filters every citation against the investigation's persisted owned `evidence_id` set and drops fabricated IDs before final verdict assembly.
3. **How do you distinguish "missing evidence" from "contradicted"?**
   Absence of entailment is treated as `neutral`/`insufficient_evidence`, not contradiction. Contradiction requires a relevant passage (`>= 0.25`) with high NLI contradiction probability (`>= 0.55`).
4. **Why use `FOR UPDATE SKIP LOCKED` instead of Celery + Redis?**
   PostgreSQL is already required for relational data and LangGraph checkpoints. `SKIP LOCKED` plus heartbeats and attempt-token fencing gives durable queueing without adding a second stateful broker.
5. **How do you prevent DNS rebinding in URL fetching?**
   Resolve DNS once per redirect hop, validate every returned IP is public, pin the TCP dial to that validated IP literal, and keep the original hostname for HTTP `Host` and TLS SNI/certificate verification.
6. **What happens if a worker crashes or loses its lease mid-investigation?**
   Expired leases can be reclaimed by another worker. When the stale worker's heartbeat fails, it raises `LeaseLostError` and skips `finalize_job()`, while attempt-token fencing blocks conflicting writes in PostgreSQL.
7. **Is the synthetic image detector reliable?**
   No. Without a licensed held-out real-vs-synthetic calibration dataset, it is explicitly surfaced as `experimental=true` and `calibrated=false`, never as proof of authenticity or manipulation.
8. **Why did you drop `legacy_50` abstention from 90% to 50%?**
   The old 90% relied on curve-fitted wildcard regexes (`cover|document|list|measure ... only`) that suppressed genuine factual refutations. Replacing them with principled NLI thresholds improved generalization on the frozen `heldout_v2` split (`0.60 → 0.85` accuracy).
