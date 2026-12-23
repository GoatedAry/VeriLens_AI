# VeriLens AI — Evaluation Report

**Evaluation Date:** 2026-12-23 (Phase 2 ML & Evaluation Hardening)  
**Hardware / Runtime:** Windows x86_64, CPU execution (`torch==2.16.0+cpu`, CUDA unavailable), Python 3.12.16, `transformers==5.27.1`, `sentence-transformers==6.3.0`, `easyocr==1.7.2`, `chromadb==1.5.9`.  
**Inference Mode:** Real cached local ML weights with `HF_HUB_OFFLINE=1` (zero hash-embedding, lexical NLI, or mocked model fallbacks). No live paid Groq, Tavily, or Fact Check API calls were executed.

## Cached Model Identities & Immutable Snapshot Revisions

| Component | Model ID | Snapshot Commit SHA | Notes |
|---|---|---|---|
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` | 384-d normalized cosine vectors (`index_revision: sentence-transformers/all-MiniLM-L6-v2@dim384`). |
| NLI | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `6f5cf0a2b59cabb106aca4c287eed12e357e90eb` | `id2label`: `{0: entailment, 1: neutral, 2: contradiction}`, max 512 tokens. |
| Image Classifier | `umm-maybe/AI-image-detector` | `c7e223baf11bc40528af364ba7bdea030ef42f9e` | Swin (`id2label`: `{0: artificial, 1: human}`). **Experimental / unvalidated** (no held-out calibration dataset). |
| OCR | `easyocr==1.7.2` | Local EasyOCR weights | English reader on CPU. |

## Dataset Separation

- **`evaluation/datasets/heldout_benchmark.json`** (legacy v1): 5 claim inputs (8 claims), 10 retrieval passages / 8 queries, 15 NLI pairs; plus 50 legacy single-passage verdict cases in `evaluate_verdicts.py` (no `partially_supported` class). Retained untouched for before/after continuity.
- **`evaluation/datasets/dev_benchmark.json`** (v2 development): 48 balanced verdict cases across all 5 labels (`supported=10`, `contradicted=10`, `partially_supported=8`, `misleading_context=8`, `insufficient_evidence=12`). Used solely for error analysis and principled policy design.
- **`evaluation/datasets/heldout_v2_benchmark.json`** (v2 frozen held-out): Completely separate topics and phrasings from dev and legacy. Frozen before any policy/threshold changes:
  - 60 balanced verdict cases (`12` per label across all 5 verdict classes).
  - 30 standalone NLI pairs (`10` per label).
  - 24 retrieval passages (including paraphrased targets, hard distractors, near-duplicates, and contradictory sources) / 12 graded queries.

## Before vs. After Benchmark Comparison

### 1. Verdict Evaluation (Real MiniLM cosine + DeBERTa NLI + Auxiliary NLI)

| Split / Stage | Accuracy | Macro F1 | Weighted F1 | Correct Abstention | False Contra on Insuf | Misleading Context Recall | Partially Supported Recall | Citation-ID Validity | Citation Relevance | Latency p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Stale doc baseline (2026-12-18, legacy 50) | 0.7200 | n/r | n/r | 0.1000 | n/r | n/r | n/a | 1.0000 | n/r | 1.06 s / 1.14 s |
| Pre-Phase-2 working tree (legacy 50, old regex) | 0.8800 | n/r | n/r | 0.9000 | n/r | n/r | n/a | 1.0000 | n/r | 1.04 s / 1.14 s |
| **Post-Phase-2 `final_verifier` (legacy 50)** | **0.8000** | **0.7844** | **0.7997** | **0.5000** | **0.5000** | **0.8000** | n/a | **1.0000** | **1.0000** | **2.16 s / 2.46 s** |
| Pre-Phase-2 working tree (`dev` 48) | 0.7083 | n/r | n/r | 0.8333 | 0.1667 | 0.0000 | 0.6250 | n/r | n/r | n/r |
| **Post-Phase-2 `final_verifier` (`dev` 48)** | **0.9375** | **0.9413** | **0.9382** | **0.9167** | **0.0833** | **1.0000** | **0.8750** | **1.0000** | **1.0000** | **2.27 s / 3.18 s** |
| Pre-Phase-2 working tree (`heldout_v2` 60) | 0.6000 | n/r | n/r | 0.8333 | 0.1667 | 0.0000 | 0.5000 | n/r | n/r | n/r |
| **Post-Phase-2 `final_verifier` (`heldout_v2` 60)** | **0.8500** | **0.8512** | **0.8512** | **1.0000** | **0.0000** | **0.7500** | **0.7500** | **1.0000** | **1.0000** | **2.35 s / 3.96 s** |

> **Why legacy 50 abstention moved from `0.90` to `0.50`:** The pre-Phase-2 `_ABSENCE_PATTERNS` included brittle wildcards (`cover|document|list|measure ... only`) that matched 4 legacy `insufficient_evidence` sentences but silently destroyed genuine factual `"X only"` refutations (such as *"restricts plastic bags only; paper bags remain permitted"*). Removing those curve-fitted wildcards reduced legacy-50 score while raising frozen `heldout_v2` accuracy from **`0.6000` → `0.8500`**, `misleading_context` recall from **`0.0000` → `0.7500`**, `partially_supported` recall from **`0.5000` → `0.7500`**, and `correct_abstention_rate` from **`0.8333` → `1.0000`**.

#### Frozen `heldout_v2_benchmark.json` Per-Class Metrics (`final_verifier`, 60 cases)

| Class | Support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `supported` | 12 | 1.0000 | 0.7500 | 0.8571 |
| `contradicted` | 12 | 0.7500 | 1.0000 | 0.8571 |
| `partially_supported` | 12 | 1.0000 | 0.7500 | 0.8571 |
| `misleading_context` | 12 | 1.0000 | 0.7500 | 0.8571 |
| `insufficient_evidence` | 12 | 0.7059 | 1.0000 | 0.8276 |

#### Frozen `heldout_v2_benchmark.json` Confusion Matrix (rows = gold, cols = predicted)

| Gold \ Pred | `supported` | `contradicted` | `partially_supported` | `misleading_context` | `insufficient_evidence` |
|---|---:|---:|---:|---:|---:|
| `supported` | 9 | 1 | 0 | 0 | 2 |
| `contradicted` | 0 | 12 | 0 | 0 | 0 |
| `partially_supported` | 0 | 2 | 9 | 0 | 1 |
| `misleading_context` | 0 | 1 | 0 | 9 | 2 |
| `insufficient_evidence` | 0 | 0 | 0 | 0 | 12 |

### 2. Standalone NLI (`MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli@6f5cf0a2b59c`)

| Dataset | Samples | Accuracy | Macro F1 | Weighted F1 | Entailment F1 | Contradiction F1 | Neutral F1 | Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `heldout_benchmark.json` | 15 | 0.9333 | 0.9327 | 0.9340 | 0.9091 | 1.0000 | 0.8889 | 15.65 s |
| `heldout_v2_benchmark.json` | 30 | **0.9667** | **0.9666** | **0.9666** | 1.0000 | 0.9524 | 0.9474 | 15.77 s |

Confusion matrix (`heldout_v2`, 30 pairs): entailment `10/10`, contradiction `10/10`, neutral `9/10` (`1` neutral misclassified as contradiction).

### 3. Retrieval Evaluation (`all-MiniLM-L6-v2@dim384` in ChromaDB)

| Dataset | Method | Recall@3 | Recall@5 | MRR@5 | nDCG@5 |
|---|---|---:|---:|---:|---:|
| `heldout_benchmark.json` (8q / 10d) | Lexical | 0.6250 | 0.6875 | 0.6042 | 0.6018 |
| `heldout_benchmark.json` (8q / 10d) | Semantic | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| `heldout_benchmark.json` (8q / 10d) | Hybrid + Diversity | 1.0000 | 1.0000 | 0.9375 | 0.9539 |
| `heldout_v2_benchmark.json` (12q / 24d) | Lexical | 0.7917 | 0.9167 | 0.8542 | 0.8549 |
| `heldout_v2_benchmark.json` (12q / 24d) | Semantic | 0.9583 | 1.0000 | 1.0000 | 0.9927 |
| `heldout_v2_benchmark.json` (12q / 24d) | **Hybrid + Diversity** | **1.0000** | **1.0000** | **1.0000** | **0.9923** |

*(Retrieval metrics showed no justification to add a new embedding model or cross-encoder.)*

### 4. Claim Extraction & Image Forensics

- **Claim extraction (demo extractor, `heldout_benchmark.json`):** 5 multi-sentence inputs (8 claims) → `P=1.0, R=1.0, F1=1.0`. **Limitation:** measures deterministic demo extractor only; live Groq LLM extraction F1 requires `GROQ_API_KEY`.
- **Image forensics (`evaluate_images.py`, 1 synthetic PNG):**
  - `easyocr==1.7.2` extracted `"Metro bus fare $2.25"` (confidence `0.7733`), `phash=9919e6e61919e2e6`.
  - `umm-maybe/AI-image-detector@c7e223baf11b` returned `artificial=0.494, human=0.506` (`label="authentic"` at placeholder `temperature=1.15, threshold=0.52`).
  - **Honest status:** `calibrated=false`, `experimental=true`, `calibration_status="unvalidated"`. No licensed real-vs-synthetic calibration dataset is present in the repository; classifier outputs are never definitive proof of authenticity or manipulation.

## Remaining Limitations

- Live Groq LLM, live Tavily search, and live Google Fact Check API paths were not benchmarked (no paid/live credentials used).
- These metrics measure **controlled, curated offline datasets** and must not be presented as general open-web real-world misinformation detection accuracy. All evaluated models are pretrained off-the-shelf weights (not trained or fine-tuned specifically for VeriLens AI).
- `citation_relevance_rate` checks topical cosine similarity (`>= 0.25`) of cited evidence against the claim; it does **not** independently annotate stance-level semantic grounding (which is checked separately via NLI consistency in `verifier_node`).
- On `heldout_v2`, 4 non-contradicted cases (`1` supported, `2` partially_supported, `1` misleading_context) were predicted as `contradicted`, and `2` `supported` / `1` `partially_supported` / `2` `misleading_context` cases abstained conservatively.
- Image classifier temperature (`1.15`) and threshold (`0.52`) remain unvalidated placeholders pending a licensed held-out real-vs-synthetic dataset.

## Reproducing Measurements

```powershell
$env:HF_HUB_OFFLINE = "1"
backend\.venv\Scripts\python.exe evaluation\evaluate_claims.py
backend\.venv\Scripts\python.exe evaluation\evaluate_retrieval.py
backend\.venv\Scripts\python.exe evaluation\evaluate_nli.py
backend\.venv\Scripts\python.exe evaluation\evaluate_verdicts.py
backend\.venv\Scripts\python.exe evaluation\evaluate_images.py
```
