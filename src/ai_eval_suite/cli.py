"""Unified CLI entrypoint (``ai-eval`` and ``python -m ai_eval_suite.cli``)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from ai_eval_suite.core.base import (
    SUITE_VERSION,
    CheckStatus,
    ModuleReport,
    SuiteReport,
)
from ai_eval_suite.core.fixtures import generate_sample_fixtures
from ai_eval_suite.core.reporting import (
    render_json,
    render_markdown,
    write_report_files,
)
from ai_eval_suite.registry import (
    MODULE_ORDER,
    SuiteRunner,
    get_module_descriptor,
    list_modules,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-eval",
        description=(
            "AI Evaluation Systems Suite — 100% offline, deterministic evaluation CLI "
            "across 7 modules with zero external API keys required."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {SUITE_VERSION}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # 1. list
    p_list = subparsers.add_parser(
        "list",
        help="List all registered evaluation modules and their available checks.",
    )
    p_list.add_argument(
        "--module",
        "-m",
        choices=MODULE_ORDER,
        help="Show detailed checks for a single module.",
    )
    p_list.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output the module/check catalog as canonical JSON.",
    )

    # 2. run
    p_run = subparsers.add_parser(
        "run",
        help="Run one module, selected modules, or the full 7-module offline suite.",
    )
    p_run.add_argument(
        "--module",
        "-m",
        action="append",
        choices=MODULE_ORDER,
        help="Module to execute (may be passed multiple times). Omit or pass --all for all 7 modules.",
    )
    p_run.add_argument(
        "--all",
        action="store_true",
        dest="run_all",
        help="Run all 7 offline evaluation modules using bundled sample fixtures.",
    )
    p_run.add_argument(
        "--input",
        "-i",
        type=Path,
        help="Custom JSON dataset file path (only valid when running a single --module).",
    )
    p_run.add_argument(
        "--output-dir",
        "-o",
        type=Path,
        help="Directory where JSON and/or Markdown audit reports will be written.",
    )
    p_run.add_argument(
        "--format",
        "-f",
        choices=("summary", "json", "markdown", "both"),
        default="summary",
        help=(
            "Output format. When --output-dir is given, 'summary' writes both JSON and Markdown "
            "files and prints a concise terminal scorecard."
        ),
    )
    p_run.add_argument(
        "--timestamp",
        type=str,
        default=None,
        help="Optional fixed ISO-8601 UTC timestamp for byte-identical reproducible output.",
    )
    p_run.add_argument(
        "--fail-on-findings",
        action="store_true",
        help="Return exit code 2 if any executed module ends in FAIL status (useful for CI gates).",
    )

    # 3. generate-fixtures
    p_gen = subparsers.add_parser(
        "generate-fixtures",
        help="Deterministically generate labeled synthetic sample fixture JSON files.",
    )
    p_gen.add_argument(
        "--output-dir",
        "-o",
        type=Path,
        default=Path("data/samples"),
        help="Destination directory for synthetic fixture JSON files (default: data/samples).",
    )
    p_gen.add_argument(
        "--module",
        "-m",
        action="append",
        choices=MODULE_ORDER,
        help="Generate fixture(s) only for specific module(s).",
    )
    p_gen.add_argument(
        "--no-overwrite",
        action="store_true",
        help="Fail if a target fixture file already exists.",
    )

    # 4. validate
    p_val = subparsers.add_parser(
        "validate",
        help="Validate a JSON dataset strictly against a module's Pydantic schema.",
    )
    p_val.add_argument(
        "--module",
        "-m",
        required=True,
        choices=MODULE_ORDER,
        help="Target evaluation module schema.",
    )
    p_val.add_argument(
        "--input",
        "-i",
        type=Path,
        default=None,
        help="Path to JSON dataset file (defaults to bundled sample fixture).",
    )

    return parser


def _format_terminal_summary(report: ModuleReport | SuiteReport, written: list[Path]) -> str:
    lines: list[str] = []
    if isinstance(report, SuiteReport):
        lines.append(
            f"AI Evaluation Systems Suite v{report.suite_version} [{report.execution_mode.value}]"
        )
        lines.append(
            f"Overall: {report.overall_status.value.upper()} | "
            f"Score: {report.overall_score:.4f} ({report.overall_score * 100:.1f}%) | "
            f"Checks: {report.passed_checks} pass / {report.warned_checks} warn / "
            f"{report.failed_checks} fail (total {report.total_checks})"
        )
        lines.append("-" * 88)
        lines.append(f"{'MODULE':<22} {'STATUS':<7} {'SCORE':>7}  {'PASS':>5} {'WARN':>5} {'FAIL':>5}  {'FIXTURE'}")
        lines.append("-" * 88)
        for mod in report.module_reports:
            src_label = Path(mod.fixture_source).name if mod.fixture_source else "-"
            lines.append(
                f"{mod.module:<22} {mod.status.value.upper():<7} {mod.score:>7.4f}  "
                f"{mod.passed_checks:>5} {mod.warned_checks:>5} {mod.failed_checks:>5}  {src_label}"
            )
        lines.append("-" * 88)
    else:
        lines.append(f"{report.display_name} ({report.module}) [{report.execution_mode.value}]")
        lines.append(
            f"Status: {report.status.value.upper()} | "
            f"Score: {report.score:.4f} ({report.score * 100:.1f}%) | "
            f"Checks: {report.passed_checks} pass / {report.warned_checks} warn / "
            f"{report.failed_checks} fail (total {report.total_checks})"
        )
        if report.synthetic_data_used:
            lines.append("Notice: Synthetic sample fixture data used.")
        if report.failure_taxonomy_counts:
            top_codes = ", ".join(
                f"{k}={v}" for k, v in sorted(report.failure_taxonomy_counts.items())
            )
            lines.append(f"Taxonomy flags: {top_codes}")
        lines.extend(f"  - {note}" for note in report.notes)

    if written:
        lines.append("Exported reports:")
        lines.extend(f"  * {p}" for p in written)
    return "\n".join(lines)


def _cmd_list(args: argparse.Namespace) -> int:
    descriptors = (
        [get_module_descriptor(args.module)] if args.module else list_modules()
    )
    if args.as_json:
        payload = [d.to_catalog_dict() for d in descriptors]
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0

    print(f"Registered offline evaluation modules ({len(descriptors)}):")
    for idx, d in enumerate(descriptors, start=1):
        print(f"\n{idx}. {d.name} — {d.display_name}")
        print(f"   {d.description}")
        print(f"   Default fixture: data/samples/{d.default_fixture_filename}")
        print("   Checks:")
        for chk in d.checks():
            print(f"     - [{chk.check_id}] {chk.name}: {chk.description}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    if args.input is not None and (args.run_all or not args.module or len(args.module) != 1):
        print(
            "Error: --input can only be used when running exactly one --module.",
            file=sys.stderr,
        )
        return 2
    if args.timestamp is not None and not args.timestamp.strip():
        print("Error: --timestamp cannot be empty or whitespace.", file=sys.stderr)
        return 2

    runner = SuiteRunner()
    try:
        if args.module and not args.run_all and len(args.module) == 1:
            report: ModuleReport | SuiteReport = runner.run_module(
                args.module[0],
                input_path=args.input,
                timestamp=args.timestamp,
            )
        else:
            selected = None if (args.run_all or not args.module) else args.module
            report = runner.run_suite(selected, timestamp=args.timestamp)
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error loading dataset: {exc}", file=sys.stderr)
        return 1
    except ValidationError as exc:
        print(f"Schema validation error:\n{exc}", file=sys.stderr)
        return 1

    written: list[Path] = []
    if args.output_dir is not None:
        export_formats = (
            ("json", "markdown") if args.format in {"summary", "both"} else (args.format,)
        )
        try:
            written = write_report_files(report, args.output_dir, formats=export_formats)
        except (OSError, ValueError) as exc:
            print(f"Error writing reports: {exc}", file=sys.stderr)
            return 1

    if args.format == "json":
        print(render_json(report), end="")
    elif args.format == "markdown":
        print(render_markdown(report), end="")
    elif args.format == "both" and args.output_dir is None:
        print(render_markdown(report))
        print("<!-- JSON REPORT -->")
        print(render_json(report), end="")
    else:
        print(_format_terminal_summary(report, written))

    if args.fail_on_findings:
        failed = (
            report.overall_status == CheckStatus.FAIL
            if isinstance(report, SuiteReport)
            else report.status == CheckStatus.FAIL
        )
        if failed:
            return 2
    return 0


def _cmd_generate_fixtures(args: argparse.Namespace) -> int:
    try:
        written = generate_sample_fixtures(
            args.output_dir,
            modules=args.module,
            overwrite=not args.no_overwrite,
        )
    except (KeyError, OSError) as exc:
        print(f"Error generating fixtures: {exc}", file=sys.stderr)
        return 1
    print(f"Generated {len(written)} deterministic synthetic fixture file(s) in {args.output_dir}:")
    for p in written:
        print(f"  * {p}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    runner = SuiteRunner()
    try:
        _, source_label, schema_name = runner.validate_input(args.module, input_path=args.input)
    except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        print(f"INVALID ({args.module}): {exc}", file=sys.stderr)
        return 1
    except ValidationError as exc:
        print(f"INVALID ({args.module}) schema validation failed:\n{exc}", file=sys.stderr)
        return 1
    print(f"VALID: '{source_label}' conforms strictly to {schema_name} ({args.module}).")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit code."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "list":
        return _cmd_list(args)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "generate-fixtures":
        return _cmd_generate_fixtures(args)
    if args.command == "validate":
        return _cmd_validate(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
