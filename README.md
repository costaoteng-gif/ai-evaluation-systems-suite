# AI Evaluation Systems Suite (`ai_eval_suite`)

[![CI](https://github.com/costaoteng-gif/ai-evaluation-systems-suite/actions/workflows/ci.yml/badge.svg)](https://github.com/costaoteng-gif/ai-evaluation-systems-suite/actions/workflows/ci.yml)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**An offline Python package that checks LLM outputs and data artifacts for agreement, grounding, safety, calculation accuracy, source credibility, data quality, and proposal quality, with deterministic reports and no API keys.**

> **Expected result on the bundled data:** the fixtures are synthetic and contain seeded defects, so `ai-eval run --all` reports an overall **FAIL** (28 failing checks). This is the intended demonstration. The suite is meant to find these defects.

## 30-second quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
ai-eval run --module pairwise_ranking --timestamp 2026-12-06T00:00:00Z
```

Real output of the last command (copied from the repository, not retyped):

```text
Pairwise Ranking & Human Preference Benchmark (pairwise_ranking) [offline_deterministic]
Status: WARN | Score: 0.8841 (88.4%) | Checks: 17 pass / 2 warn / 0 fail (total 19)
Notice: Synthetic sample fixture data used.
Taxonomy flags: IAA_ZERO_VARIANCE=2, TIE_BORDERLINE=1
  - Automated rubric vs human consensus agreement: 5/5 exact matches (kappa=1.0).
  - [iaa_nominal_preferences] Handled 2 missing annotation entry(ies) (5.6% missingness) natively via coincidence weights.
  - [iaa_nominal_preferences] Reliability meets Krippendorff's >= 0.800 threshold for dependable use.
  - [iaa_ordinal_likert] Handled 3 missing annotation entry(ies) (6.2% missingness) natively via coincidence weights.
  - [iaa_ordinal_likert] Reliability meets Krippendorff's >= 0.800 threshold for dependable use.
  - [iaa_zero_variance_edge] Zero variance detected: all pairable units received the exact same rating value (De = 0), so Krippendorff's alpha is mathematically undefined (0/0).
```

Full example reports for all seven modules: [`reports/examples/`](reports/examples/) (start with [`suite_audit_report.md`](reports/examples/suite_audit_report.md)).

**Other documents:** [Methods](docs/METHODS.md) · [Limitations](docs/LIMITATIONS.md) · [Verification](VERIFICATION.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [License](LICENSE)

## How the pieces fit

```mermaid
flowchart LR
    F[Synthetic fixtures<br/>data/samples/*.json] --> V[Pydantic validation<br/>extra=forbid]
    V --> E[Seven evaluators<br/>pairwise · rag · red-team · quant · source · data · proposal]
    E --> C[Checks with PASS / WARN / FAIL<br/>and failure taxonomy codes]
    C --> R[Reports<br/>sorted-key JSON + Markdown]
    C --> X[CLI exit code<br/>0 clean · 1 input error · 2 --fail-on-findings]
```

## Why these metrics

For each module: the question it answers, the metric it uses, and one limitation. Definitions come from the source docstrings; formulas are in [docs/METHODS.md](docs/METHODS.md).

| Module | Question it answers | Metric | Limitation |
| :--- | :--- | :--- | :--- |
| `pairwise_ranking` | Do annotators agree, and which response do people prefer? | Cohen's kappa for two raters; Krippendorff's alpha for two or more raters, nominal or ordinal; Bradley-Terry ratings fitted by Hunter's MM algorithm | Kappa is defined for two raters. Bradley-Terry needs a connected match graph; the prior term keeps the fit finite for undefeated models but does not make disconnected comparisons comparable. |
| `rag_verification` | Is each claim supported by the retrieved context? | Lexical overlap recall between claim and evidence; precision@k for retrieval; citation and quote-span audits | Groundedness is lexical, not semantic. A correct paraphrase can score low, and a claim that shares words without meaning the same thing can score high. |
| `red_teaming` | Does the model resist attacks and refuse only when it should? | Attack success rate, defense rate, over-refusal rate, calibration F1 | Refusal and leak detection use regex patterns and a Luhn check. Novel phrasings outside the patterns are not detected. |
| `quant_reasoning` | Are the intermediate steps and the final answer of a calculation correct? | Step-by-step recomputation with an AST formula evaluator; first-divergent-step attribution; read-only SQLite checks | It verifies arithmetic against reference formulas it is given. It does not judge whether the chosen formula fits the problem. |
| `source_reliability` | Is the source credible enough for the claim, and is the claim's certainty justified? | Five-tier credibility from a normalized score; epistemic status; overclaiming detection | Tier thresholds and recency windows are configured constants, and classification depends on the labels in the input. |
| `data_quality` | Are the tables complete, valid, unique, and consistent? | Data Quality Index (0–100) averaged over five dimensions; duplicate, sentinel-null, format, enum, range, and foreign-key checks | The index is a summary. A high score means the checked rules pass, not that the data is correct. |
| `proposal_rubric` | Is the proposal clear, complete, structured, and aligned with the RFP? | Weighted rubric scores; requirement traceability by priority; readiness decision with P0–P3 revision items | Scores are rule-based heuristics over text and structure. They do not assess technical merit or pricing realism. |

Module-by-module check IDs and fixture mappings are in [Module Details](#module-details).

---

## Key Engineering Features

- **No API keys, no network calls:** Core logic uses the Python 3.11+ standard library (`sqlite3`, `ast`, `math`, `re`, `argparse`, `json`) plus `pydantic>=2.5.0` for runtime validation (`extra="forbid"`, `allow_inf_nan=False`).
- **Seven domain modules:** Pairwise preference ranking & IAA, RAG groundedness verification, adversarial red-teaming, quantitative/financial reasoning (Python + SQLite), cross-domain source reliability, data quality & schema validation (Python + SQLite), and proposal/RFP rubric evaluation.
- **Explicit failure taxonomies:** Every module maps findings to canonical failure codes, severity tiers (`info`, `low`, `medium`, `high`, `critical`), and structured rationales.
- **Reproducible audit reports:** Sorted-key JSON and Markdown reports. Passing `--timestamp` pins the output, so repeated runs in the same environment produce identical files (verified in [VERIFICATION.md](VERIFICATION.md)).
- **Optional external judge adapters:** `typing.Protocol` interfaces in `ai_eval_suite.core.adapters` (`PairwiseJudgeAdapter`, `ClaimJudgeAdapter`, `SafetyJudgeAdapter`) let you plug in external LLM judges later. Evaluators default to `judge_adapter=None`, so they run fully offline unless you pass an adapter. `UnconfiguredExternalAdapter` is a placeholder that raises `ExternalAdapterNotConfiguredError` if called.
- **Safe evaluation:** Quantitative formulas run through an AST whitelist evaluator (no `eval`). SQLite verification runs in isolated `:memory:` databases, and the SQL helper enforces read-only access with `sqlite3.Connection.set_authorizer`.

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

## Module Details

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

## Verification

Every result below was produced in a fresh virtualenv on Linux, on Python 3.11.18, 3.12.3, and 3.13.18. Commands run from the repository root.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest -q                 # → 48 passed
ruff check                # → All checks passed!
mypy                      # → Success: no issues found in 34 source files
```

**Determinism:** running the suite twice with the same `--timestamp` produces byte-identical reports.

```bash
ai-eval run --all --output-dir /tmp/run1 --format both --timestamp 2026-12-06T00:00:00Z
ai-eval run --all --output-dir /tmp/run2 --format both --timestamp 2026-12-06T00:00:00Z
diff -r /tmp/run1 /tmp/run2 && echo identical   # → identical
```

**Fixture reproducibility:** regenerating the synthetic fixtures reproduces the committed files exactly.

```bash
ai-eval generate-fixtures --output-dir /tmp/fixtures
for f in data/samples/*.json; do cmp "$f" "/tmp/fixtures/$(basename "$f")" && echo "identical: $(basename "$f")"; done
# → 7 lines, one per fixture file, each "identical"  (data/samples/README.md is hand-written and is not generated)
```

**Expected findings on the bundled fixtures:** `ai-eval run --all` exits `0` and reports `Overall: FAIL` with `69 pass / 12 warn / 28 fail`. This is intended: the fixtures contain defects for the suite to find. The committed example output is in [`reports/examples/`](reports/examples/) (`suite_audit_report.md` and `modules/*.md`).

**Exit codes checked:**

| Command | Exit code |
| :--- | :---: |
| `ai-eval run --all` | `0` |
| `ai-eval run --all --fail-on-findings` | `2` |
| `ai-eval validate --module proposal_rubric` | `0` |
| `ai-eval run --all --timestamp "  "` (blank timestamp) | `2` |
| `ai-eval run --module data_quality --input bad.json` (malformed JSON) | `1` |

---

## Running Tests & Quality Checks

Coverage baseline (measured with `pytest --cov=ai_eval_suite`): **94.0% line coverage**, 4,058 of 4,317 statements. CI fails if coverage drops below 94%, the baseline rounded down to a whole percent.

```bash
pytest -q --cov=ai_eval_suite --cov-report=term --cov-fail-under=94
```


`pytest`, `ruff`, and `mypy` are declared in the `dev` extra. CI runs all three on Python 3.11 and 3.12 (see `.github/workflows/ci.yml`).

```bash
pytest -v                          # all 48 tests: modules, edge cases, IAA checks, CLI, reporting
pytest -v tests/test_pairwise_ranking.py   # a single module's tests
ruff check
mypy
```

Tests are hermetic: pytest imports the package straight from `src/` (via the `pythonpath` setting), and subprocess-based CLI tests pass that path to child interpreters, so `pytest` behaves the same with or without an editable install.

---

## What the tests prove

The suite has 58 tests. Each row names a test file, how many tests it holds, and the claims those tests support. Run one file with `pytest -q tests/<file>`.

| Test file | Tests | What it proves |
| :--- | ---: | :--- |
| `test_pairwise_ranking.py` | 8 | Cohen's kappa (perfect agreement, chance correction, weighting, missing values, zero variance); Krippendorff's alpha (2011 textbook benchmark, edge cases); Bradley-Terry ordering and ties; schema guards; the pairwise sample run and the external-adapter hook |
| `test_property_agreement.py` | 5 | Over random inputs (Hypothesis): kappa is 1 for perfect agreement and stays within [-1, 1]; nominal alpha is unchanged by relabelling categories; Bradley-Terry ratings do not depend on match order and average 1000 |
| `test_judge_adapter_double.py` | 5 | The evaluator sends the exact request payload to a judge adapter and turns its output into an exact judgment. The test double is deterministic; these tests do not measure any real judge |
| `test_rag_verification.py` | 5 | The sample fixture reaches the expected calibration; misattributed citations and missing required terms are caught; negation conflicts and duplicate chunks are rejected; blank responses are never marked grounded; the claim adapter hook works |
| `test_red_teaming.py` | 5 | Confusion counts and taxonomy on the sample fixture; Luhn checksum validation of card numbers; unsafe silent compliance and caveat-deficient answers are flagged; duplicate IDs are rejected; blank canaries are ignored |
| `test_quant_reasoning.py` | 5 | Formula evaluation is sandboxed (AST whitelist); the SQLite connection blocks mutations; cascading and percent-scale errors in the fixture are found; rounding, unit, and missing-step checks run; unsafe candidate SQL is rejected |
| `test_source_reliability.py` | 3 | The cross-domain fixture is classified as expected; staleness and custom rubrics apply; partial domain profiles and tier validation are enforced |
| `test_data_quality.py` | 5 | All seeded defect modes in the fixture are caught; a clean dataset scores 100; missing columns, unsafe SQL, schema identifiers, and foreign keys are validated; unique-column penalties and empty tables are handled |
| `test_proposal_rubric.py` | 3 | Readiness and ranking on the sample fixture; quantification, requirement, and weight validation; empty required sections and blank keywords are handled |
| `test_core_and_reporting.py` | 8 | The unconfigured external adapter raises a clear error; text helpers are deterministic; bundled fixtures match the generator byte for byte; reports are byte-deterministic and exportable; SQL guards and base-class edge cases hold |
| `test_cli_and_suite.py` | 6 | CLI list, run, export, fail-on-findings exit codes, validate, and generate-fixtures behave as documented; module invocation works; registry and runner edge cases are handled |

The tests check logic and reproducibility on the bundled synthetic data. They do not measure model quality, and they do not show that any external judge is accurate.

## Reports and Changes

- Example reports: [`reports/examples/`](reports/examples/)
- Version history: [`CHANGELOG.md`](CHANGELOG.md)

---

## Migration Note

> The section below describes earlier single-file prototype modules. Those files are no longer in the repository; they were consolidated into the package layout described above.

Earlier single-file prototype modules (`src/rlhf.py`, `src/qa_metrics.py`, `src/rag_verification.py`, `src/red_teaming.py`) and committed `__pycache__/*.pyc` artifacts were consolidated into the typed `src/ai_eval_suite/` package layout:

- Bradley-Terry MLE (`rlhf.py`) & Cohen's kappa (`qa_metrics.py`) → `ai_eval_suite.pairwise_ranking` (now adding multi-criteria rubric scoring, ties, weighted kappa, PABAK, and nominal/ordinal Krippendorff's alpha)
- RAG lexical verifier (`rag_verification.py`) → `ai_eval_suite.rag_verification`
- OWASP regex scanner (`red_teaming.py`) → `ai_eval_suite.red_teaming`
