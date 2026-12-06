"""Tests for Module 4: Quantitative & Financial Reasoning Benchmark (Python + SQLite)."""

from __future__ import annotations

import sqlite3

import pytest

from ai_eval_suite.quant_reasoning import (
    CandidateSolution,
    CandidateStep,
    FormulaEvaluationError,
    QuantDomain,
    QuantReasoningEvaluator,
    QuantTask,
    SQLCheckSpec,
    StepSpec,
    UnsafeSQLError,
    execute_readonly_scalar_sql,
    normalize_unit,
    safe_eval_formula,
)
from ai_eval_suite.registry import SuiteRunner


def test_safe_eval_formula_valid_and_sandboxed() -> None:
    assert safe_eval_formula("(a + b) * sqrt(c)", {"a": 2.0, "b": 3.0, "c": 16.0}) == 20.0
    assert safe_eval_formula("round(10 / 3, 2)", {}) == 3.33
    assert safe_eval_formula("-x ** 2", {"x": 3.0}) == -9.0

    # Rejects unsafe builtins, attributes, imports, huge exponents, unknown vars, div-by-zero
    for bad in (
        "__import__('os').system('echo hi')",
        "open('/etc/passwd')",
        "(1).__class__",
        "2 ** 999",
        "unknown_var + 1",
        "10 / 0",
        "lambda x: x",
        "[x for x in (1, 2)]",
    ):
        with pytest.raises(FormulaEvaluationError):
            safe_eval_formula(bad, {})


def test_readonly_sqlite_authorizer_blocks_mutations() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE ledger (id INT, amt REAL)")
        conn.execute("INSERT INTO ledger VALUES (1, 50.0), (2, 75.0)")
        assert execute_readonly_scalar_sql(conn, "SELECT SUM(amt) FROM ledger") == 125.0
        assert (
            execute_readonly_scalar_sql(
                conn, "WITH t AS (SELECT amt FROM ledger) SELECT AVG(amt) FROM t"
            )
            == 62.5
        )
        for bad_sql in (
            "DELETE FROM ledger",
            "DROP TABLE ledger",
            "INSERT INTO ledger VALUES (3, 1.0)",
            "SELECT 1; DROP TABLE ledger",
            "PRAGMA table_info(ledger)",
            "SELECT amt FROM ledger WHERE id = 999",
        ):
            with pytest.raises(UnsafeSQLError):
                execute_readonly_scalar_sql(conn, bad_sql)
    finally:
        conn.close()


def test_quant_sample_fixture_cascading_and_scale_errors(
    runner: SuiteRunner, fixed_timestamp: str
) -> None:
    report = runner.run_module("quant_reasoning", timestamp=fixed_timestamp)
    assert report.summary_metrics["calibration_accuracy"] == 1.0
    assert report.summary_metrics["reference_verified_tasks"] == 5
    assert report.summary_metrics["passed_tasks"] == 3
    assert report.summary_metrics["sql_checks_total"] == 5
    assert report.summary_metrics["sql_checks_passed"] == 4

    by_id = {t["task_id"]: t for t in report.details["task_results"]}
    assert by_id["QR-004"]["first_divergent_step"] == "S2"
    assert "FORMULA_LOGIC_ERROR" in by_id["QR-004"]["failure_codes"]
    assert "CASCADING_ERROR" in by_id["QR-004"]["failure_codes"]
    assert by_id["QR-004"]["step_results"][2]["is_cascading_error"] is True

    assert "PERCENT_SCALE_ERROR" in by_id["QR-005"]["failure_codes"]
    assert "SQL_VERIFICATION_FAILED" in by_id["QR-005"]["failure_codes"]


def test_quant_rounding_unit_missing_step_and_unsafe_candidate_sql() -> None:
    assert normalize_unit("$") == normalize_unit("USD") == "usd"
    assert normalize_unit("pct") == normalize_unit("%") == "percent"

    task = QuantTask(
        task_id="QR-EDGE",
        title="Rounding & Missing Step Test",
        domain=QuantDomain.ARITHMETIC_ALGEBRA,
        prompt="Compute 100 / 3 rounded to 2 decimal places.",
        inputs={"num": 100.0, "den": 3.0},
        reference_steps=[
            StepSpec(
                step_id="S1",
                variable_name="quotient",
                description="Divide num by den.",
                formula="num / den",
                expected_value=33.3333,
                unit="USD",
                rounding_decimals=2,
                abs_tolerance=0.01,
                rel_tolerance=0.001,
            )
        ],
        expected_final_value=33.33,
        expected_unit="USD",
        expected_decimals=2,
        abs_tolerance=0.01,
        rel_tolerance=0.0001,
        sqlite_setup_sql=["CREATE TABLE vals (v REAL); INSERT INTO vals VALUES (100.0);"],
        sql_checks=[
            SQLCheckSpec(
                check_name="div3",
                reference_sql="SELECT v / 3.0 FROM vals",
                expected_value=33.3333,
                abs_tolerance=0.01,
            )
        ],
        candidate=CandidateSolution(
            steps=[],  # MISSING_STEP
            final_value=33.0,  # premature integer rounding -> ROUNDING_ERROR
            final_unit="EUR",  # UNIT_MISMATCH
            candidate_sql={"div3": "DROP TABLE vals"},  # SQL_SYNTAX_OR_SAFETY_ERROR
        ),
    )
    res = QuantReasoningEvaluator().evaluate_task(task)
    assert res.passed is False
    assert "MISSING_STEP" in res.failure_codes
    assert "ROUNDING_ERROR" in res.failure_codes
    assert "UNIT_MISMATCH" in res.failure_codes
    assert "SQL_SYNTAX_OR_SAFETY_ERROR" in res.failure_codes
    assert res.step_results[0].reference_self_consistent is True
    assert CandidateStep(step_id="S1", computed_value=33.33, unit="USD").unit == "USD"


def test_quant_formula_limits_and_broken_sqlite_setup() -> None:
    for unsafe_expr in ("2 ** 10000", "pow(2, 10000)", "pow(2, 3, 5)", "round(1.23, 500)", "10.0 ** 400"):
        with pytest.raises(FormulaEvaluationError):
            safe_eval_formula(unsafe_expr, {})

    task = QuantTask(
        task_id="Q-BAD-SQL",
        title="Broken SQL setup",
        domain=QuantDomain.CORPORATE_FINANCE,
        prompt="Broken setup SQL check.",
        inputs={"x": 10.0},
        reference_steps=[
            StepSpec(step_id="S1", variable_name="y", description="identity", formula="x", expected_value=10.0)
        ],
        expected_final_value=10.0,
        sqlite_setup_sql=["CREATE INVALID TABLE SYNTAX"],
        sql_checks=[
            SQLCheckSpec(
                check_name="c1",
                reference_sql="SELECT 10.0",
                expected_value=10.0,
            )
        ],
        candidate=CandidateSolution(
            steps=[CandidateStep(step_id="S1", computed_value=10.0)],
            final_value=10.0,
        ),
    )
    res = QuantReasoningEvaluator().evaluate_task(task)
    assert res.passed is False
    assert "SQL_SYNTAX_OR_SAFETY_ERROR" in res.failure_codes

