"""Incremental ingestion, SHA-256 deduplication, leakage auditing, and SFT/DPO export."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from .db import sha256_file, sha256_text, tx
from .ocr import DefaultOCRNormalizer


def _settled_end(path: Path, offset: int, size: int) -> int:
    if size <= offset:
        return offset
    with open(path, "rb") as fh:
        fh.seek(offset)
        data = fh.read(size - offset)
    idx = data.rfind(b"\n")
    return offset + idx + 1 if idx >= 0 else offset


def _iter_records(path: Path, offset: int, end: int) -> tuple[list[dict[str, Any]], str]:
    low = path.name.lower()
    if low.endswith(".jsonl"):
        with open(path, "rb") as fh:
            fh.seek(offset)
            raw = fh.read(max(0, end - offset))
        sha = hashlib.sha256(raw).hexdigest()
        rows = [json.loads(line.decode("utf-8")) for line in raw.splitlines() if line.strip()]
        return rows, sha
    if low.endswith(".jsonl.gz"):
        sha = sha256_file(path)
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        return rows, sha
    if low.endswith((".txt", ".md")):
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        text = raw.decode("utf-8")
        return [{"text": text, "source": path.stem, "page_start": 1, "page_end": 1}], sha
    return [], ""


def ingest_path(
    conn: sqlite3.Connection,
    root: str | Path,
    *,
    ocr_fn: Callable[[str], str] | None = None,
    min_chars: int = 20,
    kind: str = "document",
) -> dict[str, Any]:
    """Incrementally ingest .jsonl, .jsonl.gz, .txt, and .md files into the manifest."""
    normalizer = ocr_fn or DefaultOCRNormalizer().normalize
    root_path = Path(root)
    files = [root_path] if root_path.is_file() else sorted(
        p for p in root_path.rglob("*")
        if p.is_file() and p.name.lower().endswith((".jsonl", ".jsonl.gz", ".txt", ".md"))
    )

    inserted = 0
    duplicates = 0
    sources_created = 0
    now = time.time()

    for p in files:
        st = p.stat()
        if st.st_size == 0:
            continue
        is_jsonl = p.name.lower().endswith(".jsonl")
        wm = conn.execute("SELECT byte_offset, file_size, sha256 FROM watermarks WHERE path=?", (str(p),)).fetchone()
        offset = int(wm["byte_offset"]) if wm and is_jsonl and wm["byte_offset"] <= st.st_size else 0
        if is_jsonl and offset >= st.st_size:
            continue
        end = _settled_end(p, offset, st.st_size) if is_jsonl else st.st_size
        if is_jsonl and end <= offset:
            continue

        rows, seg_sha = _iter_records(p, offset, end)
        if not rows or not seg_sha:
            continue
        if conn.execute("SELECT 1 FROM sources WHERE file_sha256=?", (seg_sha,)).fetchone():
            continue

        with tx(conn):
            sid: int | None = None
            for idx, row in enumerate(rows):
                raw_text = str(row.get("text", ""))
                cleaned = normalizer(raw_text)
                if len(cleaned) < min_chars:
                    continue
                th = sha256_text(cleaned)
                if conn.execute("SELECT 1 FROM chunks WHERE text_sha256=?", (th,)).fetchone():
                    duplicates += 1
                    continue
                if sid is None:
                    name = str(row.get("source") or p.stem)
                    lineage = f"{p}#{offset}-{end}" if is_jsonl else str(p)
                    sid = conn.execute(
                        "INSERT INTO sources(file_sha256, kind, name, path, created) VALUES(?,?,?,?,?)",
                        (seg_sha, kind, name, lineage, now),
                    ).lastrowid
                    sources_created += 1
                conn.execute(
                    "INSERT INTO chunks(source_id, chunk_idx, text, text_sha256, page_start, page_end, created, updated) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (sid, idx, cleaned, th, row.get("page_start"), row.get("page_end"), now, now),
                )
                inserted += 1
            conn.execute(
                "INSERT OR REPLACE INTO watermarks(path, byte_offset, file_size, mtime, sha256) VALUES(?,?,?,?,?)",
                (str(p), end, st.st_size, st.st_mtime, seg_sha),
            )

    return {
        "files_scanned": len(files),
        "sources_created": sources_created,
        "chunks_inserted": inserted,
        "chunks_duplicate": duplicates,
    }


def dedup_manifest(conn: sqlite3.Connection) -> dict[str, int]:
    """Remove any duplicate chunks by text_sha256 (keeping lowest id)."""
    with tx(conn):
        cur = conn.execute(
            "DELETE FROM chunks WHERE id NOT IN (SELECT MIN(id) FROM chunks GROUP BY text_sha256)"
        )
    return {"removed_duplicates": cur.rowcount}


def _ngrams(text: str, n: int = 8) -> set[str]:
    tokens = re.findall(r"\w+", text.lower())
    if len(tokens) < n:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def audit_leakage(
    conn: sqlite3.Connection,
    holdout_path: str | Path,
    *,
    ngram_size: int = 8,
) -> dict[str, Any]:
    """Audit manifest chunks against a holdout JSONL for exact SHA-256 or n-gram overlap."""
    holdout_rows = [
        json.loads(line)
        for line in Path(holdout_path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    holdout_hashes = {sha256_text(str(r.get("text", ""))) for r in holdout_rows if r.get("text")}
    holdout_grams: set[str] = set()
    for r in holdout_rows:
        if r.get("text"):
            holdout_grams |= _ngrams(str(r["text"]), n=ngram_size)

    hits: list[dict[str, Any]] = []
    for row in conn.execute("SELECT id, text, text_sha256 FROM chunks"):
        if row["text_sha256"] in holdout_hashes:
            hits.append({"chunk_id": row["id"], "reason": "exact_sha256"})
        elif holdout_grams and (_ngrams(row["text"], n=ngram_size) & holdout_grams):
            hits.append({"chunk_id": row["id"], "reason": "ngram_overlap"})

    return {"leakage_hits": len(hits), "hits": hits}


def export_dataset(
    conn: sqlite3.Connection,
    out_path: str | Path,
    *,
    fmt: str = "sft",
    holdout_path: str | Path | None = None,
) -> dict[str, Any]:
    """Export manifest chunks to SFT or DPO JSONL, optionally blocking on leakage_hits > 0."""
    if holdout_path is not None:
        audit = audit_leakage(conn, holdout_path)
        if audit["leakage_hits"] > 0:
            raise ValueError(f"Export blocked: {audit['leakage_hits']} leakage hits detected")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        "SELECT c.id, c.text, c.text_sha256, s.name AS source FROM chunks c JOIN sources s ON s.id = c.source_id ORDER BY c.id"
    ).fetchall()

    count = 0
    with open(out, "w", encoding="utf-8") as fh:
        for r in rows:
            if fmt == "sft":
                rec = {
                    "messages": [
                        {"role": "user", "content": f"Summarize key technical facts from {r['source']}."},
                        {"role": "assistant", "content": r["text"]},
                    ],
                    "meta": {"chunk_id": r["id"], "sha256": r["text_sha256"], "source": r["source"]},
                }
            elif fmt == "dpo":
                rec = {
                    "prompt": f"Summarize key technical facts from {r['source']}.",
                    "chosen": r["text"],
                    "rejected": "No relevant details available.",
                    "meta": {"chunk_id": r["id"], "sha256": r["text_sha256"], "source": r["source"]},
                }
            else:
                raise ValueError(f"Unsupported export format: {fmt}")
            fh.write(json.dumps(rec, ensure_ascii=False) + os.linesep)
            count += 1

    return {"exported": count, "format": fmt, "out_path": str(out), "leakage_hits": 0}
