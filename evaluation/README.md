# VeriLens AI Evaluation Suite

Reproducible evaluation scripts for held-out benchmarking (PRD §15):

- `evaluate_claims.py` — atomic claim extraction precision, recall, and F1
- `evaluate_retrieval.py` — SentenceTransformer (`all-MiniLM-L6-v2`) + ChromaDB Recall@5 vs lexical baseline
- `evaluate_nli.py` — `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` macro F1 and confusion matrix
- `evaluate_verdicts.py` — 50 held-out verification cases (accuracy, citation validity, abstention, p50/p95 latency)
- `evaluate_images.py` — EasyOCR, perceptual hashing, and explicit classifier evaluation status

Run from repository root with the Python 3.12 backend virtualenv:

```powershell
backend\.venv\Scripts\python.exe evaluation\evaluate_claims.py
backend\.venv\Scripts\python.exe evaluation\evaluate_retrieval.py
backend\.venv\Scripts\python.exe evaluation\evaluate_nli.py
backend\.venv\Scripts\python.exe evaluation\evaluate_verdicts.py
backend\.venv\Scripts\python.exe evaluation\evaluate_images.py
```
