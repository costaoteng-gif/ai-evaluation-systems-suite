"""Tests for Module 6: Data Quality & Schema Validation Pipeline (Python + SQLite)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ai_eval_suite.core.base import CheckStatus
from ai_eval_suite.data_quality import (
    ColumnRule,
    ColumnType,
    DataQualityDataset,
    DataQualityEvaluator,
    DefectMode,
    ForeignKeyRule,
    SQLAuditQuery,
    TableSpec,
)
from ai_eval_suite.registry import SuiteRunner


def test_data_quality_sample_fixture_catches_all_seeded_defect_modes(
    runner: SuiteRunner, fixed_timestamp: str
) -> None:
    report = runner.run_module("data_quality", timestamp=fixed_timestamp)
    assert report.summary_metrics["tables_audited"] == 2
    assert report.summary_metrics["total_rows"] == 14
    assert report.summary_metrics["sql_queries_executed"] >= 10

    expected_modes = {
        DefectMode.SCHEMA_UNEXPECTED_COLUMN.value,
        DefectMode.SENTINEL_NULL.value,
        DefectMode.FORMAT_VIOLATION.value,
        DefectMode.ENUM_VIOLATION.value,
        DefectMode.RANGE_VIOLATION.value,
        DefectMode.DUPLICATE_PRIMARY_KEY.value,
        DefectMode.DUPLICATE_ROW.value,
        DefectMode.DUPLICATE_COMPOSITE_KEY.value,
        DefectMode.CASE_INCONSISTENCY.value,
        DefectMode.WHITESPACE_DEFECT.value,
        DefectMode.CROSS_FIELD_CONFLICT.value,
        DefectMode.REFERENTIAL_INTEGRITY.value,
        DefectMode.SQL_INVARIANT_FAILURE.value,
    }
    assert expected_modes.issubset(set(report.failure_taxonomy_counts.keys()))


def test_data_quality_clean_dataset_scores_perfect_100() -> None:
    ds = DataQualityDataset(
        tables=[
            TableSpec(
                table_name="products",
                primary_key=["sku"],
                columns=[
                    ColumnRule(name="sku", dtype=ColumnType.STRING, regex=r"^SKU-\d{3}$"),
                    ColumnRule(name="price_usd", dtype=ColumnType.FLOAT, min_value=0.01),
                    ColumnRule(name="units", dtype=ColumnType.INTEGER, min_value=0),
                    ColumnRule(name="active", dtype=ColumnType.BOOLEAN),
                ],
                rows=[
                    {"sku": "SKU-001", "price_usd": 19.99, "units": 10, "active": True},
                    {"sku": "SKU-002", "price_usd": 49.50, "units": 0, "active": False},
                ],
            )
        ],
        custom_sql_queries=[
            SQLAuditQuery(
                query_id="no_free_active",
                description="Active items must cost > 0.",
                sql="SELECT sku FROM products WHERE active = 1 AND price_usd <= 0",
            )
        ],
    )
    rep = DataQualityEvaluator().evaluate(ds, timestamp="2026-12-06T00:00:00Z")
    assert rep.status == CheckStatus.PASS
    assert rep.summary_metrics["mean_dqi_score"] == 100.0
    assert rep.summary_metrics["total_defects"] == 0
    assert rep.summary_metrics["clean_row_rate"] == 1.0


def test_data_quality_missing_column_type_error_and_unsafe_sql() -> None:
    ds = DataQualityDataset(
        tables=[
            TableSpec(
                table_name="metrics",
                columns=[
                    ColumnRule(name="id", dtype=ColumnType.INTEGER, required=True, nullable=False),
                    ColumnRule(name="score", dtype=ColumnType.FLOAT, required=True, nullable=False),
                ],
                rows=[
                    {"id": "not_an_int"},  # TYPE_ERROR + SCHEMA_MISSING_COLUMN(score)
                    {"id": 2, "score": None},  # MISSING_VALUE
                ],
            )
        ],
        custom_sql_queries=[
            SQLAuditQuery(
                query_id="bad_mutation",
                description="Attempt destructive SQL.",
                sql="DROP TABLE metrics",
            )
        ],
    )
    rep = DataQualityEvaluator().evaluate(ds)
    modes = rep.failure_taxonomy_counts
    assert DefectMode.TYPE_ERROR.value in modes
    assert DefectMode.SCHEMA_MISSING_COLUMN.value in modes
    assert DefectMode.MISSING_VALUE.value in modes
    assert DefectMode.SQL_INVARIANT_FAILURE.value in modes


def test_data_quality_schema_identifier_and_fk_validation() -> None:
    with pytest.raises(ValidationError):
        TableSpec(
            table_name="bad; DROP TABLE x",
            columns=[ColumnRule(name="id", dtype=ColumnType.INTEGER)],
        )
    with pytest.raises(ValidationError, match="unknown table"):
        DataQualityDataset(
            tables=[
                TableSpec(
                    table_name="child",
                    columns=[ColumnRule(name="parent_id", dtype=ColumnType.INTEGER)],
                    foreign_keys=[
                        ForeignKeyRule(column="parent_id", ref_table="missing_parent", ref_column="id")
                    ],
                )
            ]
        )
    with pytest.raises(ValidationError):
        ColumnRule(name="bad_rx", dtype=ColumnType.STRING, regex="[unclosed")
    with pytest.raises(ValidationError):
        ColumnRule(name="bad_range", dtype=ColumnType.FLOAT, min_value=10.0, max_value=1.0)


def test_data_quality_unique_column_penalty_bool_sqlite_and_empty_table() -> None:
    ds = DataQualityDataset(
        tables=[
            TableSpec(
                table_name="users",
                primary_key=["id"],
                columns=[
                    ColumnRule(name="id", dtype=ColumnType.INTEGER, nullable=False),
                    ColumnRule(name="email", dtype=ColumnType.EMAIL, unique=True, nullable=False),
                    ColumnRule(name="active", dtype=ColumnType.BOOLEAN, nullable=False),
                    ColumnRule(name="score", dtype=ColumnType.FLOAT, nullable=True),
                ],
                rows=[
                    {"id": 1, "email": "a@example.com", "active": True, "score": 1.5},
                    {"id": 2, "email": "A@EXAMPLE.COM", "active": False, "score": "inf"},
                ],
            ),
            TableSpec(
                table_name="empty_tbl",
                columns=[ColumnRule(name="id", dtype=ColumnType.INTEGER)],
                rows=[],
            ),
        ],
        custom_sql_queries=[
            SQLAuditQuery(
                query_id="active_flag_is_int",
                description="Boolean values load as integer 0/1 in SQLite.",
                sql="SELECT id FROM users WHERE active NOT IN (0, 1)",
            )
        ],
    )
    rep = DataQualityEvaluator().evaluate(ds)
    summaries = {s["table_name"]: s for s in rep.details["table_summaries"]}
    # Single-column unique=True duplicate must reduce uniqueness_score below 1.0
    assert summaries["users"]["uniqueness_score"] == 0.5
    assert DefectMode.DUPLICATE_COMPOSITE_KEY.value in rep.failure_taxonomy_counts
    # Non-finite string "inf" flagged as TYPE_ERROR
    assert DefectMode.TYPE_ERROR.value in rep.failure_taxonomy_counts
    # Boolean query passes with 0 violations
    sql_by_id = {q["query_id"]: q for q in rep.details["sql_audit_log"]}
    assert sql_by_id["active_flag_is_int"]["passed"] is True
    # Empty table avoids division-by-zero
    assert summaries["empty_tbl"]["dqi_score"] == 100.0

