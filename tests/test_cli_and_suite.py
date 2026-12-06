"""End-to-end CLI and SuiteRunner tests covering all subcommands, exports, and error paths."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ai_eval_suite.cli import main
from ai_eval_suite.registry import MODULE_ORDER, SuiteRunner


def test_cli_list_text_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    for mod in MODULE_ORDER:
        assert mod in out

    assert main(["list", "--json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert len(catalog) == 7
    assert [entry["module"] for entry in catalog] == list(MODULE_ORDER)
    assert all(len(entry["checks"]) >= 2 for entry in catalog)

    assert main(["list", "--module", "data_quality", "--json"]) == 0
    single = json.loads(capsys.readouterr().out)
    assert len(single) == 1
    assert single[0]["module"] == "data_quality"


def test_cli_run_single_module_formats_and_export(
    tmp_path: Path, fixed_timestamp: str, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(
        [
            "run",
            "--module",
            "quant_reasoning",
            "--format",
            "json",
            "--timestamp",
            fixed_timestamp,
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["module"] == "quant_reasoning"
    assert payload["generated_at"] == fixed_timestamp
    assert payload["synthetic_data_used"] is True

    rc_md = main(
        [
            "run",
            "--module",
            "source_reliability",
            "--format",
            "markdown",
            "--timestamp",
            fixed_timestamp,
        ]
    )
    assert rc_md == 0
    md_out = capsys.readouterr().out
    assert "# Cross-Domain & Source Reliability Framework" in md_out
    assert "## Failure Taxonomy Breakdown" in md_out

    # Full suite export to tmp_path
    rc_all = main(
        [
            "run",
            "--all",
            "--output-dir",
            str(tmp_path),
            "--format",
            "both",
            "--timestamp",
            fixed_timestamp,
        ]
    )
    assert rc_all == 0
    summary_out = capsys.readouterr().out
    assert "Exported reports:" in summary_out
    assert (tmp_path / "suite_audit_report.json").is_file()
    assert (tmp_path / "suite_audit_report.md").is_file()
    assert (tmp_path / "modules" / "pairwise_ranking.json").is_file()


def test_cli_fail_on_findings_and_error_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # red_teaming synthetic fixture intentionally triggers FAIL findings -> exit 2 under --fail-on-findings
    rc = main(["run", "--module", "red_teaming", "--fail-on-findings"])
    assert rc == 2
    capsys.readouterr()

    # --input combined with --all is rejected with exit 2
    rc_bad = main(["run", "--all", "--input", str(tmp_path / "x.json")])
    assert rc_bad == 2
    assert "--input can only be used" in capsys.readouterr().err

    # Missing custom input file -> exit 1
    rc_missing = main(["run", "--module", "rag_verification", "--input", str(tmp_path / "nope.json")])
    assert rc_missing == 1
    assert "not found" in capsys.readouterr().err.lower()

    # Schema-invalid custom JSON -> exit 1 on both run and validate
    bad_file = tmp_path / "invalid.json"
    bad_file.write_text('{"unknown_key": 123}', encoding="utf-8")
    assert main(["validate", "--module", "rag_verification", "--input", str(bad_file)]) == 1
    assert "INVALID" in capsys.readouterr().err
    assert main(["run", "--module", "rag_verification", "--input", str(bad_file)]) == 1
    assert "validation error" in capsys.readouterr().err.lower()


def test_cli_validate_and_generate_fixtures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for mod in MODULE_ORDER:
        assert main(["validate", "--module", mod]) == 0
        assert "VALID:" in capsys.readouterr().out

    assert main(["generate-fixtures", "--output-dir", str(tmp_path)]) == 0
    assert "Generated 7" in capsys.readouterr().out

    # --no-overwrite blocks overwriting existing file
    assert main(["generate-fixtures", "--output-dir", str(tmp_path), "--no-overwrite"]) == 1
    assert "already exists" in capsys.readouterr().err


def _subprocess_env() -> dict[str, str]:
    """Child-process env that can import the package without an editable install.

    ``pytest`` injects ``src`` onto ``sys.path`` via ``pythonpath = ["src"]``, but that
    only affects the parent interpreter. Propagate the package root to child
    ``python -m ai_eval_suite`` subprocesses so this test is hermetic in any
    environment (installed wheel, editable install, or plain ``pytest`` run).
    """
    src_root = str(Path(__file__).resolve().parents[1] / "src")
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src_root, existing) if p)
    return env


def test_python_module_invocation_and_unknown_registry_key() -> None:
    env = _subprocess_env()
    proc = subprocess.run(
        [sys.executable, "-m", "ai_eval_suite.cli", "list", "--module", "proposal_rubric"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0
    assert "PROP-ALIGNMENT" in proc.stdout

    proc_pkg = subprocess.run(
        [sys.executable, "-m", "ai_eval_suite", "--version"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc_pkg.returncode == 0
    assert "1.0.0" in proc_pkg.stdout

    with pytest.raises(KeyError, match="Unknown module"):
        SuiteRunner().run_module("nonexistent_module")


def test_suite_runner_and_cli_edge_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fixed_timestamp: str
) -> None:
    runner = SuiteRunner()
    with pytest.raises(ValueError, match="At least one module"):
        runner.run_suite(modules=[])

    # Duplicate module keys are deduplicated while preserving order
    dedup = runner.run_suite(
        modules=["rag_verification", "rag_verification"], timestamp=fixed_timestamp
    )
    assert dedup.modules_run == ["rag_verification"]

    # Blank --timestamp rejected with exit code 2
    assert main(["run", "--module", "rag_verification", "--timestamp", "   "]) == 2
    assert "timestamp" in capsys.readouterr().err.lower()

    # Non-existent input path returns clean exit code 1
    assert main(["validate", "--module", "rag_verification", "--input", str(tmp_path / "nope.json")]) == 1
    assert capsys.readouterr().err

    # Unwritable output target (regular file where dir expected) exits cleanly with code 1
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    assert (
        main(["run", "--module", "rag_verification", "--output-dir", str(blocker), "--format", "json"])
        == 1
    )
    assert capsys.readouterr().err

