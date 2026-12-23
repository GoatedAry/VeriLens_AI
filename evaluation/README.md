# VeriLens AI Evaluation Suite

Reproducible evaluation scripts for held-out benchmarking (run offline with real cached model weights):

- `evaluate_claims.py` — atomic claim extraction precision, recall, and F1 (demo extractor; live Groq requires `GROQ_API_KEY`)
- `evaluate_retrieval.py` — lexical vs semantic (`all-MiniLM-L6-v2` + ChromaDB) vs hybrid+diversity reranking (`Recall@3`, `Recall@5`, `MRR@5`, `nDCG@5`) on legacy (`heldout_benchmark.json`) and frozen v2 (`heldout_v2_benchmark.json`)
- `evaluate_nli.py` — standalone `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` accuracy, macro/weighted F1, and confusion matrix on legacy (15) and frozen v2 (30)
- `evaluate_verdicts.py` — separate `_demo_analyze_claim` and `verifier_node` evaluations across `legacy_50`, `development_48`, and frozen `heldout_v2_frozen_60` using real MiniLM cosine similarities and DeBERTa + auxiliary NLI (reports `citation_id_validity` separately from cosine-based `citation_relevance_rate`)
- `evaluate_images.py` — EasyOCR, perceptual hashing, snapshot revision, and explicit experimental/unvalidated classifier reporting

Datasets:
- `datasets/heldout_benchmark.json` — legacy v1 snapshot (untouched for continuity)
- `datasets/dev_benchmark.json` — v2 development split (48 cases, for error analysis)
- `datasets/heldout_v2_benchmark.json` — v2 frozen held-out split (60 verdict cases, 30 NLI pairs, 24-doc / 12-query retrieval corpus; never tune against this split)

Run from repository root with the Python 3.12 backend virtualenv and offline local caches:

```powershell
$env:HF_HUB_OFFLINE = "1"
backend\.venv\Scripts\python.exe evaluation\evaluate_claims.py
backend\.venv\Scripts\python.exe evaluation\evaluate_retrieval.py
backend\.venv\Scripts\python.exe evaluation\evaluate_nli.py
backend\.venv\Scripts\python.exe evaluation\evaluate_verdicts.py
backend\.venv\Scripts\python.exe evaluation\evaluate_images.py
```
