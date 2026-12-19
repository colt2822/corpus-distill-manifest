# corpus-distill-manifest

SQLite corpus manifest for incremental document indexing, OCR text normalization, SHA-256 deduplication, leakage auditing, and SFT/DPO JSONL export. Python 3.10+, zero runtime dependencies.

## Problem

Training-data pipelines often re-hash unchanged shards, miss half-written JSONL lines, or accidentally leak evaluation holdout examples into fine-tuning exports.

## Architecture

- **Manifest (`db.py`)**: SQLite WAL database with `sources`, `chunks`, and `watermarks` tables and atomic transactions.
- **OCR Hook (`ocr.py`)**: `OCRNormalizer` base class, `DefaultOCRNormalizer` (de-hyphenation, ligatures, whitespace), and `load_ocr_hook("module:callable")`.
- **Pipeline (`pipeline.py`)**: Settled-prefix byte watermarks, SHA-256 segment + chunk deduplication, exact + n-gram leakage auditing (`leakage_hits: 0`), and SFT/DPO JSONL export.

## 60-Second Quickstart

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
corpus-manifest --db manifest.db ingest examples/docs
corpus-manifest --db manifest.db audit-leak --holdout examples/holdout_eval.jsonl
corpus-manifest --db manifest.db export --out train_sft.jsonl --format sft --holdout examples/holdout_eval.jsonl
```

Sample output:

```json
{
  "leakage_hits": 0,
  "hits": []
}
```

Licensed under Apache-2.0.
