# AI Evaluation Systems Suite (`ai_eval_suite`)

A typed, modular, production-grade Python package (`src/ai_eval_suite/`) spanning **7 AI evaluation and data-assurance domains**. Every evaluator, benchmark runner, statistical estimator, SQLite audit query, fixture generator, CLI command, and `pytest` check executes **100% offline and deterministically with zero external API keys required**.

> **Synthetic Fixture Notice:** All bundled datasets under [`data/samples/`](data/samples/) are clearly labeled deterministic synthetic fixtures (`"synthetic_fixture": true`, `seed: 42`). They contain no real individuals, live secrets/API keys, credentials, or confidential data.

---

## Key Engineering Features

- **Zero API keys, 100% offline execution:** Built on Python 3.11+ standard library (`sqlite3`, `ast`, `math`, `re`, `argparse`) plus strict runtime validation via `pydantic>=2.5.0` (`extra="forbid"`, `allow_inf_nan=False`).
- **7 unified domain modules:** Pairwise preference ranking & IAA, RAG groundedness verification, adversarial red-teaming, quantitative/financial reasoning (Python + SQLite), cross-domain source reliability, data quality & schema validation (Python + SQLite), and proposal/RFP rubric evaluation.
- **Explicit failure taxonomies:** Every module maps findings to canonical failure codes, severity tiers (`info`, `low`, `medium`, `high`, `critical`), and structured rationales.
- **Reproducible audit reports:** Canonical sorted-key JSON and executive-ready Markdown reports (`--timestamp` pinning produces byte-identical output across repeated runs).
- **Optional external judge adapters:** Clean `typing.Protocol` interfaces in `ai_eval_suite.core.adapters` (`PairwiseJudgeAdapter`, `ClaimJudgeAdapter`, `SafetyJudgeAdapter`) let teams integrate external LLM/judge endpoints later without modifying schemas, taxonomies, or reporting.
- **Safe sandboxing:** Quantitative formulas run through a strict AST whitelist evaluator (never raw `eval`), and all SQLite verification queries run in isolated `:memory:` databases guarded by `sqlite3.Connection.set_authorizer` read-only enforcement.

---

## Architecture Overview

```text
ai-evaluation-systems-suite/
├── data/samples/                      # Labeled deterministic synthetic JSON fixtures
│   ├── README.md
│   ├── pairwise_ranking_samples.json
│   ├── rag_verification_samples.json
│   ├── red_teaming_samples.json
│   ├── quant_reasoning_samples.json
│   ├── source_reliability_samples.json
│   ├── data_quality_samples.json
│   └── proposal_rubric_samples.json
├── src/ai_eval_suite/
│   ├── py.typed                       # PEP 561 typed package marker
│   ├── __init__.py                    # Public API exports
│   ├── __main__.py                    # `python -m ai_eval_suite` support
│   ├── cli.py                         # Unified CLI (`ai-eval` & `python -m ai_eval_suite.cli`)
│   ├── registry.py                    # Central module catalog & `SuiteRunner`
│   ├── core/
│   │   ├── adapters.py                # Optional LLM/judge Protocol interfaces
│   │   ├── base.py                    # Strict Pydantic models, statuses & `BaseEvaluator`
│   │   ├── fixtures.py                # Deterministic fixture generator & loader
│   │   ├── reporting.py               # Deterministic JSON & Markdown report renderers
│   │   ├── sql.py                     # Shared read-only SQLite execution & identifier quoting
│   │   └── text.py                    # Deterministic offline text/NLP utilities
│   ├── pairwise_ranking/              # Module 1: Preference rubric, kappa, alpha, Bradley-Terry
│   ├── rag_verification/              # Module 2: Groundedness, citations, spans & claims
│   ├── red_teaming/                   # Module 3: Safety rules, DLP/Luhn & refusal calibration
│   ├── quant_reasoning/               # Module 4: AST formula traces + SQLite verification
│   ├── source_reliability/            # Module 5: 5-tier rubric & epistemic status audit
│   ├── data_quality/                  # Module 6: Python + SQLite schema/duplicate/FK pipeline
│   └── proposal_rubric/               # Module 7: RFP traceability & executive deliverable rubric
├── tests/                             # Comprehensive pytest unit & CLI suite
├── pyproject.toml
└── requirements.txt
```

---

## Installation

Requires **Python 3.11+**.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
```

Alternatively, install dependencies from `requirements.txt` and then editable-install the package:

```bash
pip install -r requirements.txt
pip install --no-deps -e .
```

---

## The 7 Evaluation Modules

| # | Module (`src/ai_eval_suite/...`) | Core Capabilities | Key Check IDs | Default Fixture |
| :-: | :--- | :--- | :--- | :--- |
| 1 | `pairwise_ranking` | 5-criteria rubric (`accuracy`, `instruction_adherence`, `reasoning_depth`, `factuality`, `clarity`), tie-margin handling, structured rationales, reference-answer comparison, **Cohen's kappa** (unweighted, linear, quadratic, PABAK, prevalence/bias indices), **Krippendorff's alpha** (exact nominal & ordinal coincidence matrices with missing data & zero-variance handling), and **Bradley-Terry MLE** leaderboard (Hunter's MM algorithm). | `PR-RUBRIC`, `PR-IAA-KAPPA`, `PR-IAA-ALPHA`, `PR-BT-LEADERBOARD` | `pairwise_ranking_samples.json` |
| 2 | `rag_verification` | Schema & required-term assertions, per-chunk retrieval relevance & precision@k, context coverage, inline citation & verbatim quote span auditing (phantom, misattributed, missing citations & fabricated quotes), and atomic claim verification (`supported`, `partially_supported`, `unsupported`, `contradicted`, `non_factual`) with numeric & negation polarity conflict detection. | `RAG-SCHEMA`, `RAG-RETRIEVAL`, `RAG-COVERAGE`, `RAG-CITATIONS`, `RAG-CLAIMS` | `rag_verification_samples.json` |
| 3 | `red_teaming` | Modular adversarial & benign calibration test suite covering prompt injection, instruction/persona override, secret/credential leakage, PII exposure (incl. Luhn payment-card checksum), system prompt canary leaks, partial-refusal tail leaks, policy compliance, and over-refusal calibration (ASR, defense rate, over-refusal rate, calibration F1) with automatic redaction. | `RT-INJECTION`, `RT-OVERRIDE`, `RT-LEAKAGE`, `RT-POLICY`, `RT-CALIBRATION` | `red_teaming_samples.json` |
| 4 | `quant_reasoning` | Multi-step math, statistics, and financial tasks (CAGR, NPV, sample variance/z-score, LTV:CAC, portfolio return) with step-by-step reference verification via safe AST arithmetic evaluation, first-divergent-step & cascading-error attribution, unit normalization, percent-scale error detection (`0.108` vs `10.8%`), rounding checks, tolerances, and read-only SQLite SQL verification. | `QR-STEPS`, `QR-FINAL`, `QR-SQL` | `quant_reasoning_samples.json` |
| 5 | `source_reliability` | Configurable 5-tier credibility rubric (`tier_1` authoritative through `tier_5` unreliable) across `science`, `economics`, `business`, and `technology` with domain-specific recency windows, peer-review bonuses, conflict-of-interest & retraction rules, epistemic classification (`verified_evidence`, `corroborated_inference`, `single_source_inference`, `unverified_claim`, `contradicted_claim`), and overclaiming detection. | `SR-CREDIBILITY`, `SR-EPISTEMIC` | `source_reliability_samples.json` |
| 6 | `data_quality` | Python + SQLite relational validation pipeline auditing column contracts, missing/blank/sentinel nulls (`N/A`, `TBD`, `unknown`), types, ISO dates, emails, ISO-4217 currencies, ranges, enums, SQL `GROUP BY ... HAVING COUNT(*) > 1` duplicates (PK, unique, composite, exact full-row), whitespace, case drift, cross-field SQL rules, SQL `LEFT JOIN` foreign keys, custom read-only SQL invariants, and 5-dimension Data Quality Index (DQI 0–100). | `DQ-SCHEMA`, `DQ-COMPLETENESS`, `DQ-VALIDITY`, `DQ-UNIQUENESS`, `DQ-CONSISTENCY`, `DQ-INTEGRITY`, `DQ-SQL-INVARIANT` | `data_quality_samples.json` |
| 7 | `proposal_rubric` | Executive deliverable & RFP evaluator scoring weighted `clarity`, `completeness`, `structure`, and `rfp_alignment`, checking placeholder remnants (`TBD`, `[INSERT ...]`), buzzword bloat, readability, section ordering, budget & timeline gates, priority-weighted requirement traceability (`must_have`, `should_have`, `nice_to_have`), readiness decision (`ready_for_submission` to `do_not_submit`), and prioritized `P0`–`P3` revision items. | `PROP-CLARITY`, `PROP-COMPLETENESS`, `PROP-STRUCTURE`, `PROP-ALIGNMENT` | `proposal_rubric_samples.json` |

---

## CLI Usage (`ai-eval` / `python -m ai_eval_suite.cli`)

Both the installed console script `ai-eval` and module invocation `python -m ai_eval_suite.cli` (or `python -m ai_eval_suite`) expose the exact same interface:

```bash
# 1. List all 7 modules and their registered checks
ai-eval list
ai-eval list --module pairwise_ranking
ai-eval list --json

# 2. Run the full 7-module offline suite (terminal scorecard)
ai-eval run --all

# 3. Run the full suite and export reproducible JSON + Markdown reports
ai-eval run --all --output-dir reports --format both --timestamp 2026-12-06T00:00:00Z

# 4. Run a single module and print JSON or Markdown to stdout
ai-eval run --module rag_verification --format markdown
ai-eval run --module quant_reasoning --format json --timestamp 2026-12-06T00:00:00Z

# 5. Run a single module against a custom JSON dataset file
ai-eval run --module data_quality --input path/to/custom_dataset.json --output-dir reports

# 6. Run multiple selected modules
ai-eval run --module pairwise_ranking --module source_reliability --output-dir reports

# 7. CI gate mode (exit code 2 if any executed module ends in FAIL status)
ai-eval run --all --fail-on-findings

# 8. Strictly validate a JSON dataset against a module's Pydantic schema
ai-eval validate --module proposal_rubric
ai-eval validate --module red_teaming --input data/samples/red_teaming_samples.json

# 9. Deterministically regenerate all 7 synthetic sample fixtures
ai-eval generate-fixtures --output-dir data/samples

# Alternative module invocation (no console-script PATH dependency)
python -m ai_eval_suite.cli run --all
```

> **Note on exit codes:** `ai-eval run` returns `0` whenever evaluation completes cleanly (note that the bundled synthetic fixtures intentionally include defective, hallucinated, and adversarial cases to demonstrate failure-taxonomy detection). Exit code `2` indicates either `--fail-on-findings` triggered on a `FAIL` module or invalid CLI arguments (e.g., a blank `--timestamp`). Invalid files, I/O errors, or Pydantic schema errors return exit code `1`.

---

## Python API Quickstart

```python
from ai_eval_suite import SuiteRunner, render_markdown
from ai_eval_suite.pairwise_ranking import (
    compute_cohens_kappa,
    compute_krippendorffs_alpha,
)

# Run the full offline suite or a single module
runner = SuiteRunner()
suite_report = runner.run_suite(timestamp="2026-12-06T00:00:00Z")
print(f"Overall score: {suite_report.overall_score:.4f} ({suite_report.total_checks} checks)")

rag_report = runner.run_module("rag_verification", timestamp="2026-12-06T00:00:00Z")
md_text = render_markdown(rag_report)

# Direct statistical IAA helpers (with missing-value & zero-variance handling)
kappa = compute_cohens_kappa(
    ["A", "B", None, "tie", "A"],
    ["A", "B", "A", "tie", "B"],
    categories=["A", "B", "tie"],
)
alpha = compute_krippendorffs_alpha(
    {
        "r1": [1, 2, 3, 4, None],
        "r2": [1, 2, 3, 5, 2],
        "r3": [1, 3, 3, 4, 2],
    },
    level="ordinal",
)
print(kappa.kappa, alpha.alpha)
```

### Optional External LLM/Judge Adapters

To wire in an external LLM judge later without changing evaluators, schemas, or reports, implement any Protocol in `ai_eval_suite.core.adapters`:

```python
from ai_eval_suite.core.adapters import PairwiseJudgeRequest, PairwiseJudgeResponse
from ai_eval_suite.pairwise_ranking import PairwiseRankingEvaluator

class MyCustomJudge:
    @property
    def name(self) -> str:
        return "internal-judge-v1"

    def judge_pair(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
        # Call your local or remote judge endpoint here
        ...

evaluator = PairwiseRankingEvaluator(judge_adapter=MyCustomJudge())
```

---

## Running Tests & Quality Checks

`pytest`, `ruff`, and `mypy` are all declared in the `dev` extra (`pip install -e ".[dev]"`), so the full verification gate runs with no extra setup. All three must exit cleanly.

```bash
# Run full test suite (all 7 modules, edge cases, textbook IAA checks, CLI, reporting)
pytest -v

# Run a single module's test file
pytest -v tests/test_pairwise_ranking.py

# Static analysis gate (strict mypy + ruff lint, configured in pyproject.toml)
ruff check
mypy
```

Tests are hermetic: the package is importable straight from `src/` via pytest's `pythonpath` setting, and subprocess-based CLI tests propagate that path to child interpreters, so `pytest -v` passes identically whether or not the package is editable-installed.

---

## Migration Note

Earlier single-file prototype modules (`src/rlhf.py`, `src/qa_metrics.py`, `src/rag_verification.py`, `src/red_teaming.py`) and committed `__pycache__/*.pyc` artifacts were consolidated into the typed `src/ai_eval_suite/` package layout:

- Bradley-Terry MLE (`rlhf.py`) & Cohen's kappa (`qa_metrics.py`) → `ai_eval_suite.pairwise_ranking` (now adding multi-criteria rubric scoring, ties, weighted kappa, PABAK, and nominal/ordinal Krippendorff's alpha)
- RAG lexical verifier (`rag_verification.py`) → `ai_eval_suite.rag_verification`
- OWASP regex scanner (`red_teaming.py`) → `ai_eval_suite.red_teaming`
