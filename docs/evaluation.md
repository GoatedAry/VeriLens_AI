# VeriLens AI — Evaluation Report

**Evaluation Date:** 2026-12-18  
**Hardware / Runtime:** Windows x86_64, CPU execution (`torch==2.16.0`, CUDA unused), Python 3.12.16  
**Dataset:** Frozen held-out fixture snapshot (`evaluation/datasets/heldout_benchmark.json` + 50 held-out cases in `evaluation/evaluate_verdicts.py`).  
**Important Note:** These metrics measure controlled held-out fixture data and local ML components (`sentence-transformers/all-MiniLM-L6-v2`, `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli`, `easyocr==1.7.2`) without live Groq LLM or live web search calls.

## Measured Results vs. PRD §15 Targets

| Metric | PRD Target | Measured Value | Sample Size | Notes & Gaps |
|---|---|---|---|---|
| Claim extraction F1 | ≥ 0.85 | **1.0000** (P=1.0, R=1.0) | 5 multi-sentence inputs (8 claims) | Measured with deterministic demo extractor (`extract_claims`). Live Groq LLM extraction F1 was not benchmarked (requires `GROQ_API_KEY`). |
| Evidence retrieval Recall@5 | ≥ 0.80 | **1.0000** (semantic) vs **0.6875** (lexical) | 8 queries / 10 passages | Measured with `sentence-transformers/all-MiniLM-L6-v2@dim384` in ChromaDB (`hnsw:space=cosine`). |
| NLI macro F1 | ≥ 0.80 | **0.9327** | 15 labeled pairs | Real `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli`. Per-label F1: entailment `0.9091`, contradiction `1.0000`, neutral `0.8889`. Confusion matrix: 1 entailment misclassified as neutral. |
| Citation validity | 100% | **1.0000** (50 / 50) | 50 cases | Verifier deterministically rejects any `evidence_id` not owned by the investigation. |
| End-to-end verdict accuracy | ≥ 0.80 | **0.7200** (36 / 50) | 50 cases (10 per label) | **Below 0.80 target — honest gap:** DeBERTa MNLI predicted `contradiction` rather than `neutral` on 9 of 10 `insufficient_evidence` passages phrased with negative absence statements (e.g. `"makes no mention of"`), yielding `correct_abstention_rate = 0.10`. Overall abstention rate `0.10`. |
| End-to-end NLI+Verifier latency | Median < 30 s | **p50 = 1.06 s**, **p95 = 1.14 s** | 50 warm CPU cases | Measures NLI + grounded analyzer latency per case excluding network search/cold model load. |
| Cross-tenant security suite | 0 leaks | **0 successful accesses** | `tests/security/test_security_suite.py` + `test_phase2_mcp_protocol.py` | Verified API, upload, Chroma vector index, MCP scope, and deletion purge isolation. |
| Image OCR & synthetic classifier | Honest reporting | OCR conf **0.7733**; classifier **`not_evaluated`** | 1 synthetic fixture image | `easyocr==1.7.2` extracted `"Metro bus fare $2.25"` (`phash=9919e6e61919e2e6`). `ENABLE_IMAGE_CLASSIFIER=false` until GenImage calibration evaluation is executed. |

## Reproducing Measurements
```powershell
backend\.venv\Scripts\python.exe evaluation\evaluate_claims.py
backend\.venv\Scripts\python.exe evaluation\evaluate_retrieval.py
backend\.venv\Scripts\python.exe evaluation\evaluate_nli.py
backend\.venv\Scripts\python.exe evaluation\evaluate_verdicts.py
backend\.venv\Scripts\python.exe evaluation\evaluate_images.py
```
