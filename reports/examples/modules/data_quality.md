# Data Quality & Schema Validation Pipeline (Python + SQL) (`data_quality`)

- **Status:** `WARN`
- **Score:** `0.9272` (92.7%)
- **Checks:** `2` passed / `5` warned / `6` failed (total `13`)
- **Execution Mode:** `offline_deterministic`
- **Generated At:** `2026-12-06T00:00:00Z`
- **Fixture Source:** `/home/claude/costaoteng-gif/ai-evaluation-systems-suite/data/samples/data_quality_samples.json`
- **Synthetic Data Notice:** SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation and testing. Contains no real individuals, secrets, credentials, or confidential data.

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| `clean_row_rate` | 0.4286 |
| `clean_rows` | 6 |
| `distinct_defect_modes` | 13 |
| `mean_dqi_score` | 92.72 |
| `sql_queries_executed` | 12 |
| `sql_queries_passed` | 2 |
| `tables_audited` | 2 |
| `total_defects` | 20 |
| `total_rows` | 14 |

## Failure Taxonomy Breakdown

| Failure Code | Count |
| :--- | ---: |
| `DQ-02_SCHEMA_UNEXPECTED_COLUMN` | 1 |
| `DQ-04_SENTINEL_NULL` | 1 |
| `DQ-06_FORMAT_VIOLATION` | 2 |
| `DQ-07_ENUM_VIOLATION` | 1 |
| `DQ-08_RANGE_VIOLATION` | 1 |
| `DQ-09_DUPLICATE_PRIMARY_KEY` | 2 |
| `DQ-10_DUPLICATE_ROW` | 1 |
| `DQ-11_DUPLICATE_COMPOSITE_KEY` | 1 |
| `DQ-12_CASE_INCONSISTENCY` | 3 |
| `DQ-13_WHITESPACE_DEFECT` | 1 |
| `DQ-14_CROSS_FIELD_CONFLICT` | 3 |
| `DQ-15_REFERENTIAL_INTEGRITY` | 1 |
| `DQ-16_SQL_INVARIANT_FAILURE` | 2 |

## Calibration & Audit Notes

- Audited 2 table(s) (14 total rows) in isolated SQLite :memory: DB.
- Executed 12 deterministic SQL audit query(ies); detected 20 total defect(s) across 13 defect mode(s).
- Mean Data Quality Index (DQI): 92.72/100.0; clean rows: 6/14.

## Check Results

| Item | Check | Status | Score | Severity | Failure Codes | Summary |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `customers` | `DQ-SCHEMA` | `PASS` | 1.000 | `info` | - | Schema contract check on 'customers' (6 rows, 7 cols). |
| `customers` | `DQ-COMPLETENESS` | `WARN` | 0.976 | `medium` | `DQ-04_SENTINEL_NULL` | Completeness=97.62% (1 missing/sentinel issue(s)). |
| `customers` | `DQ-VALIDITY` | `WARN` | 0.976 | `medium` | `DQ-06_FORMAT_VIOLATION` | Validity=97.62% (1 type/format/enum/range violation(s)). |
| `customers` | `DQ-UNIQUENESS` | `FAIL` | 0.833 | `critical` | `DQ-09_DUPLICATE_PRIMARY_KEY` | Uniqueness=83.33% (pk_dup_groups=1, exact_dup_rows=0). |
| `customers` | `DQ-CONSISTENCY` | `WARN` | 0.929 | `medium` | `DQ-12_CASE_INCONSISTENCY`, `DQ-13_WHITESPACE_DEFECT` | Consistency=92.86% (3 whitespace/case/cross-field issue(s)). |
| `orders` | `DQ-SCHEMA` | `FAIL` | 0.875 | `high` | `DQ-02_SCHEMA_UNEXPECTED_COLUMN` | Schema contract check on 'orders' (8 rows, 8 cols). |
| `orders` | `DQ-COMPLETENESS` | `PASS` | 1.000 | `info` | - | Completeness=100.00% (0 missing/sentinel issue(s)). |
| `orders` | `DQ-VALIDITY` | `WARN` | 0.953 | `medium` | `DQ-06_FORMAT_VIOLATION`, `DQ-07_ENUM_VIOLATION`, `DQ-08_RANGE_VIOLATION` | Validity=95.31% (3 type/format/enum/range violation(s)). |
| `orders` | `DQ-UNIQUENESS` | `FAIL` | 0.750 | `critical` | `DQ-09_DUPLICATE_PRIMARY_KEY`, `DQ-11_DUPLICATE_COMPOSITE_KEY`, `DQ-10_DUPLICATE_ROW` | Uniqueness=75.00% (pk_dup_groups=1, exact_dup_rows=1). |
| `orders` | `DQ-CONSISTENCY` | `WARN` | 0.938 | `medium` | `DQ-12_CASE_INCONSISTENCY`, `DQ-14_CROSS_FIELD_CONFLICT` | Consistency=93.75% (4 whitespace/case/cross-field issue(s)). |
| `orders` | `DQ-INTEGRITY` | `FAIL` | 0.875 | `critical` | `DQ-15_REFERENTIAL_INTEGRITY` | Referential integrity=87.50% (1 orphan key(s)). |
| `sql_completed_orders_have_ship_date` | `DQ-SQL-INVARIANT` | `FAIL` | 0.000 | `high` | `DQ-16_SQL_INVARIANT_FAILURE` | Every completed order must record a non-null shipped_date. -> 1 violation(s) (limit 0). |
| `sql_positive_net_revenue` | `DQ-SQL-INVARIANT` | `FAIL` | 0.000 | `high` | `DQ-16_SQL_INVARIANT_FAILURE` | Net order value (gross_amount_usd - discount_usd) must be strictly positive for non-cancelled orders. -> 2 violation(s) (limit 0). |
