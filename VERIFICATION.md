# Verification

This file records the commands in the README and docs, run in a fresh Python 3.11.18 virtualenv (`/usr/bin/python3.11 -m venv`, then `pip install -e ".[dev]"`) on Linux. The output below was captured from that run, not retyped.

Each step shows the command, then its exit code or result.

```text
## python: Python 3.11.18
$ pytest -q
48 passed in 1.21s
$ ruff check
All checks passed!
$ mypy
Success: no issues found in 34 source files
$ ai-eval list
exit=0  lines=66
$ ai-eval run --module pairwise_ranking --timestamp 2026-12-06T00:00:00Z
exit=0
$ ai-eval run --all
exit=0
Overall: FAIL | Score: 0.7109 (71.1%) | Checks: 69 pass / 12 warn / 28 fail (total 109)
$ ai-eval run --all --fail-on-findings
exit=2
$ ai-eval validate --module proposal_rubric
exit=0
$ ai-eval run --all --timestamp "  "
exit=2
$ ai-eval run --module data_quality --input bad.json
exit=1
$ determinism (two runs, diff -r)
identical
$ fixtures (cmp per file)
identical: data_quality_samples.json
identical: pairwise_ranking_samples.json
identical: proposal_rubric_samples.json
identical: quant_reasoning_samples.json
identical: rag_verification_samples.json
identical: red_teaming_samples.json
identical: source_reliability_samples.json
$ ai-eval run --all --output-dir reports/examples  (compared with the committed examples)
  Result: NOT byte-identical. Two kinds of difference, both expected:
  1. fixture_source: the committed examples contain the absolute path of the machine that generated them
     (/home/claude/costaoteng-gif/ai-evaluation-systems-suite/...). This run used /home/claude/ai-evaluation-systems-suite/...
     Every example report has this field, and it differs in every checkout location.
  2. expected_agreement (pairwise_ranking): 0.7537 in the committed examples (generated on Python 3.13.18)
     and 0.7538 on Python 3.11.18. This is a fourth-decimal rounding difference between interpreter versions.

```

## Summary

| Claim | Command | Result |
| :--- | :--- | :--- |
| 48 tests pass | `pytest -q` | 48 passed |
| Lint is clean | `ruff check` | All checks passed! |
| Strict types are clean | `mypy` | no issues in 34 files |
| Quickstart runs | `ai-eval run --module pairwise_ranking --timestamp 2026-12-06T00:00:00Z` | exit 0 |
| Bundled fixtures produce FAIL | `ai-eval run --all` | Overall FAIL, 69 pass / 12 warn / 28 fail |
| CI gate works | `ai-eval run --all --fail-on-findings` | exit 2 |
| Input errors are reported | `ai-eval run --module data_quality --input bad.json` | exit 1 |
| Blank timestamp is rejected | `ai-eval run --all --timestamp "  "` | exit 2 |
| Same timestamp gives identical output | two runs, then `diff -r` | identical (within one environment) |
| Fixtures regenerate exactly | `ai-eval generate-fixtures`, then `cmp` on 7 files | all identical |

## Known differences (not hidden)

- **Machine-specific path.** Each report includes `fixture_source`, an absolute path. Reports generated in one checkout will differ from reports generated in another. Making this path relative is a reporting change that this pass does not include.
- **Interpreter-version rounding.** `expected_agreement` for `pairwise_ranking` is 0.7537 in the committed examples (Python 3.13.18) and 0.7538 on Python 3.11.18. Determinism is guaranteed within an environment, not across interpreter versions.
- **Consequence.** The determinism claim in the README means "identical across repeated runs in the same environment". It does not mean identical across machines or Python versions.

## CI

The GitHub Actions workflow (`.github/workflows/ci.yml`) runs pytest, ruff, and mypy on Python 3.11 and 3.12. Its status is shown by the badge at the top of the README.
