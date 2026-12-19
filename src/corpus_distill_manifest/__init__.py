"""SQLite corpus manifest for incremental indexing, OCR cleanup, dedup, leakage audit, and SFT/DPO export."""

from .db import connect, sha256_file, sha256_text, tx
from .ocr import DefaultOCRNormalizer, OCRNormalizer, load_ocr_hook
from .pipeline import audit_leakage, dedup_manifest, export_dataset, ingest_path

__all__ = [
    "DefaultOCRNormalizer",
    "OCRNormalizer",
    "audit_leakage",
    "connect",
    "dedup_manifest",
    "export_dataset",
    "ingest_path",
    "load_ocr_hook",
    "sha256_file",
    "sha256_text",
    "tx",
]
