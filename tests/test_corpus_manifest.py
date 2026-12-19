from __future__ import annotations

import json
from pathlib import Path

import pytest

from corpus_distill_manifest import (
    DefaultOCRNormalizer,
    audit_leakage,
    connect,
    dedup_manifest,
    export_dataset,
    ingest_path,
)
from corpus_distill_manifest.cli import main as cli_main


def test_ocr_normalizer() -> None:
    norm = DefaultOCRNormalizer()
    assert norm.normalize("ﬁlter-\ning   text\x00") == "filtering text"


def test_ingest_dedup_audit_and_export(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    db = tmp_path / "manifest.db"
    conn = connect(db)

    res1 = ingest_path(conn, repo_root / "examples" / "docs")
    assert res1["chunks_inserted"] == 3
    res2 = ingest_path(conn, repo_root / "examples" / "docs")
    assert res2["chunks_inserted"] == 0

    assert dedup_manifest(conn)["removed_duplicates"] == 0

    audit = audit_leakage(conn, repo_root / "examples" / "holdout_eval.jsonl")
    assert audit["leakage_hits"] == 0

    sft_out = tmp_path / "train_sft.jsonl"
    exp = export_dataset(conn, sft_out, fmt="sft", holdout_path=repo_root / "examples" / "holdout_eval.jsonl")
    assert exp["exported"] == 3
    assert exp["leakage_hits"] == 0
    lines = [json.loads(l) for l in sft_out.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 3
    assert "messages" in lines[0]


def test_leakage_blocks_export(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    db = tmp_path / "manifest.db"
    conn = connect(db)
    ingest_path(conn, repo_root / "examples" / "docs")

    leaky_holdout = tmp_path / "leaky.jsonl"
    leaky_holdout.write_text(
        json.dumps({"text": "Torque specs for M8 stainless fasteners require clean dry threads unless lubricated."}) + "\n",
        encoding="utf-8",
    )
    audit = audit_leakage(conn, leaky_holdout)
    assert audit["leakage_hits"] == 1
    with pytest.raises(ValueError, match="leakage"):
        export_dataset(conn, tmp_path / "blocked.jsonl", holdout_path=leaky_holdout)


def test_cli_workflow(tmp_path: Path, capsys) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    db = tmp_path / "cli.db"
    assert cli_main(["--db", str(db), "ingest", str(repo_root / "examples" / "docs")]) == 0
    assert cli_main(["--db", str(db), "audit-leak", "--holdout", str(repo_root / "examples" / "holdout_eval.jsonl")]) == 0
    out_file = tmp_path / "dpo.jsonl"
    assert cli_main(["--db", str(db), "export", "--out", str(out_file), "--format", "dpo"]) == 0
    assert out_file.exists()


def test_half_written_jsonl_watermark_safety(tmp_path: Path) -> None:
    db = tmp_path / "watermark.db"
    conn = connect(db)
    jsonl_file = tmp_path / "stream.jsonl"

    line1 = json.dumps({"text": "First complete record for incremental ingestion."}) + "\n"
    half_line2 = '{"text": "Second record still being'
    jsonl_file.write_text(line1 + half_line2, encoding="utf-8")

    res1 = ingest_path(conn, jsonl_file)
    assert res1["chunks_inserted"] == 1

    # Complete the second line and re-ingest; watermark should resume cleanly.
    jsonl_file.write_text(line1 + half_line2 + ' written."}\n', encoding="utf-8")
    res2 = ingest_path(conn, jsonl_file)
    assert res2["chunks_inserted"] == 1
