"""Module 6 Evaluator: Data Quality & Schema Validation Pipeline (Python + SQLite/SQL)."""

from __future__ import annotations

import json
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
    ExecutionMode,
    ModuleReport,
    Severity,
    count_failure_codes,
    derive_status,
    summarize_check_counts,
    utc_now_iso,
)
from ai_eval_suite.data_quality.schemas import (
    ColumnProfile,
    ColumnRule,
    ColumnType,
    DataQualityDataset,
    DefectMode,
    DefectRecord,
    SQLAuditLogEntry,
    TableAuditSummary,
    TableSpec,
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ALT_DATE_RE = re.compile(r"^(?:\d{2}/\d{2}/\d{4}|\d{4}/\d{2}/\d{2}|\d{2}-\d{2}-\d{4})$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")

_INVERTED_OP: dict[str, str] = {
    "<": ">=",
    "<=": ">",
    ">": "<=",
    ">=": "<",
    "=": "!=",
    "!=": "=",
}

_READONLY_ACTIONS: frozenset[int] = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }
)


def _quote_ident(name: str) -> str:
    if not _SAFE_IDENT_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier rejected: {name!r}")
    return f'"{name}"'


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
        return float(val)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _is_strict_integer(val: Any) -> tuple[bool, int | None]:
    if isinstance(val, bool) or val is None:
        return False, None
    if isinstance(val, int):
        return True, val
    if isinstance(val, float):
        return (val.is_integer(), int(val)) if val.is_integer() else (False, None)
    if isinstance(val, str):
        s = val.strip()
        if re.match(r"^-?\d+$", s):
            return True, int(s)
    return False, None


def _is_strict_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return True
    if isinstance(val, str) and val.strip().lower() in {"true", "false", "0", "1"}:
        return True
    if isinstance(val, int) and val in {0, 1}:
        return True
    return False


def _sqlite_value(val: Any) -> Any:
    if val is None or isinstance(val, (int, float, str)):
        return val
    if isinstance(val, bool):
        return 1 if val else 0
    return json.dumps(val, sort_keys=True)


def _run_readonly_rows(conn: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned or ";" in cleaned or not re.match(r"^(?:SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise ValueError("Custom SQL audit queries must be single read-only SELECT/WITH statements.")

    def _auth(
        action: int,
        _a1: str | None,
        _a2: str | None,
        _db: str | None,
        _src: str | None,
    ) -> int:
        return sqlite3.SQLITE_OK if action in _READONLY_ACTIONS else sqlite3.SQLITE_DENY

    conn.set_authorizer(_auth)
    try:
        cur = conn.execute(cleaned)
        col_names = [desc[0] for desc in (cur.description or [])]
        return [dict(zip(col_names, row, strict=False)) for row in cur.fetchall()]
    finally:
        conn.set_authorizer(None)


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
                failure_codes=[
                    DefectMode.SCHEMA_MISSING_COLUMN.value,
                    DefectMode.SCHEMA_UNEXPECTED_COLUMN.value,
                ],
            ),
            CheckDefinition(
                check_id="DQ-COMPLETENESS",
                name="Missing, Blank & Sentinel-Null Audit",
                description="Audits NULLs, blank strings, and placeholder sentinels (N/A, TBD, unknown).",
                category="completeness",
                failure_codes=[DefectMode.MISSING_VALUE.value, DefectMode.SENTINEL_NULL.value],
            ),
            CheckDefinition(
                check_id="DQ-VALIDITY",
                name="Type, Format, Range & Enum Validation",
                description="Checks data types, ISO dates, emails, currencies, regex patterns, ranges, and enums.",
                category="validity",
                failure_codes=[
                    DefectMode.TYPE_ERROR.value,
                    DefectMode.FORMAT_VIOLATION.value,
                    DefectMode.ENUM_VIOLATION.value,
                    DefectMode.RANGE_VIOLATION.value,
                ],
            ),
            CheckDefinition(
                check_id="DQ-UNIQUENESS",
                name="SQLite Duplicate Detection (PK, Composite, Exact Row)",
                description="Runs SQL GROUP BY ... HAVING COUNT(*) > 1 across primary, composite, and full-row keys.",
                category="uniqueness",
                failure_codes=[
                    DefectMode.DUPLICATE_PRIMARY_KEY.value,
                    DefectMode.DUPLICATE_COMPOSITE_KEY.value,
                    DefectMode.DUPLICATE_ROW.value,
                ],
            ),
            CheckDefinition(
                check_id="DQ-CONSISTENCY",
                name="Whitespace, Case Drift & Cross-Field SQL Rules",
                description="Identifies case drift, surrounding whitespace, alternate date formats, and cross-column conflicts.",
                category="consistency",
                failure_codes=[
                    DefectMode.CASE_INCONSISTENCY.value,
                    DefectMode.WHITESPACE_DEFECT.value,
                    DefectMode.CROSS_FIELD_CONFLICT.value,
                ],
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
        for t in tables:
            cols_ddl = ['"_row_idx" INTEGER NOT NULL']
            for col in t.columns:
                affinity = {
                    ColumnType.INTEGER: "NUMERIC",
                    ColumnType.FLOAT: "NUMERIC",
                    ColumnType.BOOLEAN: "INTEGER",
                }.get(col.dtype, "TEXT")
                cols_ddl.append(f"{_quote_ident(col.name)} {affinity}")
            ddl = f"CREATE TABLE {_quote_ident(t.table_name)} ({', '.join(cols_ddl)})"
            conn.execute(ddl)

            if t.rows:
                col_names = [c.name for c in t.columns]
                quoted_cols = ", ".join(['"_row_idx"'] + [_quote_ident(c) for c in col_names])
                placeholders = ", ".join(["?"] * (len(col_names) + 1))
                insert_sql = (
                    f"INSERT INTO {_quote_ident(t.table_name)} ({quoted_cols}) VALUES ({placeholders})"
                )
                payload = [
                    tuple([idx] + [_sqlite_value(row.get(c)) for c in col_names])
                    for idx, row in enumerate(t.rows)
                ]
                conn.executemany(insert_sql, payload)
        conn.commit()
        return conn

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

        # Null / blank / sentinel checks
        if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
            if not rule.nullable:
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.MISSING_VALUE,
                        severity=Severity.HIGH,
                        observed_value=repr(raw_val),
                        message=f"Required non-null column '{rule.name}' is missing or blank.",
                    )
                )
            return defects

        if isinstance(raw_val, str) and raw_val.strip().lower() in sentinels:
            defects.append(
                DefectRecord(
                    table_name=table_name,
                    row_index=row_idx,
                    column_name=rule.name,
                    defect_mode=DefectMode.SENTINEL_NULL,
                    severity=Severity.MEDIUM if rule.nullable else Severity.HIGH,
                    observed_value=raw_val,
                    message=f"Placeholder sentinel null '{raw_val}' found in column '{rule.name}'.",
                )
            )
            return defects

        # Leading/trailing whitespace defect
        if (
            isinstance(raw_val, str)
            and rule.disallow_surrounding_whitespace
            and raw_val != raw_val.strip()
        ):
            defects.append(
                DefectRecord(
                    table_name=table_name,
                    row_index=row_idx,
                    column_name=rule.name,
                    defect_mode=DefectMode.WHITESPACE_DEFECT,
                    severity=Severity.LOW,
                    observed_value=repr(raw_val),
                    message=f"Surrounding whitespace detected in '{rule.name}'.",
                )
            )

        str_clean = raw_val.strip() if isinstance(raw_val, str) else str(raw_val)

        # Type & format checks
        num_val: float | None = None
        if rule.dtype == ColumnType.INTEGER:
            ok_int, parsed_int = _is_strict_integer(raw_val)
            if not ok_int:
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.TYPE_ERROR,
                        severity=Severity.HIGH,
                        observed_value=str(raw_val),
                        message=f"Expected integer in '{rule.name}', got {raw_val!r}.",
                    )
                )
                return defects
            num_val = float(parsed_int) if parsed_int is not None else None

        elif rule.dtype == ColumnType.FLOAT:
            num_val = _coerce_numeric(raw_val)
            if num_val is None:
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.TYPE_ERROR,
                        severity=Severity.HIGH,
                        observed_value=str(raw_val),
                        message=f"Expected numeric float in '{rule.name}', got {raw_val!r}.",
                    )
                )
                return defects

        elif rule.dtype == ColumnType.BOOLEAN:
            if not _is_strict_bool(raw_val):
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.TYPE_ERROR,
                        severity=Severity.MEDIUM,
                        observed_value=str(raw_val),
                        message=f"Expected boolean in '{rule.name}', got {raw_val!r}.",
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
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.FORMAT_VIOLATION,
                        severity=Severity.MEDIUM,
                        observed_value=str(raw_val),
                        message=f"Invalid ISO date (YYYY-MM-DD) in '{rule.name}': {raw_val!r}{hint}.",
                    )
                )

        elif rule.dtype == ColumnType.EMAIL:
            if not isinstance(raw_val, str) or not _EMAIL_RE.match(str_clean):
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.FORMAT_VIOLATION,
                        severity=Severity.MEDIUM,
                        observed_value=str(raw_val),
                        message=f"Malformed email address in '{rule.name}': {raw_val!r}.",
                    )
                )

        elif rule.dtype == ColumnType.CURRENCY_CODE:
            if not isinstance(raw_val, str) or not _ISO_CURRENCY_RE.match(str_clean):
                if isinstance(raw_val, str) and _ISO_CURRENCY_RE.match(str_clean.upper()):
                    defects.append(
                        DefectRecord(
                            table_name=table_name,
                            row_index=row_idx,
                            column_name=rule.name,
                            defect_mode=DefectMode.CASE_INCONSISTENCY,
                            severity=Severity.LOW,
                            observed_value=str(raw_val),
                            message=f"Currency code '{str_clean}' in '{rule.name}' should be uppercase ISO-4217.",
                        )
                    )
                else:
                    defects.append(
                        DefectRecord(
                            table_name=table_name,
                            row_index=row_idx,
                            column_name=rule.name,
                            defect_mode=DefectMode.FORMAT_VIOLATION,
                            severity=Severity.MEDIUM,
                            observed_value=str(raw_val),
                            message=f"Invalid 3-letter ISO currency code in '{rule.name}': {raw_val!r}.",
                        )
                    )

        elif rule.dtype == ColumnType.STRING:
            if not isinstance(raw_val, str):
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.TYPE_ERROR,
                        severity=Severity.MEDIUM,
                        observed_value=repr(raw_val),
                        message=f"Expected string in '{rule.name}', got {type(raw_val).__name__}.",
                    )
                )
            else:
                if rule.min_length is not None and len(str_clean) < rule.min_length:
                    defects.append(
                        DefectRecord(
                            table_name=table_name,
                            row_index=row_idx,
                            column_name=rule.name,
                            defect_mode=DefectMode.FORMAT_VIOLATION,
                            severity=Severity.LOW,
                            observed_value=str_clean,
                            message=f"String length {len(str_clean)} < min_length {rule.min_length} in '{rule.name}'.",
                        )
                    )
                if rule.max_length is not None and len(str_clean) > rule.max_length:
                    defects.append(
                        DefectRecord(
                            table_name=table_name,
                            row_index=row_idx,
                            column_name=rule.name,
                            defect_mode=DefectMode.FORMAT_VIOLATION,
                            severity=Severity.LOW,
                            observed_value=str_clean[:40],
                            message=f"String length {len(str_clean)} > max_length {rule.max_length} in '{rule.name}'.",
                        )
                    )

        # Numeric range checks
        if num_val is not None:
            if rule.min_value is not None and num_val < rule.min_value:
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.RANGE_VIOLATION,
                        severity=Severity.HIGH,
                        observed_value=str(raw_val),
                        message=f"Value {num_val} in '{rule.name}' below min_value {rule.min_value}.",
                    )
                )
            if rule.max_value is not None and num_val > rule.max_value:
                defects.append(
                    DefectRecord(
                        table_name=table_name,
                        row_index=row_idx,
                        column_name=rule.name,
                        defect_mode=DefectMode.RANGE_VIOLATION,
                        severity=Severity.HIGH,
                        observed_value=str(raw_val),
                        message=f"Value {num_val} in '{rule.name}' exceeds max_value {rule.max_value}.",
                    )
                )

        # Enum domain checks (separates case drift from true invalid enum value!)
        if rule.allowed_values is not None:
            if str_clean not in rule.allowed_values:
                lower_map = {av.lower(): av for av in rule.allowed_values}
                if str_clean.lower() in lower_map:
                    defects.append(
                        DefectRecord(
                            table_name=table_name,
                            row_index=row_idx,
                            column_name=rule.name,
                            defect_mode=DefectMode.CASE_INCONSISTENCY,
                            severity=Severity.LOW,
                            observed_value=str_clean,
                            message=(
                                f"Case inconsistency in '{rule.name}': got '{str_clean}', "
                                f"canonical value is '{lower_map[str_clean.lower()]}'."
                            ),
                        )
                    )
                else:
                    defects.append(
                        DefectRecord(
                            table_name=table_name,
                            row_index=row_idx,
                            column_name=rule.name,
                            defect_mode=DefectMode.ENUM_VIOLATION,
                            severity=Severity.MEDIUM,
                            observed_value=str_clean,
                            message=(
                                f"Value '{str_clean}' in '{rule.name}' not in allowed enum "
                                f"{rule.allowed_values}."
                            ),
                        )
                    )

        # Custom regex check
        if compiled_regex is not None and not compiled_regex.match(str_clean):
            defects.append(
                DefectRecord(
                    table_name=table_name,
                    row_index=row_idx,
                    column_name=rule.name,
                    defect_mode=DefectMode.FORMAT_VIOLATION,
                    severity=Severity.MEDIUM,
                    observed_value=str_clean,
                    message=f"Value '{str_clean}' in '{rule.name}' failed pattern '{rule.regex}'.",
                )
            )

        return defects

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
                tname = table.table_name
                qt = _quote_ident(tname)
                declared_cols = {c.name for c in table.columns}
                required_cols = {c.name for c in table.columns if c.required}
                compiled_regex = {
                    c.name: re.compile(c.regex) for c in table.columns if c.regex is not None
                }

                table_defects: list[DefectRecord] = []
                dirty_rows: set[int] = set()
                sentinel_counts: Counter[str] = Counter()
                null_blank_counts: Counter[str] = Counter()

                # 1. Row-level schema & cell validation (Python)
                for r_idx, row in enumerate(table.rows):
                    row_keys = set(row.keys())
                    for missing_col in sorted(required_cols - row_keys):
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                row_index=r_idx,
                                column_name=missing_col,
                                defect_mode=DefectMode.SCHEMA_MISSING_COLUMN,
                                severity=Severity.HIGH,
                                message=f"Row {r_idx} is missing required column '{missing_col}'.",
                            )
                        )
                        dirty_rows.add(r_idx)
                    if not table.allow_extra_columns:
                        for extra_col in sorted(row_keys - declared_cols):
                            table_defects.append(
                                DefectRecord(
                                    table_name=tname,
                                    row_index=r_idx,
                                    column_name=extra_col,
                                    defect_mode=DefectMode.SCHEMA_UNEXPECTED_COLUMN,
                                    severity=Severity.LOW,
                                    observed_value=str(row.get(extra_col)),
                                    message=f"Row {r_idx} contains undeclared column '{extra_col}'.",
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
                            table_defects.extend(cell_defs)
                            dirty_rows.add(r_idx)

                # 2. SQLite Duplicate Detection: Primary Key
                dup_pk_groups = 0
                dup_pk_extra_rows = 0
                if table.primary_key:
                    pk_cols = ", ".join(_quote_ident(c) for c in table.primary_key)
                    not_null_clause = " AND ".join(
                        f"{_quote_ident(c)} IS NOT NULL AND TRIM(CAST({_quote_ident(c)} AS TEXT)) != ''"
                        for c in table.primary_key
                    )
                    pk_sql = (
                        f"SELECT {pk_cols}, COUNT(*) AS dup_count, "
                        f"GROUP_CONCAT(_row_idx) AS row_indices "
                        f"FROM {qt} WHERE {not_null_clause} "
                        f"GROUP BY {pk_cols} HAVING COUNT(*) > 1"
                    )
                    pk_dups = _run_readonly_rows(conn, pk_sql)
                    dup_pk_groups = len(pk_dups)
                    for d in pk_dups:
                        cnt = int(d["dup_count"])
                        dup_pk_extra_rows += cnt - 1
                        indices = [int(x) for x in str(d["row_indices"]).split(",") if x]
                        dirty_rows.update(indices[1:])
                        key_repr = ", ".join(f"{c}={d[c]!r}" for c in table.primary_key)
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                row_index=indices[1] if len(indices) > 1 else None,
                                column_name=",".join(table.primary_key),
                                defect_mode=DefectMode.DUPLICATE_PRIMARY_KEY,
                                severity=Severity.CRITICAL,
                                observed_value=key_repr,
                                message=(
                                    f"Duplicate primary key ({key_repr}) appears {cnt} times "
                                    f"(rows {indices})."
                                ),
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

                # 3. SQLite Duplicate Detection: Single-column unique rules
                for rule in table.columns:
                    if not rule.unique or table.primary_key == [rule.name]:
                        continue
                    qc = _quote_ident(rule.name)
                    u_sql = (
                        f"SELECT {qc} AS val, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
                        f"FROM {qt} WHERE {qc} IS NOT NULL AND TRIM(CAST({qc} AS TEXT)) != '' "
                        f"GROUP BY LOWER(TRIM(CAST({qc} AS TEXT))) HAVING COUNT(*) > 1"
                    )
                    u_dups = _run_readonly_rows(conn, u_sql)
                    for d in u_dups:
                        indices = [int(x) for x in str(d["row_indices"]).split(",") if x]
                        dirty_rows.update(indices[1:])
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                row_index=indices[1] if len(indices) > 1 else None,
                                column_name=rule.name,
                                defect_mode=DefectMode.DUPLICATE_COMPOSITE_KEY,
                                severity=Severity.HIGH,
                                observed_value=str(d["val"]),
                                message=f"Duplicate value {d['val']!r} in unique column '{rule.name}' (rows {indices}).",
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

                # 4. SQLite Duplicate Detection: Composite Unique Keys
                dup_comp_extra = 0
                for uk_idx, uk_cols in enumerate(table.composite_unique_keys, start=1):
                    q_cols = ", ".join(_quote_ident(c) for c in uk_cols)
                    not_null = " AND ".join(f"{_quote_ident(c)} IS NOT NULL" for c in uk_cols)
                    c_sql = (
                        f"SELECT {q_cols}, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
                        f"FROM {qt} WHERE {not_null} GROUP BY {q_cols} HAVING COUNT(*) > 1"
                    )
                    c_dups = _run_readonly_rows(conn, c_sql)
                    for d in c_dups:
                        dup_comp_extra += int(d["dup_count"]) - 1
                        indices = [int(x) for x in str(d["row_indices"]).split(",") if x]
                        dirty_rows.update(indices[1:])
                        key_repr = ", ".join(f"{c}={d[c]!r}" for c in uk_cols)
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                row_index=indices[1] if len(indices) > 1 else None,
                                column_name=",".join(uk_cols),
                                defect_mode=DefectMode.DUPLICATE_COMPOSITE_KEY,
                                severity=Severity.HIGH,
                                observed_value=key_repr,
                                message=f"Duplicate composite key ({key_repr}) across rows {indices}.",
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

                # 5. SQLite Exact Full-Row Duplicate Detection
                all_col_sql = ", ".join(_quote_ident(c.name) for c in table.columns)
                full_dup_sql = (
                    f"SELECT {all_col_sql}, COUNT(*) AS dup_count, GROUP_CONCAT(_row_idx) AS row_indices "
                    f"FROM {qt} GROUP BY {all_col_sql} HAVING COUNT(*) > 1"
                )
                exact_dups = _run_readonly_rows(conn, full_dup_sql)
                exact_dup_extra_rows = sum(int(d["dup_count"]) - 1 for d in exact_dups)
                for d in exact_dups:
                    indices = [int(x) for x in str(d["row_indices"]).split(",") if x]
                    dirty_rows.update(indices[1:])
                    table_defects.append(
                        DefectRecord(
                            table_name=tname,
                            row_index=indices[1] if len(indices) > 1 else None,
                            defect_mode=DefectMode.DUPLICATE_ROW,
                            severity=Severity.HIGH,
                            message=f"Exact full-row duplicate detected across rows {indices} ({d['dup_count']} copies).",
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

                # 6. SQLite Case-Drift Detection on free-text categorical columns
                for rule in table.columns:
                    if not rule.check_case_drift or rule.allowed_values is not None:
                        continue
                    qc = _quote_ident(rule.name)
                    cd_sql = (
                        f"SELECT LOWER(TRIM(CAST({qc} AS TEXT))) AS norm_val, "
                        f"COUNT(DISTINCT TRIM(CAST({qc} AS TEXT))) AS variants, "
                        f"GROUP_CONCAT(DISTINCT TRIM(CAST({qc} AS TEXT))) AS distinct_forms "
                        f"FROM {qt} WHERE {qc} IS NOT NULL AND TRIM(CAST({qc} AS TEXT)) != '' "
                        f"GROUP BY norm_val HAVING variants > 1"
                    )
                    drifts = _run_readonly_rows(conn, cd_sql)
                    for d in drifts:
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                column_name=rule.name,
                                defect_mode=DefectMode.CASE_INCONSISTENCY,
                                severity=Severity.LOW,
                                observed_value=str(d["distinct_forms"]),
                                message=(
                                    f"Mixed casing variants in '{rule.name}': {d['distinct_forms']}."
                                ),
                            )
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

                # 7. SQLite Cross-Field Invariant Rules
                for cfr in table.cross_field_rules:
                    ql = _quote_ident(cfr.left_column)
                    qr = _quote_ident(cfr.right_column)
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
                    cf_sql = (
                        f"SELECT _row_idx, {ql}, {qr} FROM {qt} WHERE {where_expr}"
                    )
                    cf_rows = _run_readonly_rows(conn, cf_sql)
                    for r in cf_rows:
                        ridx = int(r["_row_idx"])
                        dirty_rows.add(ridx)
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                row_index=ridx,
                                column_name=f"{cfr.left_column},{cfr.right_column}",
                                defect_mode=DefectMode.CROSS_FIELD_CONFLICT,
                                severity=Severity.HIGH,
                                observed_value=f"{r[cfr.left_column]} vs {r[cfr.right_column]}",
                                message=(
                                    f"Cross-field rule '{cfr.rule_name}' violated: expected "
                                    f"{cfr.left_column} {cfr.operator} {cfr.right_column}, "
                                    f"got {r[cfr.left_column]!r} vs {r[cfr.right_column]!r}."
                                ),
                            )
                        )
                    sql_log.append(
                        SQLAuditLogEntry(
                            query_id=f"{tname}_cf_{cfr.rule_name}",
                            table_name=tname,
                            description=cfr.description
                            or f"Cross-field check: {cfr.left_column} {cfr.operator} {cfr.right_column}",
                            sql=cf_sql,
                            violation_count=len(cf_rows),
                            passed=len(cf_rows) == 0,
                            sample_rows=cf_rows[:5],
                        )
                    )

                # 8. SQLite Referential Integrity (Foreign Keys via LEFT JOIN)
                fk_violations = 0
                fk_checked_rows = 0
                for fk in table.foreign_keys:
                    q_child_col = _quote_ident(fk.column)
                    q_ref_tbl = _quote_ident(fk.ref_table)
                    q_ref_col = _quote_ident(fk.ref_column)
                    fk_sql = (
                        f"SELECT c._row_idx, c.{q_child_col} AS orphan_key "
                        f"FROM {qt} AS c "
                        f"LEFT JOIN {q_ref_tbl} AS p ON c.{q_child_col} = p.{q_ref_col} "
                        f"WHERE c.{q_child_col} IS NOT NULL "
                        f"AND TRIM(CAST(c.{q_child_col} AS TEXT)) != '' "
                        f"AND p.{q_ref_col} IS NULL"
                    )
                    orphans = _run_readonly_rows(conn, fk_sql)
                    fk_checked_rows += max(1, len(table.rows))
                    fk_violations += len(orphans)
                    for orph in orphans:
                        ridx = int(orph["_row_idx"])
                        dirty_rows.add(ridx)
                        table_defects.append(
                            DefectRecord(
                                table_name=tname,
                                row_index=ridx,
                                column_name=fk.column,
                                defect_mode=DefectMode.REFERENTIAL_INTEGRITY,
                                severity=Severity.CRITICAL,
                                observed_value=str(orph["orphan_key"]),
                                message=(
                                    f"Orphaned foreign key {tname}.{fk.column}={orph['orphan_key']!r} "
                                    f"has no match in {fk.ref_table}.{fk.ref_column}."
                                ),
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

                # 9. Build SQL-backed column profiles & 5-dimension DQI score
                row_count = len(table.rows)
                total_cells = row_count * len(table.columns)
                col_defect_counts = Counter(
                    d.column_name for d in table_defects if d.column_name is not None
                )
                profiles: list[ColumnProfile] = []
                for rule in table.columns:
                    qc = _quote_ident(rule.name)
                    dist_row = _run_readonly_rows(
                        conn,
                        f"SELECT COUNT(DISTINCT {qc}) AS d_cnt FROM {qt} "
                        f"WHERE {qc} IS NOT NULL AND TRIM(CAST({qc} AS TEXT)) != ''",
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

                mode_counts = Counter(d.defect_mode.value for d in table_defects)
                denom_cells = max(1, total_cells)
                denom_rows = max(1, row_count)

                comp_def = (
                    mode_counts.get(DefectMode.MISSING_VALUE.value, 0)
                    + mode_counts.get(DefectMode.SENTINEL_NULL.value, 0)
                    + mode_counts.get(DefectMode.SCHEMA_MISSING_COLUMN.value, 0)
                )
                val_def = (
                    mode_counts.get(DefectMode.TYPE_ERROR.value, 0)
                    + mode_counts.get(DefectMode.FORMAT_VIOLATION.value, 0)
                    + mode_counts.get(DefectMode.ENUM_VIOLATION.value, 0)
                    + mode_counts.get(DefectMode.RANGE_VIOLATION.value, 0)
                )
                cons_def = (
                    mode_counts.get(DefectMode.CASE_INCONSISTENCY.value, 0)
                    + mode_counts.get(DefectMode.WHITESPACE_DEFECT.value, 0)
                    + mode_counts.get(DefectMode.CROSS_FIELD_CONFLICT.value, 0)
                )
                uniq_def = max(dup_pk_extra_rows, exact_dup_extra_rows) + dup_comp_extra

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
                    exact_duplicate_rows=exact_dup_extra_rows,
                    completeness_score=completeness,
                    uniqueness_score=uniqueness,
                    validity_score=validity,
                    consistency_score=consistency,
                    integrity_score=integrity,
                    dqi_score=dqi,
                    defect_mode_counts=dict(sorted(mode_counts.items())),
                    column_profiles=profiles,
                )
                table_summaries.append(summary)
                all_defects.extend(table_defects)

                # Emit structured dimension checks for this table
                dim_specs = [
                    (
                        "DQ-SCHEMA",
                        1.0
                        if (
                            mode_counts.get(DefectMode.SCHEMA_MISSING_COLUMN.value, 0)
                            + mode_counts.get(DefectMode.SCHEMA_UNEXPECTED_COLUMN.value, 0)
                            == 0
                        )
                        else max(
                            0.0,
                            1.0
                            - (
                                mode_counts.get(DefectMode.SCHEMA_MISSING_COLUMN.value, 0)
                                + mode_counts.get(DefectMode.SCHEMA_UNEXPECTED_COLUMN.value, 0)
                            )
                            / denom_rows,
                        ),
                        [
                            c
                            for c in (
                                DefectMode.SCHEMA_MISSING_COLUMN.value,
                                DefectMode.SCHEMA_UNEXPECTED_COLUMN.value,
                            )
                            if mode_counts.get(c, 0) > 0
                        ],
                        f"Schema contract check on '{tname}' ({row_count} rows, {len(table.columns)} cols).",
                    ),
                    (
                        "DQ-COMPLETENESS",
                        completeness,
                        [
                            c
                            for c in (
                                DefectMode.MISSING_VALUE.value,
                                DefectMode.SENTINEL_NULL.value,
                            )
                            if mode_counts.get(c, 0) > 0
                        ],
                        f"Completeness={completeness:.2%} ({comp_def} missing/sentinel issue(s)).",
                    ),
                    (
                        "DQ-VALIDITY",
                        validity,
                        [
                            c
                            for c in (
                                DefectMode.TYPE_ERROR.value,
                                DefectMode.FORMAT_VIOLATION.value,
                                DefectMode.ENUM_VIOLATION.value,
                                DefectMode.RANGE_VIOLATION.value,
                            )
                            if mode_counts.get(c, 0) > 0
                        ],
                        f"Validity={validity:.2%} ({val_def} type/format/enum/range violation(s)).",
                    ),
                    (
                        "DQ-UNIQUENESS",
                        uniqueness,
                        [
                            c
                            for c in (
                                DefectMode.DUPLICATE_PRIMARY_KEY.value,
                                DefectMode.DUPLICATE_COMPOSITE_KEY.value,
                                DefectMode.DUPLICATE_ROW.value,
                            )
                            if mode_counts.get(c, 0) > 0
                        ],
                        f"Uniqueness={uniqueness:.2%} (pk_dup_groups={dup_pk_groups}, exact_dup_rows={exact_dup_extra_rows}).",
                    ),
                    (
                        "DQ-CONSISTENCY",
                        consistency,
                        [
                            c
                            for c in (
                                DefectMode.CASE_INCONSISTENCY.value,
                                DefectMode.WHITESPACE_DEFECT.value,
                                DefectMode.CROSS_FIELD_CONFLICT.value,
                            )
                            if mode_counts.get(c, 0) > 0
                        ],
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

                for chk_id, dim_score, codes, msg in dim_specs:
                    if not codes:
                        st, sev = CheckStatus.PASS, Severity.INFO
                    elif dim_score >= 0.90 and DefectMode.DUPLICATE_PRIMARY_KEY.value not in codes and DefectMode.REFERENTIAL_INTEGRITY.value not in codes:
                        st, sev = CheckStatus.WARN, Severity.MEDIUM
                    else:
                        st, sev = CheckStatus.FAIL, (
                            Severity.CRITICAL
                            if DefectMode.REFERENTIAL_INTEGRITY.value in codes
                            or DefectMode.DUPLICATE_PRIMARY_KEY.value in codes
                            else Severity.HIGH
                        )
                    checks.append(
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

            # 10. Custom read-only SQL invariant queries
            for q in dataset.custom_sql_queries:
                try:
                    rows = _run_readonly_rows(conn, q.sql)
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
                            DefectRecord(
                                table_name="*sql_invariant*",
                                defect_mode=DefectMode.SQL_INVARIANT_FAILURE,
                                severity=q.severity,
                                observed_value=str(viol_cnt),
                                message=(
                                    f"Custom SQL invariant '{q.query_id}' returned {viol_cnt} "
                                    f"violation row(s) (max allowed {q.max_allowed_violations}): {q.description}"
                                ),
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
                except (ValueError, sqlite3.DatabaseError) as exc:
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
                        DefectRecord(
                            table_name="*sql_invariant*",
                            defect_mode=DefectMode.SQL_INVARIANT_FAILURE,
                            severity=Severity.HIGH,
                            message=f"Custom SQL query '{q.query_id}' rejected/failed: {exc}",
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
        finally:
            conn.close()

        defect_counts = dict(sorted(Counter(d.defect_mode.value for d in all_defects).items()))
        total_rows = sum(ts.row_count for ts in table_summaries)
        clean_rows_total = sum(ts.clean_row_count for ts in table_summaries)
        mean_dqi = round(
            sum(ts.dqi_score for ts in table_summaries) / len(table_summaries), 2
        )
        overall_score = round(mean_dqi / 100.0, 4)
        passed, warned, failed, total = summarize_check_counts(checks)
        status = derive_status(overall_score, failed, warned, pass_threshold=0.92, warn_threshold=0.75)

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

        return ModuleReport(
            module=self.module_name,
            display_name=self.display_name,
            generated_at=utc_now_iso(timestamp),
            execution_mode=ExecutionMode.OFFLINE_DETERMINISTIC,
            status=status,
            score=overall_score,
            passed_checks=passed,
            warned_checks=warned,
            failed_checks=failed,
            total_checks=total,
            fixture_source=fixture_source,
            synthetic_data_used=dataset.metadata.synthetic_fixture,
            fixture_notice=dataset.metadata.fixture_notice,
            summary_metrics=summary_metrics,
            failure_taxonomy_counts=defect_counts or count_failure_codes(checks),
            notes=notes,
            checks=checks,
            details={
                "defect_mode_counts": defect_counts,
                "table_summaries": [ts.model_dump(mode="json") for ts in table_summaries],
                "sql_audit_log": [entry.model_dump(mode="json") for entry in sql_log],
                "defects": [d.model_dump(mode="json") for d in all_defects],
            },
        )
