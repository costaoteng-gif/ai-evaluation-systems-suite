"""Deterministic JSON and Markdown audit report renderers and file exporters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from ai_eval_suite.core.base import CheckStatus, ModuleReport, SuiteReport

_STATUS_BADGE: dict[CheckStatus, str] = {
    CheckStatus.PASS: "PASS",
    CheckStatus.WARN: "WARN",
    CheckStatus.FAIL: "FAIL",
    CheckStatus.SKIP: "SKIP",
}


def _fmt_value(value: Any) -> str:
    """Format scalar values cleanly for Markdown tables."""
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") if "." in f"{value:.4f}" else str(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, sort_keys=True)
    return str(value).replace("|", "\\|").replace("\n", " ")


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
        lines.append(f"{h2} Summary Metrics")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("| :--- | :--- |")
        for key in sorted(report.summary_metrics.keys()):
            lines.append(f"| `{key}` | {_fmt_value(report.summary_metrics[key])} |")
        lines.append("")

    if report.failure_taxonomy_counts:
        lines.append(f"{h2} Failure Taxonomy Breakdown")
        lines.append("")
        lines.append("| Failure Code | Count |")
        lines.append("| :--- | ---: |")
        for code, count in sorted(report.failure_taxonomy_counts.items()):
            lines.append(f"| `{code}` | {count} |")
        lines.append("")
    else:
        lines.append(f"{h2} Failure Taxonomy Breakdown")
        lines.append("")
        lines.append("_No failure taxonomy flags triggered._")
        lines.append("")

    if report.notes:
        lines.append(f"{h2} Calibration & Audit Notes")
        lines.append("")
        for note in report.notes:
            lines.append(f"- {note}")
        lines.append("")

    if report.checks:
        lines.append(f"{h2} Check Results")
        lines.append("")
        lines.append("| Item | Check | Status | Score | Severity | Failure Codes | Summary |")
        lines.append("| :--- | :--- | :--- | ---: | :--- | :--- | :--- |")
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
    ]
    for mod in report.module_reports:
        lines.append(
            f"| `{mod.module}` | {_fmt_value(mod.display_name)} | `{_STATUS_BADGE[mod.status]}` | "
            f"{mod.score:.4f} | {mod.passed_checks} | {mod.warned_checks} | {mod.failed_checks} | {mod.total_checks} |"
        )
    lines.append("")

    if report.failure_taxonomy_counts:
        lines.append("## Aggregate Failure Taxonomy")
        lines.append("")
        lines.append("| Failure Code | Count |")
        lines.append("| :--- | ---: |")
        for code, count in sorted(report.failure_taxonomy_counts.items()):
            lines.append(f"| `{code}` | {count} |")
        lines.append("")

    lines.append("---")
    lines.append("")
    for mod in report.module_reports:
        lines.append(render_module_markdown(mod, heading_level=2))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_markdown(report: ModuleReport | SuiteReport) -> str:
    """Render either a single ModuleReport or full SuiteReport to Markdown."""
    if isinstance(report, SuiteReport):
        return render_suite_markdown(report)
    return render_module_markdown(report)


def write_report_files(
    report: ModuleReport | SuiteReport,
    output_dir: str | Path,
    *,
    formats: Sequence[str] = ("json", "markdown"),
    stem: str | None = None,
) -> list[Path]:
    """Write JSON and/or Markdown report files to ``output_dir`` and return written paths."""
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    default_stem = (
        "suite_audit_report"
        if isinstance(report, SuiteReport)
        else f"{report.module}_audit_report"
    )
    file_stem = stem or default_stem

    written: list[Path] = []
    normalized = {f.lower() for f in formats}
    if "both" in normalized:
        normalized.update({"json", "markdown"})

    if "json" in normalized:
        json_file = out_path / f"{file_stem}.json"
        json_file.write_text(render_json(report), encoding="utf-8")
        written.append(json_file)

    if "markdown" in normalized or "md" in normalized:
        md_file = out_path / f"{file_stem}.md"
        md_file.write_text(render_markdown(report), encoding="utf-8")
        written.append(md_file)

    if isinstance(report, SuiteReport):
        # Also write per-module reports inside output_dir/modules/ for easy inspection
        mod_dir = out_path / "modules"
        mod_dir.mkdir(parents=True, exist_ok=True)
        for mod_report in report.module_reports:
            if "json" in normalized:
                p = mod_dir / f"{mod_report.module}.json"
                p.write_text(render_json(mod_report), encoding="utf-8")
                written.append(p)
            if "markdown" in normalized or "md" in normalized:
                p = mod_dir / f"{mod_report.module}.md"
                p.write_text(render_module_markdown(mod_report), encoding="utf-8")
                written.append(p)

    return written
