"""CLI entrypoint for corpus-distill-manifest."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .db import connect
from .ocr import load_ocr_hook
from .pipeline import audit_leakage, dedup_manifest, export_dataset, ingest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="corpus-manifest",
        description="SQLite corpus manifest for incremental indexing, dedup, leakage audit, and SFT/DPO export.",
    )
    parser.add_argument("--db", type=Path, default=Path("corpus_manifest.db"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="Ingest documents or JSONL shards.")
    p_ing.add_argument("path", type=Path)
    p_ing.add_argument("--ocr-hook", default=None, help="Optional module:callable OCR normalizer.")

    sub.add_parser("dedup", help="Deduplicate chunks by SHA-256.")

    p_aud = sub.add_parser("audit-leak", help="Audit manifest against a holdout JSONL.")
    p_aud.add_argument("--holdout", type=Path, required=True)

    p_exp = sub.add_parser("export", help="Export SFT or DPO JSONL.")
    p_exp.add_argument("--out", type=Path, required=True)
    p_exp.add_argument("--format", choices=("sft", "dpo"), default="sft")
    p_exp.add_argument("--holdout", type=Path, default=None)

    sub.add_parser("stats", help="Show manifest counts.")

    args = parser.parse_args(argv)
    conn = connect(args.db)

    if args.cmd == "ingest":
        res = ingest_path(conn, args.path, ocr_fn=load_ocr_hook(args.ocr_hook))
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "dedup":
        print(json.dumps(dedup_manifest(conn), indent=2))
        return 0
    if args.cmd == "audit-leak":
        res = audit_leakage(conn, args.holdout)
        print(json.dumps(res, indent=2))
        return 1 if res["leakage_hits"] > 0 else 0
    if args.cmd == "export":
        res = export_dataset(conn, args.out, fmt=args.format, holdout_path=args.holdout)
        print(json.dumps(res, indent=2))
        return 0

    sources = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
    chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    print(json.dumps({"sources": sources, "chunks": chunks}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
