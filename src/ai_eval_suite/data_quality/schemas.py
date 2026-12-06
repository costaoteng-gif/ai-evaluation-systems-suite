"""Strict schemas for Module 6: Data Quality & Schema Validation Pipeline (Python + SQL)."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from ai_eval_suite.core.base import FixtureMetadata, Severity, StrictModel, ensure_unique_ids
from ai_eval_suite.core.sql import SAFE_SQL_IDENT_PATTERN


class ColumnType(StrEnum):
    """Supported logical column data types."""

    INTEGER = "integer"
    FLOAT = "float"
    STRING = "string"
    BOOLEAN = "boolean"
    DATE = "date"
    EMAIL = "email"
    CURRENCY_CODE = "currency_code"


class DefectMode(StrEnum):
    """Structured defect-mode taxonomy for data quality audits."""

    SCHEMA_MISSING_COLUMN = "DQ-01_SCHEMA_MISSING_COLUMN"
    SCHEMA_UNEXPECTED_COLUMN = "DQ-02_SCHEMA_UNEXPECTED_COLUMN"
    MISSING_VALUE = "DQ-03_MISSING_VALUE"
    SENTINEL_NULL = "DQ-04_SENTINEL_NULL"
    TYPE_ERROR = "DQ-05_TYPE_ERROR"
    FORMAT_VIOLATION = "DQ-06_FORMAT_VIOLATION"
    ENUM_VIOLATION = "DQ-07_ENUM_VIOLATION"
    RANGE_VIOLATION = "DQ-08_RANGE_VIOLATION"
    DUPLICATE_PRIMARY_KEY = "DQ-09_DUPLICATE_PRIMARY_KEY"
    DUPLICATE_ROW = "DQ-10_DUPLICATE_ROW"
    DUPLICATE_COMPOSITE_KEY = "DQ-11_DUPLICATE_COMPOSITE_KEY"
    CASE_INCONSISTENCY = "DQ-12_CASE_INCONSISTENCY"
    WHITESPACE_DEFECT = "DQ-13_WHITESPACE_DEFECT"
    CROSS_FIELD_CONFLICT = "DQ-14_CROSS_FIELD_CONFLICT"
    REFERENTIAL_INTEGRITY = "DQ-15_REFERENTIAL_INTEGRITY"
    SQL_INVARIANT_FAILURE = "DQ-16_SQL_INVARIANT_FAILURE"


class ColumnRule(StrictModel):
    """Schema & validation contract for a single column."""

    name: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)
    dtype: ColumnType
    required: bool = True
    nullable: bool = False
    unique: bool = False
    min_value: float | None = None
    max_value: float | None = None
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=1)
    regex: str | None = None
    allowed_values: list[str] | None = None
    check_case_drift: bool = False
    disallow_surrounding_whitespace: bool = True

    @field_validator("regex")
    @classmethod
    def _validate_regex(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"Invalid regex pattern {value!r}: {exc}") from exc
        return value

    @model_validator(mode="after")
    def _validate_bounds(self) -> ColumnRule:
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError(f"Column '{self.name}': min_value cannot exceed max_value.")
        if (
            self.min_length is not None
            and self.max_length is not None
            and self.min_length > self.max_length
        ):
            raise ValueError(f"Column '{self.name}': min_length cannot exceed max_length.")
        return self


class ForeignKeyRule(StrictModel):
    """Referential integrity constraint verified via SQLite LEFT JOIN."""

    column: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)
    ref_table: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)
    ref_column: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)


class CrossFieldRule(StrictModel):
    """Cross-column comparison verified inside SQLite (e.g., end_date >= start_date)."""

    rule_name: str = Field(..., min_length=1)
    left_column: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)
    operator: Literal["<", "<=", ">", ">=", "=", "!="]
    right_column: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)
    comparison_mode: Literal["numeric", "date_text"] = "numeric"
    description: str = ""


class SQLAuditQuery(StrictModel):
    """Custom read-only SQL invariant query; expected to return violation rows (0 = pass)."""

    query_id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)
    severity: Severity = Severity.HIGH
    max_allowed_violations: int = Field(default=0, ge=0)


class TableSpec(StrictModel):
    """Schema definition and inline synthetic/real records for one table."""

    table_name: str = Field(..., pattern=SAFE_SQL_IDENT_PATTERN)
    allow_extra_columns: bool = False
    primary_key: list[str] = Field(default_factory=list)
    composite_unique_keys: list[list[str]] = Field(default_factory=list)
    columns: list[ColumnRule] = Field(..., min_length=1)
    foreign_keys: list[ForeignKeyRule] = Field(default_factory=list)
    cross_field_rules: list[CrossFieldRule] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_refs(self) -> TableSpec:
        ctx = f"Table '{self.table_name}'"
        ensure_unique_ids((c.name for c in self.columns), "column rule name", context=ctx)
        ensure_unique_ids(
            (r.rule_name for r in self.cross_field_rules), "cross_field_rule name", context=ctx
        )
        col_set = {c.name for c in self.columns}
        for pk in self.primary_key:
            if pk not in col_set:
                raise ValueError(
                    f"Table '{self.table_name}' primary_key column '{pk}' not declared in columns."
                )
        for uk in self.composite_unique_keys:
            if len(uk) < 2:
                raise ValueError("composite_unique_keys entries must specify >= 2 columns.")
            for c in uk:
                if c not in col_set:
                    raise ValueError(
                        f"Table '{self.table_name}' composite key column '{c}' not declared."
                    )
        for fk in self.foreign_keys:
            if fk.column not in col_set:
                raise ValueError(
                    f"Table '{self.table_name}' foreign_key column '{fk.column}' not declared."
                )
        for cfr in self.cross_field_rules:
            if cfr.left_column not in col_set or cfr.right_column not in col_set:
                raise ValueError(
                    f"Table '{self.table_name}' cross-field rule '{cfr.rule_name}' references unknown column."
                )
        return self


class DefectRecord(StrictModel):
    """Structured defect entry classified into the DefectMode taxonomy."""

    table_name: str
    row_index: int | None = Field(
        default=None, description="0-based input row index when applicable."
    )
    column_name: str | None = None
    defect_mode: DefectMode
    severity: Severity
    observed_value: str | None = None
    message: str


class ColumnProfile(StrictModel):
    """Summary profile for a single column computed via Python + SQLite."""

    column_name: str
    dtype: ColumnType
    non_null_count: int = Field(..., ge=0)
    null_or_blank_count: int = Field(..., ge=0)
    sentinel_null_count: int = Field(..., ge=0)
    distinct_count: int = Field(..., ge=0)
    completeness_rate: float = Field(..., ge=0.0, le=1.0)
    defect_count: int = Field(..., ge=0)


class SQLAuditLogEntry(StrictModel):
    """Recorded SQL query executed against SQLite during the audit pipeline."""

    query_id: str
    table_name: str | None = None
    description: str
    sql: str
    violation_count: int = Field(..., ge=0)
    passed: bool
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)


class TableAuditSummary(StrictModel):
    """Per-table audit summary and 5-dimension Data Quality Index (0-100)."""

    table_name: str
    row_count: int = Field(..., ge=0)
    column_count: int = Field(..., ge=0)
    total_cells: int = Field(..., ge=0)
    defect_count: int = Field(..., ge=0)
    clean_row_count: int = Field(..., ge=0)
    clean_row_rate: float = Field(..., ge=0.0, le=1.0)
    duplicate_pk_groups: int = Field(..., ge=0)
    exact_duplicate_rows: int = Field(..., ge=0)
    completeness_score: float = Field(..., ge=0.0, le=1.0)
    uniqueness_score: float = Field(..., ge=0.0, le=1.0)
    validity_score: float = Field(..., ge=0.0, le=1.0)
    consistency_score: float = Field(..., ge=0.0, le=1.0)
    integrity_score: float = Field(..., ge=0.0, le=1.0)
    dqi_score: float = Field(..., ge=0.0, le=100.0)
    defect_mode_counts: dict[str, int] = Field(default_factory=dict)
    column_profiles: list[ColumnProfile] = Field(default_factory=list)


class DataQualityDataset(StrictModel):
    """Top-level validated input dataset for Module 6."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    sentinel_null_values: list[str] = Field(
        default_factory=lambda: ["n/a", "na", "null", "none", "tbd", "unknown", "-", "--"]
    )
    tables: list[TableSpec] = Field(..., min_length=1)
    custom_sql_queries: list[SQLAuditQuery] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_tables(self) -> DataQualityDataset:
        ensure_unique_ids((t.table_name for t in self.tables), "table_name")
        ensure_unique_ids((q.query_id for q in self.custom_sql_queries), "query_id")
        table_map = {t.table_name: {c.name for c in t.columns} for t in self.tables}
        for t in self.tables:
            for fk in t.foreign_keys:
                if fk.ref_table not in table_map:
                    raise ValueError(
                        f"Foreign key on '{t.table_name}.{fk.column}' references unknown table '{fk.ref_table}'."
                    )
                if fk.ref_column not in table_map[fk.ref_table]:
                    raise ValueError(
                        f"Foreign key on '{t.table_name}.{fk.column}' references unknown column "
                        f"'{fk.ref_table}.{fk.ref_column}'."
                    )
        return self
