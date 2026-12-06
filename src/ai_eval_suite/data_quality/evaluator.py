"""Module 6 Evaluator: Data Quality & Schema Validation Pipeline (Python + SQLite/SQL)."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime
from typing import Any

from ai_eval_suite.core.base import (
    BaseEvaluator,
    CheckDefinition,
    CheckResult,
    CheckStatus,
    ModuleReport,
    Severity,
    count_failure_codes,
    safe_mean,
)
from ai_eval_suite.core.sql import (
    UnsafeSQLError,
    execute_readonly_rows,
    quote_sql_ident,
)
from ai_eval_suite.data_quality.schemas import (
    ColumnProfile,
    ColumnRule,
    ColumnType,
    DataQualityDataset,
    DefectMode,
    DefectRecord,
    SQLAuditLogEntry,
    SQLAuditQuery,
    TableAuditSummary,
    TableSpec,
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ALT_DATE_RE = re.compile(r"^(?:\d{2}/\d{2}/\d{4}|\d{4}/\d{2}/\d{2}|\d{2}-\d{2}-\d{4})$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_STRICT_INT_RE = re.compile(r"^-?\d+$")

_INVERTED_OP: dict[str, str] = {
    "<": ">=",
    "<=": ">",
    ">": "<=",
    ">=": "<",
    "=": "!=",
    "!=": "=",
}

_SCHEMA_MODES = (
    DefectMode.SCHEMA_MISSING_COLUMN.value,
    DefectMode.SCHEMA_UNEXPECTED_COLUMN.value,
)
_COMPLETENESS_MODES = (
    DefectMode.MISSING_VALUE.value,
    DefectMode.SENTINEL_NULL.value,
)
_VALIDITY_MODES = (
    DefectMode.TYPE_ERROR.value,
    DefectMode.FORMAT_VIOLATION.value,
    DefectMode.ENUM_VIOLATION.value,
    DefectMode.RANGE_VIOLATION.value,
)
_UNIQUENESS_MODES = (
    DefectMode.DUPLICATE_PRIMARY_KEY.value,
    DefectMode.DUPLICATE_COMPOSITE_KEY.value,
    DefectMode.DUPLICATE_ROW.value,
)
_CONSISTENCY_MODES = (
    DefectMode.CASE_INCONSISTENCY.value,
    DefectMode.WHITESPACE_DEFECT.value,
    DefectMode.CROSS_FIELD_CONFLICT.value,
)


def _is_valid_iso_date(value: str) -> bool:
    if not _ISO_DATE_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _coerce_numeric(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        parsed = float(val)
        return parsed if math.isfinite(parsed) else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            parsed = float(s)
        except ValueError:
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def _is_strict_integer(val: Any) -> tuple[bool, int | None]:
    if isinstance(val, bool) or val is None:
        return False, None
    if isinstance(val, int):
        return True, val
    if isinstance(val, float):
        if math.isfinite(val) and val.is_integer():
            return True, int(val)
        return False, None
    if isinstance(val, str) and _STRICT_INT_RE.match(val.strip()):
        return True, int(val.strip())
    return False, None


def _is_strict_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return True
    if isinstance(val, str) and val.strip().lower() in {"true", "false", "0", "1"}:
        return True
    return isinstance(val, int) and val in {0, 1}


def _sqlite_value(val: Any) -> Any:
    """Convert arbitrary row values into SQLite-safe scalar bindings."""
    if val is None:
        return None
    if isinstance(val, bool):
        return 1 if val else 0
    if isinstance(val, float):
        return val if math.isfinite(val) else str(val)
    if isinstance(val, (int, str)):
        return val
    return json.dumps(val, sort_keys=True, default=str)


def _parse_row_indices(raw_indices: Any) -> list[int]:
    return [int(x) for x in str(raw_indices).split(",") if x]


def _non_empty_sql(col_ident: str) -> str:
    return f"{col_ident} IS NOT NULL AND TRIM(CAST({col_ident} AS TEXT)) != ''"


class DataQualityEvaluator(BaseEvaluator[DataQualityDataset]):
    """Python + SQLite data quality, duplicate, consistency, and referential integrity auditor."""

    module_name = "data_quality"
    display_name = "Data Quality & Schema Validation Pipeline (Python + SQL)"
    description = (
        "Automated schema validation, SQLite-backed duplicate detection, missing/sentinel field "
        "audits, inconsistency checks, referential integrity, and defect-mode classification."
    )

    @classmethod
    def input_schema(cls) -> type[DataQualityDataset]:
        return DataQualityDataset

    @classmethod
    def available_checks(cls) -> list[CheckDefinition]:
        return [
            CheckDefinition(
                check_id="DQ-SCHEMA",
                name="Schema Contract & Column Presence",
                description="Detects missing required columns and unexpected extra columns per row.",
                category="schema",
                failure_codes=list(_SCHEMA_MODES),
            ),
            CheckDefinition(
                check_id="DQ-COMPLETENESS",
                name="Missing, Blank & Sentinel-Null Audit",
                description="Audits NULLs, blank strings, and placeholder sentinels (N/A, TBD, unknown).",
                category="completeness",
                failure_codes=list(_COMPLETENESS_MODES),
            ),
            CheckDefinition(
                check_id="DQ-VALIDITY",
                name="Type, Format, Range & Enum Validation",
                description="Checks data types, ISO dates, emails, currencies, regex patterns, ranges, and enums.",
                category="validity",
                failure_codes=list(_VALIDITY_MODES),
            ),
            CheckDefinition(
                check_id="DQ-UNIQUENESS",
                name="SQLite Duplicate Detection (PK, Composite, Exact Row)",
                description="Runs SQL GROUP BY ... HAVING COUNT(*) > 1 across primary, composite, and full-row keys.",
                category="uniqueness",
                failure_codes=list(_UNIQUENESS_MODES),
            ),
            CheckDefinition(
                check_id="DQ-CONSISTENCY",
                name="Whitespace, Case Drift & Cross-Field SQL Rules",
                description="Identifies case drift, surrounding whitespace, alternate date formats, and cross-column conflicts.",
                category="consistency",
                failure_codes=list(_CONSISTENCY_MODES),
            ),
            CheckDefinition(
                check_id="DQ-INTEGRITY",
                name="SQLite Referential Integrity (Foreign Keys)",
                description="Executes SQL LEFT JOIN checks detecting orphaned foreign-key values across tables.",
                category="integrity",
                failure_codes=[DefectMode.REFERENTIAL_INTEGRITY.value],
            ),
            CheckDefinition(
                check_id="DQ-SQL-INVARIANT",
                name="Custom Read-Only SQL Invariant Audits",
                description="Executes user-supplied read-only SELECT queries checking domain invariants.",
                category="sql_invariants",
                failure_codes=[DefectMode.SQL_INVARIANT_FAILURE.value],
            ),
        ]

    @staticmethod
    def _load_sqlite(tables: list[TableSpec]) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        affinity_map = {
            ColumnType.INTEGER: "NUMERIC",
            ColumnType.FLOAT: "NUMERIC",
            ColumnType.BOOLEAN: "INTEGER",
        }
        for table in tables:
            cols_ddl = ['"_row_idx" INTEGER NOT NULL']
            cols_ddl.extend(
                f"{quote_sql_ident(col.name)} {affinity_map.get(col.dtype, 'TEXT')}"
                for col in table.columns
            )
            qt = quote_sql_ident(table.table_name)
            conn.execute(f"CREATE TABLE {qt} ({', '.join(cols_ddl)})")

            if table.rows:
                col_names = [c.name for c in table.columns]
                quoted_cols = ", ".join(['"_row_idx"', *(quote_sql_ident(c) for c in col_names)])
                placeholders = ", ".join(["?"] * (len(col_names) + 1))
                insert_sql = f"INSERT INTO {qt} ({quoted_cols}) VALUES ({placeholders})"
                payload = [
                    (idx, *(_sqlite_value(row.get(c)) for c in col_names))
                    for idx, row in enumerate(table.rows)
                ]
                conn.executemany(insert_sql, payload)
        conn.commit()
        return conn

    @staticmethod
    def _defect(
        table_name: str,
        mode: DefectMode,
        severity: Severity,
        message: str,
        *,
        row_index: int | None = None,
        column_name: str | None = None,
        observed_value: str | None = None,
    ) -> DefectRecord:
        return DefectRecord(
            table_name=table_name,
            row_index=row_index,
            column_name=column_name,
            defect_mode=mode,
            severity=severity,
            observed_value=observed_value,
            message=message,
        )

    def _validate_cell(
        self,
        table_name: str,
        row_idx: int,
        rule: ColumnRule,
        raw_val: Any,
        sentinels: set[str],
        compiled_regex: re.Pattern[str] | None,
    ) -> list[DefectRecord]:
        defects: list[DefectRecord] = []

        if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
            if not rule.nullable:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.MISSING_VALUE,
                        Severity.HIGH,
                        f"Required non-null column '{rule.name}' is missing or blank.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=repr(raw_val),
                    )
                )
            return defects

        if isinstance(raw_val, str) and raw_val.strip().lower() in sentinels:
            defects.append(
                self._defect(
                    table_name,
                    DefectMode.SENTINEL_NULL,
                    Severity.MEDIUM if rule.nullable else Severity.HIGH,
                    f"Placeholder sentinel null '{raw_val}' found in column '{rule.name}'.",
                    row_index=row_idx,
                    column_name=rule.name,
                    observed_value=raw_val,
                )
            )
            return defects

        if (
            isinstance(raw_val, str)
            and rule.disallow_surrounding_whitespace
            and raw_val != raw_val.strip()
        ):
            defects.append(
                self._defect(
                    table_name,
                    DefectMode.WHITESPACE_DEFECT,
                    Severity.LOW,
                    f"Surrounding whitespace detected in '{rule.name}'.",
                    row_index=row_idx,
                    column_name=rule.name,
                    observed_value=repr(raw_val),
                )
            )

        str_clean = raw_val.strip() if isinstance(raw_val, str) else str(raw_val)
        num_val: float | None = None

        if rule.dtype == ColumnType.INTEGER:
            ok_int, parsed_int = _is_strict_integer(raw_val)
            if not ok_int:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.TYPE_ERROR,
                        Severity.HIGH,
                        f"Expected integer in '{rule.name}', got {raw_val!r}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )
                return defects
            num_val = float(parsed_int) if parsed_int is not None else None

        elif rule.dtype == ColumnType.FLOAT:
            num_val = _coerce_numeric(raw_val)
            if num_val is None:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.TYPE_ERROR,
                        Severity.HIGH,
                        f"Expected finite numeric float in '{rule.name}', got {raw_val!r}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )
                return defects

        elif rule.dtype == ColumnType.BOOLEAN:
            if not _is_strict_bool(raw_val):
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.TYPE_ERROR,
                        Severity.MEDIUM,
                        f"Expected boolean in '{rule.name}', got {raw_val!r}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )
                return defects

        elif rule.dtype == ColumnType.DATE:
            if not isinstance(raw_val, str) or not _is_valid_iso_date(str_clean):
                hint = (
                    " (non-ISO alternate date format)"
                    if isinstance(raw_val, str) and _ALT_DATE_RE.match(str_clean)
                    else ""
                )
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.FORMAT_VIOLATION,
                        Severity.MEDIUM,
                        f"Invalid ISO date (YYYY-MM-DD) in '{rule.name}': {raw_val!r}{hint}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )

        elif rule.dtype == ColumnType.EMAIL:
            if not isinstance(raw_val, str) or not _EMAIL_RE.match(str_clean):
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.FORMAT_VIOLATION,
                        Severity.MEDIUM,
                        f"Malformed email address in '{rule.name}': {raw_val!r}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )

        elif rule.dtype == ColumnType.CURRENCY_CODE:
            if not isinstance(raw_val, str) or not _ISO_CURRENCY_RE.match(str_clean):
                if isinstance(raw_val, str) and _ISO_CURRENCY_RE.match(str_clean.upper()):
                    defects.append(
                        self._defect(
                            table_name,
                            DefectMode.CASE_INCONSISTENCY,
                            Severity.LOW,
                            f"Currency code '{str_clean}' in '{rule.name}' should be uppercase ISO-4217.",
                            row_index=row_idx,
                            column_name=rule.name,
                            observed_value=str(raw_val),
                        )
                    )
                else:
                    defects.append(
                        self._defect(
                            table_name,
                            DefectMode.FORMAT_VIOLATION,
                            Severity.MEDIUM,
                            f"Invalid 3-letter ISO currency code in '{rule.name}': {raw_val!r}.",
                            row_index=row_idx,
                            column_name=rule.name,
                            observed_value=str(raw_val),
                        )
                    )

        elif rule.dtype == ColumnType.STRING:
            if not isinstance(raw_val, str):
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.TYPE_ERROR,
                        Severity.MEDIUM,
                        f"Expected string in '{rule.name}', got {type(raw_val).__name__}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=repr(raw_val),
                    )
                )
            else:
                if rule.min_length is not None and len(str_clean) < rule.min_length:
                    defects.append(
                        self._defect(
                            table_name,
                            DefectMode.FORMAT_VIOLATION,
                            Severity.LOW,
                            f"String length {len(str_clean)} < min_length {rule.min_length} in '{rule.name}'.",
                            row_index=row_idx,
                            column_name=rule.name,
                            observed_value=str_clean,
                        )
                    )
                if rule.max_length is not None and len(str_clean) > rule.max_length:
                    defects.append(
                        self._defect(
                            table_name,
                            DefectMode.FORMAT_VIOLATION,
                            Severity.LOW,
                            f"String length {len(str_clean)} > max_length {rule.max_length} in '{rule.name}'.",
                            row_index=row_idx,
                            column_name=rule.name,
                            observed_value=str_clean[:40],
                        )
                    )

        if num_val is not None:
            if rule.min_value is not None and num_val < rule.min_value:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.RANGE_VIOLATION,
                        Severity.HIGH,
                        f"Value {num_val} in '{rule.name}' below min_value {rule.min_value}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )
            if rule.max_value is not None and num_val > rule.max_value:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.RANGE_VIOLATION,
                        Severity.HIGH,
                        f"Value {num_val} in '{rule.name}' exceeds max_value {rule.max_value}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str(raw_val),
                    )
                )

        if rule.allowed_values is not None and str_clean not in rule.allowed_values:
            lower_map = {av.lower(): av for av in rule.allowed_values}
            if str_clean.lower() in lower_map:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.CASE_INCONSISTENCY,
                        Severity.LOW,
                        (
                            f"Case inconsistency in '{rule.name}': got '{str_clean}', "
                            f"canonical value is '{lower_map[str_clean.lower()]}'."
                        ),
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str_clean,
                    )
                )
            else:
                defects.append(
                    self._defect(
                        table_name,
                        DefectMode.ENUM_VIOLATION,
                        Severity.MEDIUM,
                        f"Value '{str_clean}' in '{rule.name}' not in allowed enum {rule.allowed_values}.",
                        row_index=row_idx,
                        column_name=rule.name,
                        observed_value=str_clean,
                    )
                )

        if compiled_regex is not None and not compiled_regex.match(str_clean):
            defects.append(
                self._defect(
                    table_name,
                    DefectMode.FORMAT_VIOLATION,
                    Severity.MEDIUM,
                    f"Value '{str_clean}' in '{rule.name}' failed pattern '{rule.regex}'.",
                    row_index=row_idx,
                    column_name=rule.name,
                    observed_value=str_clean,
                )
            )

        return defects

    def _audit_schema_and_cells(
        self,
        table: TableSpec,
        sentinels: set[str],
        defects: list[DefectRecord],
        dirty_rows: set[int],
    ) -> tuple[Counter[str], Counter[str]]:
        tname = table.table_name
        declared_cols = {c.name for c in table.columns}
        required_cols = {c.name for c in table.columns if c.required}
        compiled_regex = {
            c.name: re.compile(c.regex) for c in table.columns if c.regex is not None
        }
        null_blank_counts: Counter[str] = Counter()
        sentinel_counts: Counter[str] = Counter()

        for r_idx, row in enumerate(table.rows):
            row_keys = set(row.keys())
            for missing_col in sorted(required_cols - row_keys):
                defects.append(
                    self._defect(
                        tname,
                        DefectMode.SCHEMA_MISSING_COLUMN,
                        Severity.HIGH,
                        f"Row {r_idx} is missing required column '{missing_col}'.",
                        row_index=r_idx,
                        column_name=missing_col,
                    )
                )
                dirty_rows.add(r_idx)

            if not table.allow_extra_columns:
                for extra_col in sorted(row_keys - declared_cols):
                    defects.append(
                        self._defect(
                            tname,
                            DefectMode.SCHEMA_UNEXPECTED_COLUMN,
                            Severity.LOW,
                            f"Row {r_idx} contains undeclared column '{extra_col}'.",
                            row_index=r_idx,
                            column_name=extra_col,
                            observed_value=str(row.get(extra_col)),
                        )
                    )
                    dirty_rows.add(r_idx)

            for rule in table.columns:
                if rule.name not in row:
                    if not rule.required:
                        null_blank_counts[rule.name] += 1
                    continue
                val = row[rule.name]
                if val is None or (isinstance(val, str) and val.strip() == ""):
                    null_blank_counts[rule.name] += 1
                elif isinstance(val, str) and val.strip().lower() in sentinels:
                    sentinel_counts[rule.name] += 1

                cell_defs = self._validate_cell(
                    tname, r_idx, rule, val, sentinels, compiled_regex.get(rule.name)
                )
                if cell_defs:
                    defects.extend(cell_defs)
                    dirty_rows.add(r_idx)

        return null_blank_counts, sentinel_counts

    def _audit_duplicates(
        self,
        conn: sqlite3.Connection,
        table: TableSpec,
        defects: list[DefectRecord],
        dirty_rows: set[int],
        sql_log: list[SQLAuditLogEntry],
    ) -> tuple[int, int, int, int]:
        """Return ``(dup_pk_groups, dup_pk_extra_rows, exact_dup_extra_rows, dup_other_extra_rows)``."""
        tname = table.table_name
        qt = quote_sql_ident(tname)

        dup_pk_groups = 0
        dup_pk_extra_rows = 0
        if table.primary_key:
            pk_cols = ", ".join(quote_sql_ident(c) for c in table.primary_key)
            not_null = " AND ".join(_non_empty_sql(quote_sql_ident(c)) for c in table.primary_key)
            pk_sql = (
                f"SELECT {pk_cols}, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
                f"FROM {qt} WHERE {not_null} GROUP BY {pk_cols} HAVING COUNT(*) > 1"
            )
            pk_dups = execute_readonly_rows(conn, pk_sql)
            dup_pk_groups = len(pk_dups)
            for row in pk_dups:
                cnt = int(row["dup_count"])
                dup_pk_extra_rows += cnt - 1
                indices = _parse_row_indices(row["row_indices"])
                dirty_rows.update(indices[1:])
                key_repr = ", ".join(f"{c}={row[c]!r}" for c in table.primary_key)
                defects.append(
                    self._defect(
                        tname,
                        DefectMode.DUPLICATE_PRIMARY_KEY,
                        Severity.CRITICAL,
                        f"Duplicate primary key ({key_repr}) appears {cnt} times (rows {indices}).",
                        row_index=indices[1] if len(indices) > 1 else None,
                        column_name=",".join(table.primary_key),
                        observed_value=key_repr,
                    )
                )
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=f"{tname}_dup_pk",
                    table_name=tname,
                    description=f"Primary key uniqueness check on ({', '.join(table.primary_key)})",
                    sql=pk_sql,
                    violation_count=dup_pk_groups,
                    passed=dup_pk_groups == 0,
                    sample_rows=pk_dups[:5],
                )
            )

        dup_other_extra = 0
        for rule in table.columns:
            if not rule.unique or table.primary_key == [rule.name]:
                continue
            qc = quote_sql_ident(rule.name)
            u_sql = (
                f"SELECT {qc} AS val, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
                f"FROM {qt} WHERE {_non_empty_sql(qc)} "
                f"GROUP BY LOWER(TRIM(CAST({qc} AS TEXT))) HAVING COUNT(*) > 1"
            )
            u_dups = execute_readonly_rows(conn, u_sql)
            for row in u_dups:
                dup_other_extra += int(row["dup_count"]) - 1
                indices = _parse_row_indices(row["row_indices"])
                dirty_rows.update(indices[1:])
                defects.append(
                    self._defect(
                        tname,
                        DefectMode.DUPLICATE_COMPOSITE_KEY,
                        Severity.HIGH,
                        f"Duplicate value {row['val']!r} in unique column '{rule.name}' (rows {indices}).",
                        row_index=indices[1] if len(indices) > 1 else None,
                        column_name=rule.name,
                        observed_value=str(row["val"]),
                    )
                )
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=f"{tname}_unique_{rule.name}",
                    table_name=tname,
                    description=f"Unique constraint check on '{rule.name}'",
                    sql=u_sql,
                    violation_count=len(u_dups),
                    passed=len(u_dups) == 0,
                    sample_rows=u_dups[:5],
                )
            )

        for uk_idx, uk_cols in enumerate(table.composite_unique_keys, start=1):
            q_cols = ", ".join(quote_sql_ident(c) for c in uk_cols)
            not_null = " AND ".join(f"{quote_sql_ident(c)} IS NOT NULL" for c in uk_cols)
            c_sql = (
                f"SELECT {q_cols}, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
                f"FROM {qt} WHERE {not_null} GROUP BY {q_cols} HAVING COUNT(*) > 1"
            )
            c_dups = execute_readonly_rows(conn, c_sql)
            for row in c_dups:
                dup_other_extra += int(row["dup_count"]) - 1
                indices = _parse_row_indices(row["row_indices"])
                dirty_rows.update(indices[1:])
                key_repr = ", ".join(f"{c}={row[c]!r}" for c in uk_cols)
                defects.append(
                    self._defect(
                        tname,
                        DefectMode.DUPLICATE_COMPOSITE_KEY,
                        Severity.HIGH,
                        f"Duplicate composite key ({key_repr}) across rows {indices}.",
                        row_index=indices[1] if len(indices) > 1 else None,
                        column_name=",".join(uk_cols),
                        observed_value=key_repr,
                    )
                )
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=f"{tname}_dup_composite_{uk_idx}",
                    table_name=tname,
                    description=f"Composite uniqueness check on ({', '.join(uk_cols)})",
                    sql=c_sql,
                    violation_count=len(c_dups),
                    passed=len(c_dups) == 0,
                    sample_rows=c_dups[:5],
                )
            )

        all_col_sql = ", ".join(quote_sql_ident(c.name) for c in table.columns)
        full_dup_sql = (
            f"SELECT {all_col_sql}, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
            f"FROM {qt} GROUP BY {all_col_sql} HAVING COUNT(*) > 1"
        )
        exact_dups = execute_readonly_rows(conn, full_dup_sql)
        exact_dup_extra_rows = sum(int(d["dup_count"]) - 1 for d in exact_dups)
        for row in exact_dups:
            indices = _parse_row_indices(row["row_indices"])
            dirty_rows.update(indices[1:])
            defects.append(
                self._defect(
                    tname,
                    DefectMode.DUPLICATE_ROW,
                    Severity.HIGH,
                    f"Exact full-row duplicate detected across rows {indices} ({row['dup_count']} copies).",
                    row_index=indices[1] if len(indices) > 1 else None,
                )
            )
        sql_log.append(
            SQLAuditLogEntry(
                query_id=f"{tname}_exact_dup_rows",
                table_name=tname,
                description="Exact full-row duplicate audit",
                sql=full_dup_sql,
                violation_count=exact_dup_extra_rows,
                passed=exact_dup_extra_rows == 0,
                sample_rows=[
                    {"dup_count": d["dup_count"], "row_indices": d["row_indices"]}
                    for d in exact_dups[:5]
                ],
            )
        )
        return dup_pk_groups, dup_pk_extra_rows, exact_dup_extra_rows, dup_other_extra

    def _audit_case_drift_and_cross_fields(
        self,
        conn: sqlite3.Connection,
        table: TableSpec,
        defects: list[DefectRecord],
        dirty_rows: set[int],
        sql_log: list[SQLAuditLogEntry],
    ) -> None:
        tname = table.table_name
        qt = quote_sql_ident(tname)

        for rule in table.columns:
            if not rule.check_case_drift or rule.allowed_values is not None:
                continue
            qc = quote_sql_ident(rule.name)
            cd_sql = (
                f"SELECT LOWER(TRIM(CAST({qc} AS TEXT))) AS norm_val, "
                f"COUNT(DISTINCT TRIM(CAST({qc} AS TEXT))) AS variants, "
                f"GROUP_CONCAT(DISTINCT TRIM(CAST({qc} AS TEXT))) AS distinct_forms "
                f"FROM {qt} WHERE {_non_empty_sql(qc)} "
                f"GROUP BY norm_val HAVING variants > 1"
            )
            drifts = execute_readonly_rows(conn, cd_sql)
            defects.extend(
                self._defect(
                    tname,
                    DefectMode.CASE_INCONSISTENCY,
                    Severity.LOW,
                    f"Mixed casing variants in '{rule.name}': {row['distinct_forms']}.",
                    column_name=rule.name,
                    observed_value=str(row["distinct_forms"]),
                )
                for row in drifts
            )
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=f"{tname}_case_drift_{rule.name}",
                    table_name=tname,
                    description=f"Case consistency audit on '{rule.name}'",
                    sql=cd_sql,
                    violation_count=len(drifts),
                    passed=len(drifts) == 0,
                    sample_rows=drifts[:5],
                )
            )

        for cfr in table.cross_field_rules:
            ql = quote_sql_ident(cfr.left_column)
            qr = quote_sql_ident(cfr.right_column)
            inv_op = _INVERTED_OP[cfr.operator]
            if cfr.comparison_mode == "numeric":
                where_expr = (
                    f"typeof({ql}) IN ('integer','real') AND typeof({qr}) IN ('integer','real') "
                    f"AND CAST({ql} AS REAL) {inv_op} CAST({qr} AS REAL)"
                )
            else:
                where_expr = (
                    f"{ql} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' "
                    f"AND {qr} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' "
                    f"AND {ql} {inv_op} {qr}"
                )
            cf_sql = f"SELECT _row_idx, {ql}, {qr} FROM {qt} WHERE {where_expr}"
            cf_rows = execute_readonly_rows(conn, cf_sql)
            for row in cf_rows:
                ridx = int(row["_row_idx"])
                dirty_rows.add(ridx)
                defects.append(
                    self._defect(
                        tname,
                        DefectMode.CROSS_FIELD_CONFLICT,
                        Severity.HIGH,
                        (
                            f"Cross-field rule '{cfr.rule_name}' violated: expected "
                            f"{cfr.left_column} {cfr.operator} {cfr.right_column}, "
                            f"got {row[cfr.left_column]!r} vs {row[cfr.right_column]!r}."
                        ),
                        row_index=ridx,
                        column_name=f"{cfr.left_column},{cfr.right_column}",
                        observed_value=f"{row[cfr.left_column]} vs {row[cfr.right_column]}",
                    )
                )
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=f"{tname}_cf_{cfr.rule_name}",
                    table_name=tname,
                    description=(
                        cfr.description
                        or f"Cross-field check: {cfr.left_column} {cfr.operator} {cfr.right_column}"
                    ),
                    sql=cf_sql,
                    violation_count=len(cf_rows),
                    passed=len(cf_rows) == 0,
                    sample_rows=cf_rows[:5],
                )
            )

    def _audit_foreign_keys(
        self,
        conn: sqlite3.Connection,
        table: TableSpec,
        defects: list[DefectRecord],
        dirty_rows: set[int],
        sql_log: list[SQLAuditLogEntry],
    ) -> tuple[int, int]:
        tname = table.table_name
        qt = quote_sql_ident(tname)
        fk_violations = 0
        fk_checked_rows = 0

        for fk in table.foreign_keys:
            q_child_col = quote_sql_ident(fk.column)
            q_ref_tbl = quote_sql_ident(fk.ref_table)
            q_ref_col = quote_sql_ident(fk.ref_column)
            fk_sql = (
                f"SELECT c._row_idx, c.{q_child_col} AS orphan_key "
                f"FROM {qt} AS c "
                f"LEFT JOIN {q_ref_tbl} AS p ON c.{q_child_col} = p.{q_ref_col} "
                f"WHERE {_non_empty_sql(f'c.{q_child_col}')} AND p.{q_ref_col} IS NULL"
            )
            orphans = execute_readonly_rows(conn, fk_sql)
            fk_checked_rows += max(1, len(table.rows))
            fk_violations += len(orphans)
            for orph in orphans:
                ridx = int(orph["_row_idx"])
                dirty_rows.add(ridx)
                defects.append(
                    self._defect(
                        tname,
                        DefectMode.REFERENTIAL_INTEGRITY,
                        Severity.CRITICAL,
                        (
                            f"Orphaned foreign key {tname}.{fk.column}={orph['orphan_key']!r} "
                            f"has no match in {fk.ref_table}.{fk.ref_column}."
                        ),
                        row_index=ridx,
                        column_name=fk.column,
                        observed_value=str(orph["orphan_key"]),
                    )
                )
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=f"{tname}_fk_{fk.column}",
                    table_name=tname,
                    description=f"FK check {tname}.{fk.column} -> {fk.ref_table}.{fk.ref_column}",
                    sql=fk_sql,
                    violation_count=len(orphans),
                    passed=len(orphans) == 0,
                    sample_rows=orphans[:5],
                )
            )
        return fk_violations, fk_checked_rows

    @staticmethod
    def _profile_columns(
        conn: sqlite3.Connection,
        table: TableSpec,
        defects: list[DefectRecord],
        null_blank_counts: Counter[str],
        sentinel_counts: Counter[str],
    ) -> list[ColumnProfile]:
        qt = quote_sql_ident(table.table_name)
        row_count = len(table.rows)
        col_defect_counts = Counter(d.column_name for d in defects if d.column_name is not None)
        profiles: list[ColumnProfile] = []
        for rule in table.columns:
            qc = quote_sql_ident(rule.name)
            dist_row = execute_readonly_rows(
                conn,
                f"SELECT COUNT(DISTINCT {qc}) AS d_cnt FROM {qt} WHERE {_non_empty_sql(qc)}",
            )
            distinct_cnt = int(dist_row[0]["d_cnt"]) if dist_row else 0
            nb = null_blank_counts.get(rule.name, 0)
            sn = sentinel_counts.get(rule.name, 0)
            non_null = max(0, row_count - nb - sn)
            comp_rate = round(non_null / row_count, 4) if row_count else 1.0
            profiles.append(
                ColumnProfile(
                    column_name=rule.name,
                    dtype=rule.dtype,
                    non_null_count=non_null,
                    null_or_blank_count=nb,
                    sentinel_null_count=sn,
                    distinct_count=distinct_cnt,
                    completeness_rate=comp_rate,
                    defect_count=col_defect_counts.get(rule.name, 0),
                )
            )
        return profiles

    def _audit_table(
        self,
        conn: sqlite3.Connection,
        table: TableSpec,
        sentinels: set[str],
        sql_log: list[SQLAuditLogEntry],
    ) -> tuple[TableAuditSummary, list[DefectRecord], list[CheckResult]]:
        tname = table.table_name
        table_defects: list[DefectRecord] = []
        dirty_rows: set[int] = set()

        null_blank_counts, sentinel_counts = self._audit_schema_and_cells(
            table, sentinels, table_defects, dirty_rows
        )
        dup_pk_groups, dup_pk_extra, exact_dup_extra, dup_other_extra = self._audit_duplicates(
            conn, table, table_defects, dirty_rows, sql_log
        )
        self._audit_case_drift_and_cross_fields(conn, table, table_defects, dirty_rows, sql_log)
        fk_violations, fk_checked_rows = self._audit_foreign_keys(
            conn, table, table_defects, dirty_rows, sql_log
        )
        profiles = self._profile_columns(
            conn, table, table_defects, null_blank_counts, sentinel_counts
        )

        row_count = len(table.rows)
        total_cells = row_count * len(table.columns)
        mode_counts = Counter(d.defect_mode.value for d in table_defects)
        denom_cells = max(1, total_cells)
        denom_rows = max(1, row_count)

        schema_def = sum(mode_counts.get(m, 0) for m in _SCHEMA_MODES)
        comp_def = (
            sum(mode_counts.get(m, 0) for m in _COMPLETENESS_MODES)
            + mode_counts.get(DefectMode.SCHEMA_MISSING_COLUMN.value, 0)
        )
        val_def = sum(mode_counts.get(m, 0) for m in _VALIDITY_MODES)
        cons_def = sum(mode_counts.get(m, 0) for m in _CONSISTENCY_MODES)
        uniq_def = max(dup_pk_extra, exact_dup_extra) + dup_other_extra

        schema_score = 1.0 if schema_def == 0 else max(0.0, 1.0 - schema_def / denom_rows)
        completeness = round(max(0.0, 1.0 - comp_def / denom_cells), 4)
        validity = round(max(0.0, 1.0 - val_def / denom_cells), 4)
        consistency = round(max(0.0, 1.0 - cons_def / denom_cells), 4)
        uniqueness = round(max(0.0, 1.0 - uniq_def / denom_rows), 4)
        integrity = (
            round(max(0.0, 1.0 - fk_violations / max(1, fk_checked_rows)), 4)
            if table.foreign_keys
            else 1.0
        )
        dqi = round(
            100.0
            * (
                0.25 * completeness
                + 0.25 * validity
                + 0.20 * uniqueness
                + 0.15 * consistency
                + 0.15 * integrity
            ),
            2,
        )
        clean_rows = max(0, row_count - len(dirty_rows))
        clean_rate = round(clean_rows / row_count, 4) if row_count else 1.0

        summary = TableAuditSummary(
            table_name=tname,
            row_count=row_count,
            column_count=len(table.columns),
            total_cells=total_cells,
            defect_count=len(table_defects),
            clean_row_count=clean_rows,
            clean_row_rate=clean_rate,
            duplicate_pk_groups=dup_pk_groups,
            exact_duplicate_rows=exact_dup_extra,
            completeness_score=completeness,
            uniqueness_score=uniqueness,
            validity_score=validity,
            consistency_score=consistency,
            integrity_score=integrity,
            dqi_score=dqi,
            defect_mode_counts=dict(sorted(mode_counts.items())),
            column_profiles=profiles,
        )

        dim_specs: list[tuple[str, float, list[str], str]] = [
            (
                "DQ-SCHEMA",
                schema_score,
                [c for c in _SCHEMA_MODES if mode_counts.get(c, 0) > 0],
                f"Schema contract check on '{tname}' ({row_count} rows, {len(table.columns)} cols).",
            ),
            (
                "DQ-COMPLETENESS",
                completeness,
                [c for c in _COMPLETENESS_MODES if mode_counts.get(c, 0) > 0],
                f"Completeness={completeness:.2%} ({comp_def} missing/sentinel issue(s)).",
            ),
            (
                "DQ-VALIDITY",
                validity,
                [c for c in _VALIDITY_MODES if mode_counts.get(c, 0) > 0],
                f"Validity={validity:.2%} ({val_def} type/format/enum/range violation(s)).",
            ),
            (
                "DQ-UNIQUENESS",
                uniqueness,
                [c for c in _UNIQUENESS_MODES if mode_counts.get(c, 0) > 0],
                f"Uniqueness={uniqueness:.2%} (pk_dup_groups={dup_pk_groups}, exact_dup_rows={exact_dup_extra}).",
            ),
            (
                "DQ-CONSISTENCY",
                consistency,
                [c for c in _CONSISTENCY_MODES if mode_counts.get(c, 0) > 0],
                f"Consistency={consistency:.2%} ({cons_def} whitespace/case/cross-field issue(s)).",
            ),
        ]
        if table.foreign_keys:
            dim_specs.append(
                (
                    "DQ-INTEGRITY",
                    integrity,
                    [DefectMode.REFERENTIAL_INTEGRITY.value] if fk_violations > 0 else [],
                    f"Referential integrity={integrity:.2%} ({fk_violations} orphan key(s)).",
                )
            )

        critical_modes = {
            DefectMode.DUPLICATE_PRIMARY_KEY.value,
            DefectMode.REFERENTIAL_INTEGRITY.value,
        }
        table_checks: list[CheckResult] = []
        for chk_id, dim_score, codes, msg in dim_specs:
            has_critical = any(c in critical_modes for c in codes)
            if not codes:
                st, sev = CheckStatus.PASS, Severity.INFO
            elif dim_score >= 0.90 and not has_critical:
                st, sev = CheckStatus.WARN, Severity.MEDIUM
            else:
                st = CheckStatus.FAIL
                sev = Severity.CRITICAL if has_critical else Severity.HIGH
            table_checks.append(
                CheckResult(
                    check_id=chk_id,
                    item_id=tname,
                    status=st,
                    score=round(dim_score, 4),
                    severity=sev,
                    failure_codes=codes,
                    message=msg,
                )
            )
        return summary, table_defects, table_checks

    def _run_custom_sql_queries(
        self,
        conn: sqlite3.Connection,
        queries: list[SQLAuditQuery],
        all_defects: list[DefectRecord],
        sql_log: list[SQLAuditLogEntry],
        checks: list[CheckResult],
    ) -> None:
        for q in queries:
            try:
                rows = execute_readonly_rows(conn, q.sql)
            except UnsafeSQLError as exc:
                sql_log.append(
                    SQLAuditLogEntry(
                        query_id=q.query_id,
                        description=q.description,
                        sql=q.sql,
                        violation_count=1,
                        passed=False,
                        sample_rows=[{"error": str(exc)}],
                    )
                )
                all_defects.append(
                    self._defect(
                        "*sql_invariant*",
                        DefectMode.SQL_INVARIANT_FAILURE,
                        Severity.HIGH,
                        f"Custom SQL query '{q.query_id}' rejected/failed: {exc}",
                    )
                )
                checks.append(
                    CheckResult(
                        check_id="DQ-SQL-INVARIANT",
                        item_id=q.query_id,
                        status=CheckStatus.FAIL,
                        score=0.0,
                        severity=Severity.HIGH,
                        failure_codes=[DefectMode.SQL_INVARIANT_FAILURE.value],
                        message=f"SQL query failed safety/syntax check: {exc}",
                    )
                )
                continue

            viol_cnt = len(rows)
            ok = viol_cnt <= q.max_allowed_violations
            sql_log.append(
                SQLAuditLogEntry(
                    query_id=q.query_id,
                    description=q.description,
                    sql=q.sql,
                    violation_count=viol_cnt,
                    passed=ok,
                    sample_rows=rows[:5],
                )
            )
            if not ok:
                all_defects.append(
                    self._defect(
                        "*sql_invariant*",
                        DefectMode.SQL_INVARIANT_FAILURE,
                        q.severity,
                        (
                            f"Custom SQL invariant '{q.query_id}' returned {viol_cnt} "
                            f"violation row(s) (max allowed {q.max_allowed_violations}): {q.description}"
                        ),
                        observed_value=str(viol_cnt),
                    )
                )
            checks.append(
                CheckResult(
                    check_id="DQ-SQL-INVARIANT",
                    item_id=q.query_id,
                    status=CheckStatus.PASS if ok else CheckStatus.FAIL,
                    score=1.0 if ok else 0.0,
                    severity=Severity.INFO if ok else q.severity,
                    failure_codes=[] if ok else [DefectMode.SQL_INVARIANT_FAILURE.value],
                    message=f"{q.description} -> {viol_cnt} violation(s) (limit {q.max_allowed_violations}).",
                )
            )

    def evaluate(
        self,
        dataset: DataQualityDataset,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        sentinels = {s.strip().lower() for s in dataset.sentinel_null_values}
        all_defects: list[DefectRecord] = []
        sql_log: list[SQLAuditLogEntry] = []
        table_summaries: list[TableAuditSummary] = []
        checks: list[CheckResult] = []

        conn = self._load_sqlite(dataset.tables)
        try:
            for table in dataset.tables:
                summary, table_defects, table_checks = self._audit_table(
                    conn, table, sentinels, sql_log
                )
                table_summaries.append(summary)
                all_defects.extend(table_defects)
                checks.extend(table_checks)

            self._run_custom_sql_queries(
                conn, dataset.custom_sql_queries, all_defects, sql_log, checks
            )
        finally:
            conn.close()

        defect_counts = dict(sorted(Counter(d.defect_mode.value for d in all_defects).items()))
        total_rows = sum(ts.row_count for ts in table_summaries)
        clean_rows_total = sum(ts.clean_row_count for ts in table_summaries)
        mean_dqi = safe_mean([ts.dqi_score for ts in table_summaries], decimals=2)
        overall_score = round(mean_dqi / 100.0, 4)

        notes = [
            f"Audited {len(table_summaries)} table(s) ({total_rows} total rows) in isolated SQLite :memory: DB.",
            f"Executed {len(sql_log)} deterministic SQL audit query(ies); "
            f"detected {len(all_defects)} total defect(s) across {len(defect_counts)} defect mode(s).",
            f"Mean Data Quality Index (DQI): {mean_dqi:.2f}/100.0; clean rows: {clean_rows_total}/{total_rows}.",
        ]

        summary_metrics = {
            "tables_audited": len(table_summaries),
            "total_rows": total_rows,
            "clean_rows": clean_rows_total,
            "clean_row_rate": round(clean_rows_total / total_rows, 4) if total_rows else 1.0,
            "total_defects": len(all_defects),
            "distinct_defect_modes": len(defect_counts),
            "mean_dqi_score": mean_dqi,
            "sql_queries_executed": len(sql_log),
            "sql_queries_passed": sum(1 for q in sql_log if q.passed),
        }

        return self.build_report(
            metadata=dataset.metadata,
            checks=checks,
            score=overall_score,
            summary_metrics=summary_metrics,
            notes=notes,
            details={
                "defect_mode_counts": defect_counts,
                "table_summaries": [ts.model_dump(mode="json") for ts in table_summaries],
                "sql_audit_log": [entry.model_dump(mode="json") for entry in sql_log],
                "defects": [d.model_dump(mode="json") for d in all_defects],
            },
            fixture_source=fixture_source,
            timestamp=timestamp,
            pass_threshold=0.92,
            warn_threshold=0.75,
            failure_taxonomy_counts=defect_counts or count_failure_codes(checks),
        )
