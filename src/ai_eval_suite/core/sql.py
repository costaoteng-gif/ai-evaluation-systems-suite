"""Shared read-only SQLite execution and identifier-quoting helpers."""

from __future__ import annotations

import math
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

SAFE_SQL_IDENT_PATTERN = r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$"
_SAFE_IDENT_RE = re.compile(SAFE_SQL_IDENT_PATTERN)
_READONLY_PREFIX_RE = re.compile(r"^(?:SELECT|WITH)\b", re.IGNORECASE)
_READONLY_ACTIONS: frozenset[int] = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }
)


class UnsafeSQLError(ValueError):
    """Raised when a SQL audit query is empty, unsafe, non-read-only, or invalid."""


def quote_sql_ident(name: str) -> str:
    """Validate and double-quote a SQLite identifier."""
    if not _SAFE_IDENT_RE.match(name):
        raise UnsafeSQLError(f"Unsafe SQL identifier rejected: {name!r}")
    return f'"{name}"'


def _prepare_readonly_sql(sql: str) -> str:
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise UnsafeSQLError("SQL query is empty.")
    if ";" in cleaned:
        raise UnsafeSQLError("Multiple SQL statements are prohibited in read-only checks.")
    if not _READONLY_PREFIX_RE.match(cleaned):
        raise UnsafeSQLError("Only read-only SELECT / WITH queries are permitted.")
    return cleaned


@contextmanager
def _readonly_authorizer(conn: sqlite3.Connection) -> Iterator[None]:
    """Enforce read-only SQLite bytecode authorization for the duration of a query."""

    def _authorize(
        action: int,
        _arg1: str | None,
        _arg2: str | None,
        _dbname: str | None,
        _source: str | None,
    ) -> int:
        return sqlite3.SQLITE_OK if action in _READONLY_ACTIONS else sqlite3.SQLITE_DENY

    conn.set_authorizer(_authorize)
    try:
        yield
    finally:
        conn.set_authorizer(None)


def execute_readonly_rows(conn: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    """Execute a single read-only SELECT/WITH query and return rows as dictionaries."""
    cleaned = _prepare_readonly_sql(sql)
    with _readonly_authorizer(conn):
        try:
            cursor = conn.execute(cleaned)
            col_names = [desc[0] for desc in (cursor.description or [])]
            return [dict(zip(col_names, row, strict=False)) for row in cursor.fetchall()]
        except sqlite3.DatabaseError as exc:
            raise UnsafeSQLError(f"SQL execution failed: {exc}") from exc


def execute_readonly_scalar(conn: sqlite3.Connection, sql: str) -> float:
    """Execute a single read-only SELECT/WITH query and return a finite scalar float."""
    cleaned = _prepare_readonly_sql(sql)
    with _readonly_authorizer(conn):
        try:
            row = conn.execute(cleaned).fetchone()
        except sqlite3.DatabaseError as exc:
            raise UnsafeSQLError(f"SQL execution failed: {exc}") from exc

    if row is None or row[0] is None:
        raise UnsafeSQLError("SQL query returned NULL or zero rows.")
    if isinstance(row[0], bool):
        raise UnsafeSQLError(f"SQL query returned non-numeric boolean value: {row[0]!r}")
    try:
        value = float(row[0])
    except (TypeError, ValueError) as exc:
        raise UnsafeSQLError(f"SQL query returned non-numeric value: {row[0]!r}") from exc
    if not math.isfinite(value):
        raise UnsafeSQLError(f"SQL query returned non-finite value: {value!r}")
    return value
