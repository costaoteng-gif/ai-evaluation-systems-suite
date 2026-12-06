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
