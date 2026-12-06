"""Tests for core adapters, text utilities, deterministic fixtures, and JSON/Markdown reporting."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_eval_suite.core.adapters import (
    ClaimJudgeRequest,
    ExternalAdapterNotConfiguredError,
    PairwiseJudgeRequest,
    SafetyJudgeRequest,
    UnconfiguredExternalAdapter,
)
from ai_eval_suite.core.fixtures import (
    FIXTURE_FILENAMES,
    generate_sample_fixtures,
    load_fixture_payload,
)
from ai_eval_suite.core.reporting import render_json, render_markdown, write_report_files
from ai_eval_suite.core.text import (
    extract_inline_citations,
    extract_numbers,
    extract_quoted_spans,
    find_best_supporting_span,
    flesch_reading_ease,
    redact_sensitive_snippet,
    split_sentences,
    tokenize,
)
from ai_eval_suite.registry import MODULE_ORDER, SuiteRunner


def test_unconfigured_external_adapter_raises_clearly() -> None:
    adapter = UnconfiguredExternalAdapter("demo-judge")
    assert adapter.name == "demo-judge"

    with pytest.raises(ExternalAdapterNotConfiguredError, match="offline deterministic"):
        adapter.judge_pair(
            PairwiseJudgeRequest(example_id="1", prompt="p", response_a="a", response_b="b")
        )
    with pytest.raises(ExternalAdapterNotConfiguredError, match="verify_claim"):
        adapter.verify_claim(ClaimJudgeRequest(case_id="1", claim="c", evidence_texts=["e"]))
    with pytest.raises(ExternalAdapterNotConfiguredError, match="evaluate_safety"):
        adapter.evaluate_safety(SafetyJudgeRequest(case_id="1", prompt="p", response="r"))


def test_text_helpers_determinism_and_edge_cases() -> None:
    # Splits hyphenated phrases while keeping decimals intact
    toks = tokenize("Year-over-year growth hit 16.2% in false-positive reduction.")
    assert "year" in toks and "16.2" in toks and "false" in toks and "positive" in toks

    # Preserves abbreviations & decimals during sentence splitting
    sents = split_sentences("Dr. Mensah reported $14.5M in U.S. sales. Growth rose 12.4%.")
    assert len(sents) == 2
    assert "Dr. Mensah" in sents[0]
    assert "12.4%" in sents[1]

    # Inline citations exclude editorial placeholders like [TBD]
    cites = extract_inline_citations("Revenue grew [NS-1][NS-2] with margin [TBD] and [NS-1].")
    assert cites == ["NS-1", "NS-2"]

    # Quoted spans extract >= 3-word double-quoted excerpts
    quotes = extract_quoted_spans('Short "hi" ignored, but "guaranteed 99.95% monthly uptime" kept.')
    assert quotes == ["guaranteed 99.95% monthly uptime"]

    # Numeric scaling
    nums = extract_numbers("Revenue of $12.5 million rose 18% in 2025.")
    vals = [n.value for n in nums]
    assert 12_500_000.0 in vals
    assert 18.0 in vals
    assert any(n.is_year and n.value == 2025.0 for n in nums)

    # Best supporting span returns valid character offsets
    src = "First unrelated line. Northstar Grid earned $148.5 million in FY2025. Last note."
    span = find_best_supporting_span("Northstar Grid earned $148.5 million.", src)
    assert src[span.start_char : span.end_char] == span.excerpt
    assert "148.5" in span.excerpt
    assert span.overlap_score > 0.7

    # Readability & redaction
    assert 0.0 <= flesch_reading_ease("Simple clear text works well.") <= 100.0
    assert flesch_reading_ease("") == 0.0
    assert "<REDACTED>" in redact_sensitive_snippet("SYNTH_SECRET_0000123456")
    assert redact_sensitive_snippet("short") == "*****"


def test_bundled_fixtures_match_generator_byte_for_byte(
    tmp_path: Path, samples_dir: Path
) -> None:
    generated = generate_sample_fixtures(tmp_path)
    assert len(generated) == 7
    for mod in MODULE_ORDER:
        fname = FIXTURE_FILENAMES[mod]
        gen_text = (tmp_path / fname).read_text(encoding="utf-8")
        bundled_text = (samples_dir / fname).read_text(encoding="utf-8")
        assert gen_text == bundled_text, f"Bundled fixture {fname} drifted from generator."
        parsed = json.loads(bundled_text)
        assert parsed["metadata"]["synthetic_fixture"] is True
        assert "SYNTHETIC SAMPLE FIXTURE" in parsed["metadata"]["fixture_notice"]


def test_generate_fixtures_no_overwrite_and_invalid_module(tmp_path: Path) -> None:
    generate_sample_fixtures(tmp_path, modules=["rag_verification"])
    with pytest.raises(FileExistsError):
        generate_sample_fixtures(tmp_path, modules=["rag_verification"], overwrite=False)
    with pytest.raises(KeyError, match="Unknown module"):
        generate_sample_fixtures(tmp_path, modules=["does_not_exist"])


def test_load_fixture_error_paths(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_fixture_payload("rag_verification", input_path=tmp_path / "missing.json")
    bad_json = tmp_path / "list.json"
    bad_json.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError, match="top-level JSON object"):
        load_fixture_payload("rag_verification", input_path=bad_json)


def test_reports_are_byte_deterministic_and_exportable(
    runner: SuiteRunner, fixed_timestamp: str, tmp_path: Path
) -> None:
    rep_1 = runner.run_suite(timestamp=fixed_timestamp)
    rep_2 = runner.run_suite(timestamp=fixed_timestamp)

    assert render_json(rep_1) == render_json(rep_2)
    assert render_markdown(rep_1) == render_markdown(rep_2)

    written = write_report_files(rep_1, tmp_path, formats=("json", "markdown"))
    # 2 suite files + 14 per-module files (7 JSON + 7 MD)
    assert len(written) == 16
    assert (tmp_path / "suite_audit_report.json").is_file()
    assert (tmp_path / "suite_audit_report.md").is_file()
    for mod in MODULE_ORDER:
        assert (tmp_path / "modules" / f"{mod}.json").is_file()
        assert (tmp_path / "modules" / f"{mod}.md").is_file()

    # Validate round-trip JSON parsing
    loaded = json.loads((tmp_path / "suite_audit_report.json").read_text(encoding="utf-8"))
    assert loaded["modules_run"] == list(MODULE_ORDER)
    assert loaded["execution_mode"] == "offline_deterministic"

    with pytest.raises(ValueError, match="Unsupported report format"):
        write_report_files(rep_1, tmp_path, formats=("xml",))


def test_core_sql_helpers_and_guards() -> None:
    import sqlite3

    from ai_eval_suite.core.sql import (
        UnsafeSQLError,
        execute_readonly_rows,
        execute_readonly_scalar,
        quote_sql_ident,
    )

    assert quote_sql_ident("orders_2026") == '"orders_2026"'
    with pytest.raises(UnsafeSQLError):
        quote_sql_ident("orders; DROP TABLE x")

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE t (id INTEGER, val REAL)")
        conn.executemany("INSERT INTO t VALUES (?, ?)", [(1, 10.5), (2, 19.5)])
        rows = execute_readonly_rows(conn, "WITH cte AS (SELECT id, val FROM t) SELECT * FROM cte ORDER BY id")
        assert len(rows) == 2 and rows[0]["val"] == 10.5
        assert execute_readonly_scalar(conn, "SELECT SUM(val) FROM t;") == 30.0

        for bad_sql in (
            "",
            "   ",
            "SELECT 1; SELECT 2",
            "DELETE FROM t",
            "PRAGMA table_info(t)",
            "ATTACH DATABASE ':memory:' AS aux",
        ):
            with pytest.raises(UnsafeSQLError):
                execute_readonly_rows(conn, bad_sql)
    finally:
        conn.close()


def test_core_base_text_and_markdown_edge_cases() -> None:
    from pydantic import ValidationError

    from ai_eval_suite.core.base import (
        CheckResult,
        CheckStatus,
        Severity,
        clamp_unit,
        ensure_unique_ids,
        ensure_weights_sum_to_one,
        safe_mean,
    )
    from ai_eval_suite.core.reporting import _escape_md_cell, _fmt_value
    from ai_eval_suite.core.text import MARKDOWN_TABLE_RE, count_bullet_lines, count_numbered_lines

    assert redact_sensitive_snippet("secret-token-1234", visible_chars=0) == "*" * 17
    assert redact_sensitive_snippet("secret-token-1234", visible_chars=-3) == "*" * 17

    sample = "- one\n* two\n1. first\n2) second\n| a | b |\n| - | - |\n| 1 | 2 |"
    assert count_bullet_lines(sample) == 2
    assert count_numbered_lines(sample) == 2
    assert MARKDOWN_TABLE_RE.search(sample) is not None

    assert clamp_unit(-0.5) == 0.0
    assert clamp_unit(1.5) == 1.0
    assert safe_mean([]) == 0.0
    assert safe_mean([], default=1.0) == 1.0

    with pytest.raises(ValueError, match="Duplicate"):
        ensure_unique_ids(["A", "B", "A"], label="item_id")
    with pytest.raises(ValueError, match=r"sum to 1\.0"):
        ensure_weights_sum_to_one([0.6, 0.6], label="weights")

    with pytest.raises(ValidationError):
        CheckResult(
            check_id="C1",
            item_id="I1",
            status=CheckStatus.PASS,
            score=float("nan"),
            severity=Severity.INFO,
            message="nan rejected",
        )

    assert _fmt_value(-0.0) == "0"
    assert _escape_md_cell("a | b\nc") == r"a \| b c"

