# Quantitative & Financial Reasoning Benchmark (`quant_reasoning`)

- **Status:** `WARN`
- **Score:** `0.7060` (70.6%)
- **Checks:** `9` passed / `1` warned / `4` failed (total `14`)
- **Execution Mode:** `offline_deterministic`
- **Generated At:** `2026-12-06T00:00:00Z`
- **Fixture Source:** `/home/claude/costaoteng-gif/ai-evaluation-systems-suite/data/samples/quant_reasoning_samples.json`
- **Synthetic Data Notice:** SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation and testing. Contains no real individuals, secrets, credentials, or confidential data.

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| `calibration_accuracy` | 1 |
| `mean_step_accuracy` | 0.7667 |
| `passed_tasks` | 3 |
| `reference_verified_tasks` | 5 |
| `rounding_pass_count` | 5 |
| `sql_checks_passed` | 4 |
| `sql_checks_total` | 5 |
| `task_pass_rate` | 0.6 |
| `total_tasks` | 5 |
| `unit_pass_count` | 4 |

## Failure Taxonomy Breakdown

| Failure Code | Count |
| :--- | ---: |
| `CASCADING_ERROR` | 1 |
| `FORMULA_LOGIC_ERROR` | 1 |
| `PERCENT_SCALE_ERROR` | 2 |
| `SQL_VERIFICATION_FAILED` | 1 |
| `TOLERANCE_EXCEEDED` | 1 |

## Calibration & Audit Notes

- Evaluated 5 multi-step quantitative task(s); 3/5 fully passed all checks.
- 5/5 reference derivation(s) verified self-consistent via safe AST evaluator.
- SQLite read-only verification executed 5 SQL check(s) (4 passed).

## Check Results

| Item | Check | Status | Score | Severity | Failure Codes | Summary |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `QR-001` | `QR-STEPS` | `PASS` | 1.000 | `info` | - | 3/3 steps verified. |
| `QR-001` | `QR-FINAL` | `PASS` | 1.000 | `info` | - | 3-Year Revenue CAGR & Total Growth: final=20.0 % (expected 20.0 %, abs_err=0), steps=3/3, sql_ok=True. |
| `QR-001` | `QR-SQL` | `PASS` | 1.000 | `info` | - | SQLite SQL checks: 2/2 passed. |
| `QR-002` | `QR-STEPS` | `PASS` | 1.000 | `info` | - | 4/4 steps verified. |
| `QR-002` | `QR-FINAL` | `PASS` | 1.000 | `info` | - | 3-Year Project Net Present Value (NPV): final=20000.0 USD (expected 20000.0 USD, abs_err=0), steps=4/4, sql_ok=True. |
| `QR-002` | `QR-SQL` | `PASS` | 1.000 | `info` | - | SQLite SQL checks: 1/1 passed. |
| `QR-003` | `QR-STEPS` | `PASS` | 1.000 | `info` | - | 4/4 steps verified. |
| `QR-003` | `QR-FINAL` | `PASS` | 1.000 | `info` | - | Sample Standard Deviation & Z-Score: final=2.0 sigma (expected 2.0 sigma, abs_err=0), steps=4/4, sql_ok=True. |
| `QR-003` | `QR-SQL` | `PASS` | 1.000 | `info` | - | SQLite SQL checks: 1/1 passed. |
| `QR-004` | `QR-STEPS` | `FAIL` | 0.333 | `high` | `CASCADING_ERROR`, `FORMULA_LOGIC_ERROR` | 1/3 steps verified (first divergence: S2). |
| `QR-004` | `QR-FINAL` | `FAIL` | 0.000 | `high` | `TOLERANCE_EXCEEDED` | SaaS LTV:CAC Ratio (Intentional Cascading Step Error): final=2.5 x (expected 4.0 multiple, abs_err=1.5), steps=1/3, first_divergence=S2. |
| `QR-005` | `QR-STEPS` | `WARN` | 0.500 | `medium` | `PERCENT_SCALE_ERROR` | 1/2 steps verified (first divergence: S2). |
| `QR-005` | `QR-FINAL` | `FAIL` | 0.000 | `high` | `PERCENT_SCALE_ERROR` | Weighted Portfolio Return (Intentional Percent-Scale & SQL Error): final=0.108 % (expected 10.8 %, abs_err=10.69), steps=1/2, first_divergence=S2, sql_ok=False. |
| `QR-005` | `QR-SQL` | `FAIL` | 0.000 | `high` | `SQL_VERIFICATION_FAILED` | SQLite SQL checks: 0/1 passed. |
