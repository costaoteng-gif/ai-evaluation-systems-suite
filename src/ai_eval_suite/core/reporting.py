"""Deterministic JSON and Markdown audit report renderers and file exporters."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ai_eval_suite.core.base import CheckStatus, ModuleReport, SuiteReport

_STATUS_BADGE: dict[CheckStatus, str] = {
    CheckStatus.PASS: "PASS",
    CheckStatus.WARN: "WARN",
    CheckStatus.FAIL: "FAIL",
    CheckStatus.SKIP: "SKIP",
}
_VALID_EXPORT_FORMATS: frozenset[str] = frozenset({"json", "markdown", "md", "both"})


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _fmt_value(value: Any) -> str:
    """Format scalar or JSON values safely for Markdown table cells."""
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        formatted = f"{value:.4f}".rstrip("0").rstrip(".")
        return "0" if formatted in {"", "-0"} else formatted
    if isinstance(value, (list, dict)):
        return _escape_md_cell(json.dumps(value, sort_keys=True))
    return _escape_md_cell(str(value))


def render_json(report: ModuleReport | SuiteReport) -> str:
    """Render canonical, byte-deterministic JSON with sorted keys."""
    payload = report.model_dump(mode="json")
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def render_module_markdown(report: ModuleReport, *, heading_level: int = 1) -> str:
    """Render a clean, executive-ready Markdown audit report for one module."""
    h = "#" * heading_level
    h2 = "#" * (heading_level + 1)
    lines: list[str] = [
        f"{h} {report.display_name} (`{report.module}`)",
        "",
        f"- **Status:** `{_STATUS_BADGE[report.status]}`",
        f"- **Score:** `{report.score:.4f}` ({report.score * 100:.1f}%)",
        f"- **Checks:** `{report.passed_checks}` passed / `{report.warned_checks}` warned / `{report.failed_checks}` failed (total `{report.total_checks}`)",
        f"- **Execution Mode:** `{report.execution_mode.value}`",
        f"- **Generated At:** `{report.generated_at}`",
    ]
    if report.fixture_source:
        lines.append(f"- **Fixture Source:** `{report.fixture_source}`")
    if report.synthetic_data_used:
        notice = report.fixture_notice or "Synthetic sample fixture dataset."
        lines.append(f"- **Synthetic Data Notice:** {notice}")
    lines.append("")

    if report.summary_metrics:
        lines.extend(
            [
                f"{h2} Summary Metrics",
                "",
                "| Metric | Value |",
                "| :--- | :--- |",
                *(
                    f"| `{key}` | {_fmt_value(report.summary_metrics[key])} |"
                    for key in sorted(report.summary_metrics)
                ),
                "",
            ]
        )

    lines.extend([f"{h2} Failure Taxonomy Breakdown", ""])
    if report.failure_taxonomy_counts:
        lines.extend(
            [
                "| Failure Code | Count |",
                "| :--- | ---: |",
                *(
                    f"| `{code}` | {count} |"
                    for code, count in sorted(report.failure_taxonomy_counts.items())
                ),
                "",
            ]
        )
    else:
        lines.extend(["_No failure taxonomy flags triggered._", ""])

    if report.notes:
        lines.extend(
            [
                f"{h2} Calibration & Audit Notes",
                "",
                *(f"- {note}" for note in report.notes),
                "",
            ]
        )

    if report.checks:
        lines.extend(
            [
                f"{h2} Check Results",
                "",
                "| Item | Check | Status | Score | Severity | Failure Codes | Summary |",
                "| :--- | :--- | :--- | ---: | :--- | :--- | :--- |",
            ]
        )
        for chk in report.checks:
            codes = ", ".join(f"`{c}`" for c in chk.failure_codes) if chk.failure_codes else "-"
            lines.append(
                f"| `{_fmt_value(chk.item_id)}` | `{_fmt_value(chk.check_id)}` | "
                f"`{_STATUS_BADGE[chk.status]}` | {chk.score:.3f} | `{chk.severity.value}` | "
                f"{codes} | {_fmt_value(chk.message)} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_suite_markdown(report: SuiteReport) -> str:
    """Render an aggregated Markdown audit report across all evaluated modules."""
    lines: list[str] = [
        "# AI Evaluation Systems Suite — Offline Audit Report",
        "",
        f"- **Overall Status:** `{_STATUS_BADGE[report.overall_status]}`",
        f"- **Overall Score:** `{report.overall_score:.4f}` ({report.overall_score * 100:.1f}%)",
        f"- **Modules Executed:** `{len(report.modules_run)}` ({', '.join(f'`{m}`' for m in report.modules_run)})",
        f"- **Checks:** `{report.passed_checks}` passed / `{report.warned_checks}` warned / `{report.failed_checks}` failed (total `{report.total_checks}`)",
        f"- **Execution Mode:** `{report.execution_mode.value}` (zero external API keys)",
        f"- **Suite Version:** `{report.suite_version}` (schema `{report.schema_version}`)",
        f"- **Generated At:** `{report.generated_at}`",
        "",
        "## Module Scorecard",
        "",
        "| Module | Display Name | Status | Score | Passed | Warned | Failed | Total |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
        *(
            f"| `{mod.module}` | {_fmt_value(mod.display_name)} | `{_STATUS_BADGE[mod.status]}` | "
            f"{mod.score:.4f} | {mod.passed_checks} | {mod.warned_checks} | {mod.failed_checks} | {mod.total_checks} |"
            for mod in report.module_reports
        ),
        "",
    ]

    if report.failure_taxonomy_counts:
        lines.extend(
            [
                "## Aggregate Failure Taxonomy",
                "",
                "| Failure Code | Count |",
                "| :--- | ---: |",
                *(
                    f"| `{code}` | {count} |"
                    for code, count in sorted(report.failure_taxonomy_counts.items())
                ),
                "",
            ]
        )

    lines.extend(["---", ""])
    for mod in report.module_reports:
        lines.extend([render_module_markdown(mod, heading_level=2), ""])

    return "\n".join(lines).rstrip() + "\n"


def render_markdown(report: ModuleReport | SuiteReport) -> str:
    """Render either a single ModuleReport or full SuiteReport to Markdown."""
    if isinstance(report, SuiteReport):
        return render_suite_markdown(report)
    return render_module_markdown(report)


def _write_format_pair(
    report: ModuleReport | SuiteReport,
    directory: Path,
    stem: str,
    *,
    write_json: bool,
    write_markdown: bool,
) -> list[Path]:
    paths: list[Path] = []
    if write_json:
        json_file = directory / f"{stem}.json"
        json_file.write_text(render_json(report), encoding="utf-8")
        paths.append(json_file)
    if write_markdown:
        md_file = directory / f"{stem}.md"
        md_file.write_text(render_markdown(report), encoding="utf-8")
        paths.append(md_file)
    return paths


def write_report_files(
    report: ModuleReport | SuiteReport,
    output_dir: str | Path,
    *,
    formats: Sequence[str] = ("json", "markdown"),
    stem: str | None = None,
) -> list[Path]:
    """Write JSON and/or Markdown report files to ``output_dir`` and return written paths."""
    if not formats:
        raise ValueError("At least one report export format ('json', 'markdown', or 'both') is required.")
    normalized = {f.strip().lower() for f in formats}
    unknown = normalized - _VALID_EXPORT_FORMATS
    if unknown:
        valid = ", ".join(sorted(_VALID_EXPORT_FORMATS))
        raise ValueError(f"Unsupported report format(s) {sorted(unknown)}. Valid formats: {valid}.")

    write_json = "json" in normalized or "both" in normalized
    write_markdown = bool(normalized & {"markdown", "md", "both"})

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    default_stem = (
        "suite_audit_report"
        if isinstance(report, SuiteReport)
        else f"{report.module}_audit_report"
    )
    written = _write_format_pair(
        report,
        out_path,
        stem or default_stem,
        write_json=write_json,
        write_markdown=write_markdown,
    )

    if isinstance(report, SuiteReport):
        mod_dir = out_path / "modules"
        mod_dir.mkdir(parents=True, exist_ok=True)
        for mod_report in report.module_reports:
            written.extend(
                _write_format_pair(
                    mod_report,
                    mod_dir,
                    mod_report.module,
                    write_json=write_json,
                    write_markdown=write_markdown,
                )
            )

    return written
