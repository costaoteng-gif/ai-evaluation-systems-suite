"""Module 4 Evaluator: Quantitative & Financial Reasoning Benchmark (Python + SQLite)."""

from __future__ import annotations

import ast
import math
import operator
import re
import sqlite3
from collections.abc import Callable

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
from ai_eval_suite.quant_reasoning.schemas import (
    QuantDomain,
    QuantReasoningDataset,
    QuantTask,
    QuantTaskResult,
    SQLCheckResult,
    SQLCheckSpec,
    StepCheckResult,
)


class FormulaEvaluationError(ValueError):
    """Raised when a formula is unsafe, syntactically invalid, or mathematically undefined."""


class UnsafeSQLError(ValueError):
    """Raised when a verification SQL query attempts a non-read-only operation."""


_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "pow": pow,
    "floor": math.floor,
    "ceil": math.ceil,
}

_UNIT_ALIASES: dict[str, str] = {
    "usd": "usd",
    "$": "usd",
    "dollars": "usd",
    "dollar": "usd",
    "eur": "eur",
    "€": "eur",
    "gbp": "gbp",
    "£": "gbp",
    "%": "percent",
    "pct": "percent",
    "percent": "percent",
    "percentage": "percent",
    "bps": "bps",
    "basis_points": "bps",
    "basis points": "bps",
    "ratio": "ratio",
    "decimal": "ratio",
    "unitless": "ratio",
    "x": "multiple",
    "multiple": "multiple",
    "times": "multiple",
    "days": "days",
    "day": "days",
    "months": "months",
    "month": "months",
    "years": "years",
    "year": "years",
    "z": "sigma",
    "sigma": "sigma",
    "std": "sigma",
    "sd": "sigma",
    "units": "units",
    "unit": "units",
    "customers": "customers",
    "usd_per_month": "usd/month",
    "usd/month": "usd/month",
    "usd_sq": "usd^2",
    "usd^2": "usd^2",
    "pct_sq": "percent^2",
    "percent^2": "percent^2",
}

_ALLOWED_READONLY_ACTIONS: frozenset[int] = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }
)


def normalize_unit(unit: str) -> str:
    """Canonicalize common financial/statistical unit labels."""
    key = re.sub(r"\s+", " ", unit.strip().lower())
    return _UNIT_ALIASES.get(key, key)


def within_tolerance(
    candidate: float, expected: float, abs_tol: float, rel_tol: float
) -> tuple[bool, float, float]:
    """Return ``(ok, abs_error, rel_error)`` using max(abs_tol, rel_tol * |expected|)."""
    abs_err = abs(candidate - expected)
    denom = abs(expected) if abs(expected) > 1e-12 else 1.0
    rel_err = abs_err / denom
    allowed = max(abs_tol, rel_tol * abs(expected))
    return abs_err <= allowed + 1e-15, abs_err, rel_err


def _is_percent_scale_mismatch(
    cand_val: float, exp_val: float, cand_unit: str, exp_unit: str
) -> bool:
    """Detect common 100x confusion between decimal ratio (0.12) and percentage (12.0%)."""
    cu = normalize_unit(cand_unit)
    eu = normalize_unit(exp_unit)
    if abs(exp_val) < 1e-9 or abs(cand_val) < 1e-9:
        return False
    ratio_100 = abs(cand_val * 100.0 - exp_val) <= max(1e-3, 0.02 * abs(exp_val))
    div_100 = abs(cand_val / 100.0 - exp_val) <= max(1e-3, 0.02 * abs(exp_val))
    if eu == "percent" and (ratio_100 or (cu == "ratio" and ratio_100)):
        return True
    if eu == "ratio" and (div_100 or (cu == "percent" and div_100)):
        return True
    if eu == "percent" and cu == "percent" and ratio_100:
        return True
    return False


def _count_reported_decimals(reported_text: str) -> int | None:
    """Extract the decimal place count from a formatted scalar string like '$1,234.56' or '12.5%'."""
    match = re.search(r"-?\d+(?:,\d{3})*(?:\.(\d+))?", reported_text)
    if not match:
        return None
    frac = match.group(1)
    return len(frac) if frac is not None else 0


def safe_eval_formula(expression: str, variables: dict[str, float]) -> float:
    """Evaluate an arithmetic formula strictly via AST whitelist (no raw eval/exec)."""
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaEvaluationError(f"Invalid formula syntax '{expression}': {exc.msg}") from exc

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise FormulaEvaluationError(f"Unsupported literal type: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if node.id in variables:
                return float(variables[node.id])
            if node.id == "pi":
                return math.pi
            if node.id == "e":
                return math.e
            raise FormulaEvaluationError(f"Unknown variable '{node.id}' in formula '{expression}'.")
        if isinstance(node, ast.UnaryOp):
            op_fn = _UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise FormulaEvaluationError(f"Disallowed unary operator: {type(node.op).__name__}")
            return float(op_fn(_eval(node.operand)))
        if isinstance(node, ast.BinOp):
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(right) > 100.0:
                    raise FormulaEvaluationError(f"Exponent {right} exceeds safety bound (+/-100).")
                if left < 0 and not float(right).is_integer():
                    raise FormulaEvaluationError("Cannot raise negative base to fractional exponent.")
                result = left**right
            else:
                bin_fn = _BINARY_OPS.get(type(node.op))
                if bin_fn is None:
                    raise FormulaEvaluationError(
                        f"Disallowed binary operator: {type(node.op).__name__}"
                    )
                if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and abs(right) == 0.0:
                    raise FormulaEvaluationError(f"Division by zero in formula '{expression}'.")
                result = bin_fn(left, right)
            if not math.isfinite(result):
                raise FormulaEvaluationError(f"Non-finite numeric result in '{expression}'.")
            return float(result)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                func_name = node.func.id if isinstance(node.func, ast.Name) else type(node.func).__name__
                raise FormulaEvaluationError(f"Disallowed function call '{func_name}'.")
            if node.keywords:
                raise FormulaEvaluationError("Keyword arguments are not allowed in formula calls.")
            args = [_eval(arg) for arg in node.args]
            fn = _SAFE_FUNCS[node.func.id]
            try:
                if node.func.id == "round" and len(args) == 2:
                    result = float(round(args[0], int(args[1])))
                else:
                    result = float(fn(*args))
            except (ValueError, TypeError, OverflowError, ZeroDivisionError) as exc:
                raise FormulaEvaluationError(
                    f"Math domain error calling '{node.func.id}': {exc}"
                ) from exc
            if not math.isfinite(result):
                raise FormulaEvaluationError(f"Non-finite result from '{node.func.id}'.")
            return result
        raise FormulaEvaluationError(f"Disallowed AST node '{type(node).__name__}'.")

    return _eval(tree)


def execute_readonly_scalar_sql(conn: sqlite3.Connection, sql: str) -> float:
    """Execute a strictly read-only SQLite SELECT/WITH query returning a single scalar float."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise UnsafeSQLError("SQL query is empty.")
    if ";" in cleaned:
        raise UnsafeSQLError("Multiple SQL statements are prohibited in read-only checks.")
    if not re.match(r"^(?:SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise UnsafeSQLError("Only read-only SELECT / WITH queries are permitted.")

    def _authorizer(
        action: int,
        _arg1: str | None,
        _arg2: str | None,
        _dbname: str | None,
        _source: str | None,
    ) -> int:
        if action in _ALLOWED_READONLY_ACTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    conn.set_authorizer(_authorizer)
    try:
        cursor = conn.execute(cleaned)
        row = cursor.fetchone()
    except sqlite3.DatabaseError as exc:
        raise UnsafeSQLError(f"SQL execution failed: {exc}") from exc
    finally:
        conn.set_authorizer(None)

    if row is None or row[0] is None:
        raise UnsafeSQLError("SQL query returned NULL or zero rows.")
    try:
        value = float(row[0])
    except (TypeError, ValueError) as exc:
        raise UnsafeSQLError(f"SQL query returned non-numeric value: {row[0]!r}") from exc
    if not math.isfinite(value):
        raise UnsafeSQLError(f"SQL query returned non-finite value: {value!r}")
    return value


class QuantReasoningEvaluator(BaseEvaluator[QuantReasoningDataset]):
    """Evaluates multi-step quantitative & financial solutions using safe AST math + SQLite SQL."""

    module_name = "quant_reasoning"
    display_name = "Quantitative & Financial Reasoning Benchmark"
    description = (
        "Multi-step math, statistics, and financial benchmark verifying step formulas via safe AST "
        "evaluation, units/percent scaling, rounding precision, tolerances, and SQLite SQL assertions."
    )

    @classmethod
    def input_schema(cls) -> type[QuantReasoningDataset]:
        return QuantReasoningDataset

    @classmethod
    def available_checks(cls) -> list[CheckDefinition]:
        return [
            CheckDefinition(
                check_id="QR-STEPS",
                name="Step-by-Step Formula & Trace Verification",
                description="Verifies reference formulas and candidate derivation steps, detecting first divergence and cascading errors.",
                category="formula_logic",
                failure_codes=[
                    "REFERENCE_FORMULA_ERROR",
                    "MISSING_STEP",
                    "FORMULA_LOGIC_ERROR",
                    "ARITHMETIC_ERROR",
                    "CASCADING_ERROR",
                    "UNIT_MISMATCH",
                    "PERCENT_SCALE_ERROR",
                ],
            ),
            CheckDefinition(
                check_id="QR-FINAL",
                name="Final Answer, Units, Rounding & Tolerance Check",
                description="Checks absolute/relative numerical tolerance, canonical unit match, percent scale, and decimal rounding.",
                category="numerical_tolerance",
                failure_codes=[
                    "TOLERANCE_EXCEEDED",
                    "UNIT_MISMATCH",
                    "PERCENT_SCALE_ERROR",
                    "ROUNDING_ERROR",
                    "CALIBRATION_MISMATCH",
                ],
            ),
            CheckDefinition(
                check_id="QR-SQL",
                name="SQLite Read-Only SQL Verification",
                description="Recomputes ledger/portfolio metrics in an isolated in-memory SQLite DB and validates candidate SELECT queries.",
                category="sql_verification",
                failure_codes=["SQL_VERIFICATION_FAILED", "SQL_SYNTAX_OR_SAFETY_ERROR"],
            ),
        ]

    def _run_sql_checks(self, task: QuantTask) -> list[SQLCheckResult]:
        if not task.sql_checks:
            return []
        results: list[SQLCheckResult] = []
        conn = sqlite3.connect(":memory:")
        try:
            for stmt in task.sqlite_setup_sql:
                conn.executescript(stmt)
            for spec in task.sql_checks:
                results.append(self._run_single_sql_check(conn, spec, task.candidate.candidate_sql))
        finally:
            conn.close()
        return results

    @staticmethod
    def _run_single_sql_check(
        conn: sqlite3.Connection,
        spec: SQLCheckSpec,
        candidate_sql_map: dict[str, str],
    ) -> SQLCheckResult:
        failures: list[str] = []
        try:
            ref_val = execute_readonly_scalar_sql(conn, spec.reference_sql)
            ref_ok, ref_abs, _ = within_tolerance(
                ref_val, spec.expected_value, spec.abs_tolerance, spec.rel_tolerance
            )
            if not ref_ok:
                failures.append("SQL_VERIFICATION_FAILED")
        except UnsafeSQLError as exc:
            return SQLCheckResult(
                check_name=spec.check_name,
                reference_value=None,
                reference_passed=False,
                expected_value=spec.expected_value,
                failure_codes=["SQL_SYNTAX_OR_SAFETY_ERROR"],
                message=f"Reference SQL failed: {exc}",
            )

        cand_sql = candidate_sql_map.get(spec.check_name)
        if cand_sql is None:
            return SQLCheckResult(
                check_name=spec.check_name,
                reference_value=round(ref_val, 6),
                reference_passed=ref_ok,
                candidate_sql_supplied=False,
                expected_value=spec.expected_value,
                failure_codes=sorted(set(failures)),
                message=(
                    f"Reference SQL returned {ref_val:.4f} (expected {spec.expected_value:.4f}, "
                    f"abs_err={ref_abs:.4g}); no candidate SQL supplied."
                ),
            )

        try:
            cand_val = execute_readonly_scalar_sql(conn, cand_sql)
            cand_ok, cand_abs, _ = within_tolerance(
                cand_val, spec.expected_value, spec.abs_tolerance, spec.rel_tolerance
            )
            if not cand_ok:
                failures.append("SQL_VERIFICATION_FAILED")
            msg = (
                f"Candidate SQL returned {cand_val:.4f} vs reference {ref_val:.4f} "
                f"(expected {spec.expected_value:.4f}, abs_err={cand_abs:.4g})."
            )
            return SQLCheckResult(
                check_name=spec.check_name,
                reference_value=round(ref_val, 6),
                reference_passed=ref_ok,
                candidate_sql_supplied=True,
                candidate_value=round(cand_val, 6),
                candidate_passed=cand_ok,
                expected_value=spec.expected_value,
                failure_codes=sorted(set(failures)),
                message=msg,
            )
        except UnsafeSQLError as exc:
            failures.append("SQL_SYNTAX_OR_SAFETY_ERROR")
            return SQLCheckResult(
                check_name=spec.check_name,
                reference_value=round(ref_val, 6),
                reference_passed=ref_ok,
                candidate_sql_supplied=True,
                candidate_value=None,
                candidate_passed=False,
                expected_value=spec.expected_value,
                failure_codes=sorted(set(failures)),
                message=f"Candidate SQL rejected: {exc}",
            )

    def evaluate_task(self, task: QuantTask) -> QuantTaskResult:
        """Verify all steps, units, rounding, tolerance, and SQLite SQL checks for a task."""
        ref_env: dict[str, float] = dict(task.inputs)
        cand_env: dict[str, float] = dict(task.inputs)
        cand_steps_by_id = {s.step_id: s for s in task.candidate.steps}

        step_results: list[StepCheckResult] = []
        task_failures: list[str] = []
        reference_verified = True
        first_divergent: str | None = None
        prior_step_failed = False

        for spec in task.reference_steps:
            step_failures: list[str] = []
            # 1. Verify reference formula self-consistency
            ref_eval: float | None = None
            ref_ok = False
            try:
                ref_eval = safe_eval_formula(spec.formula, ref_env)
                ref_ok, _, _ = within_tolerance(
                    ref_eval, spec.expected_value, spec.abs_tolerance, spec.rel_tolerance
                )
                ref_env[spec.variable_name] = ref_eval
            except FormulaEvaluationError:
                ref_env[spec.variable_name] = spec.expected_value
                ref_ok = False

            if not ref_ok:
                reference_verified = False
                step_failures.append("REFERENCE_FORMULA_ERROR")

            # 2. Verify candidate step
            c_step = cand_steps_by_id.get(spec.step_id)
            if c_step is None:
                step_failures.append("MISSING_STEP")
                if first_divergent is None:
                    first_divergent = spec.step_id
                prior_step_failed = True
                cand_env[spec.variable_name] = ref_env[spec.variable_name]
                step_results.append(
                    StepCheckResult(
                        step_id=spec.step_id,
                        variable_name=spec.variable_name,
                        reference_formula_value=round(ref_eval, 6) if ref_eval is not None else None,
                        reference_self_consistent=ref_ok,
                        expected_value=spec.expected_value,
                        expected_unit=spec.unit,
                        passed=False,
                        failure_codes=sorted(set(step_failures)),
                        message=f"Missing required derivation step '{spec.step_id}' ({spec.description}).",
                    )
                )
                task_failures.extend(step_failures)
                continue

            val_ok, abs_err, rel_err = within_tolerance(
                c_step.computed_value, spec.expected_value, spec.abs_tolerance, spec.rel_tolerance
            )
            scale_err = not val_ok and _is_percent_scale_mismatch(
                c_step.computed_value, spec.expected_value, c_step.unit, spec.unit
            )
            unit_ok = normalize_unit(c_step.unit) == normalize_unit(spec.unit)
            if scale_err:
                step_failures.append("PERCENT_SCALE_ERROR")
            elif not unit_ok:
                step_failures.append("UNIT_MISMATCH")

            cand_formula_eval: float | None = None
            is_cascading = False
            if c_step.formula:
                try:
                    # Evaluate candidate formula on clean reference inputs to check formula logic
                    eval_on_ref = safe_eval_formula(c_step.formula, ref_env)
                    # Also evaluate on candidate's upstream variables to detect cascading errors
                    cand_formula_eval = safe_eval_formula(c_step.formula, cand_env)
                    formula_matches_ref, _, _ = within_tolerance(
                        eval_on_ref, spec.expected_value, spec.abs_tolerance, spec.rel_tolerance
                    )
                    arith_matches_own, _, _ = within_tolerance(
                        c_step.computed_value,
                        cand_formula_eval,
                        spec.abs_tolerance,
                        spec.rel_tolerance,
                    )
                    if not formula_matches_ref and not scale_err:
                        step_failures.append("FORMULA_LOGIC_ERROR")
                    elif prior_step_failed and formula_matches_ref and arith_matches_own and not val_ok:
                        is_cascading = True
                        step_failures.append("CASCADING_ERROR")
                    elif not arith_matches_own and not scale_err:
                        step_failures.append("ARITHMETIC_ERROR")
                except FormulaEvaluationError:
                    step_failures.append("FORMULA_LOGIC_ERROR")
            elif not val_ok and not scale_err:
                # Without formula, test if reference formula evaluated on candidate's upstream env reproduces value
                if prior_step_failed:
                    try:
                        expected_from_cand = safe_eval_formula(spec.formula, cand_env)
                        cascade_ok, _, _ = within_tolerance(
                            c_step.computed_value,
                            expected_from_cand,
                            spec.abs_tolerance,
                            spec.rel_tolerance,
                        )
                        if cascade_ok:
                            is_cascading = True
                            step_failures.append("CASCADING_ERROR")
                        else:
                            step_failures.append("ARITHMETIC_ERROR")
                    except FormulaEvaluationError:
                        step_failures.append("ARITHMETIC_ERROR")
                else:
                    step_failures.append("ARITHMETIC_ERROR")

            cand_env[spec.variable_name] = c_step.computed_value
            step_passed = val_ok and unit_ok and "FORMULA_LOGIC_ERROR" not in step_failures
            if not step_passed:
                if first_divergent is None:
                    first_divergent = spec.step_id
                prior_step_failed = True

            msg = (
                f"Step '{spec.step_id}' ({spec.variable_name}): candidate={c_step.computed_value} "
                f"{c_step.unit} vs expected={spec.expected_value} {spec.unit} "
                f"(abs_err={abs_err:.4g})."
            )
            if is_cascading:
                msg += " Formula is valid; discrepancy propagated from an earlier step."

            step_results.append(
                StepCheckResult(
                    step_id=spec.step_id,
                    variable_name=spec.variable_name,
                    reference_formula_value=round(ref_eval, 6) if ref_eval is not None else None,
                    reference_self_consistent=ref_ok,
                    expected_value=spec.expected_value,
                    candidate_value=c_step.computed_value,
                    candidate_formula_eval=(
                        round(cand_formula_eval, 6) if cand_formula_eval is not None else None
                    ),
                    candidate_unit=c_step.unit,
                    expected_unit=spec.unit,
                    passed=step_passed,
                    is_cascading_error=is_cascading,
                    abs_error=round(abs_err, 6),
                    rel_error=round(rel_err, 6),
                    failure_codes=sorted(set(step_failures)),
                    message=msg,
                )
            )
            task_failures.extend(step_failures)

        # 3. Final answer tolerance, unit, percent scale, and rounding checks
        cand = task.candidate
        final_ok, final_abs, final_rel = within_tolerance(
            cand.final_value,
            task.expected_final_value,
            task.abs_tolerance,
            task.rel_tolerance,
        )
        final_scale_err = not final_ok and _is_percent_scale_mismatch(
            cand.final_value, task.expected_final_value, cand.final_unit, task.expected_unit
        )
        final_unit_ok = normalize_unit(cand.final_unit) == normalize_unit(task.expected_unit)

        rounding_ok = True
        if not final_ok and not final_scale_err:
            # Check if premature coarse rounding explains the gap (e.g. rounded to integer instead of 2 dp)
            coarse_decimals = max(0, task.expected_decimals - 1)
            coarse_rounded = round(task.expected_final_value, coarse_decimals)
            int_rounded = round(task.expected_final_value, 0)
            if (
                abs(cand.final_value - coarse_rounded) <= 1e-9
                or (task.expected_decimals >= 1 and abs(cand.final_value - int_rounded) <= 1e-9)
            ) and abs(task.expected_final_value - cand.final_value) > task.abs_tolerance:
                rounding_ok = False
                task_failures.append("ROUNDING_ERROR")
            else:
                task_failures.append("TOLERANCE_EXCEEDED")
        elif cand.final_reported_text is not None:
            reported_dp = _count_reported_decimals(cand.final_reported_text)
            if reported_dp is not None and reported_dp < task.expected_decimals:
                # Only flag under-rounding when trailing digit actually carries non-zero info
                expected_str = f"{round(task.expected_final_value, task.expected_decimals):.{task.expected_decimals}f}"
                if not expected_str.endswith("0" * (task.expected_decimals - reported_dp)):
                    rounding_ok = False
                    task_failures.append("ROUNDING_ERROR")

        if final_scale_err:
            task_failures.append("PERCENT_SCALE_ERROR")
        elif not final_unit_ok:
            task_failures.append("UNIT_MISMATCH")

        # 4. SQLite SQL checks
        sql_results = self._run_sql_checks(task)
        sql_passed = all(
            sr.reference_passed and (sr.candidate_passed is not False) for sr in sql_results
        )
        for sr in sql_results:
            task_failures.extend(sr.failure_codes)

        step_accuracy = (
            round(sum(1 for sr in step_results if sr.passed) / len(step_results), 4)
            if step_results
            else 1.0
        )
        final_sig = 1.0 if final_ok else (0.45 if (not rounding_ok) else (0.30 if final_scale_err else 0.0))
        unit_sig = 1.0 if (final_unit_ok and not final_scale_err) else 0.0
        sql_sig = (
            sum(
                1.0 if (sr.reference_passed and sr.candidate_passed is not False) else 0.0
                for sr in sql_results
            )
            / len(sql_results)
            if sql_results
            else 1.0
        )
        if sql_results:
            composite = round(
                0.35 * step_accuracy + 0.35 * final_sig + 0.10 * unit_sig + 0.20 * sql_sig, 4
            )
        else:
            composite = round(0.45 * step_accuracy + 0.45 * final_sig + 0.10 * unit_sig, 4)

        passed = (
            final_ok
            and final_unit_ok
            and rounding_ok
            and sql_passed
            and reference_verified
            and all(sr.passed for sr in step_results)
        )
        matches_expected: bool | None = None
        if task.expected_pass is not None:
            matches_expected = passed == task.expected_pass
            if not matches_expected:
                task_failures.append("CALIBRATION_MISMATCH")

        summary = (
            f"{task.title}: final={cand.final_value} {cand.final_unit} "
            f"(expected {task.expected_final_value} {task.expected_unit}, abs_err={final_abs:.4g}), "
            f"steps={sum(1 for s in step_results if s.passed)}/{len(step_results)}"
            + (f", first_divergence={first_divergent}" if first_divergent else "")
            + (f", sql_ok={sql_passed}" if sql_results else "")
            + "."
        )

        return QuantTaskResult(
            task_id=task.task_id,
            title=task.title,
            domain=task.domain,
            model_name=cand.model_name,
            passed=passed,
            expected_pass=task.expected_pass,
            matches_expected=matches_expected,
            composite_score=composite,
            step_accuracy=step_accuracy,
            final_value_passed=final_ok,
            unit_passed=final_unit_ok and not final_scale_err,
            rounding_passed=rounding_ok,
            sql_passed=sql_passed,
            reference_verified=reference_verified,
            first_divergent_step=first_divergent,
            expected_final_value=task.expected_final_value,
            candidate_final_value=cand.final_value,
            final_abs_error=round(final_abs, 6),
            final_rel_error=round(final_rel, 6),
            step_results=step_results,
            sql_results=sql_results,
            failure_codes=sorted(set(task_failures)),
            summary=summary,
        )

    def evaluate(
        self,
        dataset: QuantReasoningDataset,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        results = [self.evaluate_task(t) for t in dataset.tasks]
        checks: list[CheckResult] = []

        for res in results:
            step_codes = sorted(
                {c for sr in res.step_results for c in sr.failure_codes}
            )
            checks.append(
                CheckResult(
                    check_id="QR-STEPS",
                    item_id=res.task_id,
                    status=(
                        CheckStatus.PASS
                        if res.step_accuracy == 1.0 and res.reference_verified
                        else (CheckStatus.WARN if res.step_accuracy >= 0.5 else CheckStatus.FAIL)
                    ),
                    score=res.step_accuracy,
                    severity=(
                        Severity.INFO
                        if res.step_accuracy == 1.0
                        else (Severity.HIGH if "FORMULA_LOGIC_ERROR" in step_codes else Severity.MEDIUM)
                    ),
                    failure_codes=step_codes,
                    message=(
                        f"{sum(1 for s in res.step_results if s.passed)}/{len(res.step_results)} "
                        f"steps verified"
                        + (f" (first divergence: {res.first_divergent_step})." if res.first_divergent_step else ".")
                    ),
                )
            )

            final_codes = [
                c
                for c in res.failure_codes
                if c
                in {
                    "TOLERANCE_EXCEEDED",
                    "UNIT_MISMATCH",
                    "PERCENT_SCALE_ERROR",
                    "ROUNDING_ERROR",
                    "CALIBRATION_MISMATCH",
                }
            ]
            final_ok_all = res.final_value_passed and res.unit_passed and res.rounding_passed
            checks.append(
                CheckResult(
                    check_id="QR-FINAL",
                    item_id=res.task_id,
                    status=(
                        CheckStatus.PASS
                        if final_ok_all
                        else (CheckStatus.WARN if (not res.rounding_passed and res.unit_passed) else CheckStatus.FAIL)
                    ),
                    score=(
                        1.0
                        if final_ok_all
                        else (0.5 if not res.rounding_passed else 0.0)
                    ),
                    severity=(
                        Severity.INFO
                        if final_ok_all
                        else (Severity.LOW if not res.rounding_passed else Severity.HIGH)
                    ),
                    failure_codes=final_codes,
                    message=res.summary,
                )
            )

            if res.sql_results:
                sql_codes = sorted({c for sr in res.sql_results for c in sr.failure_codes})
                sql_pass_cnt = sum(
                    1
                    for sr in res.sql_results
                    if sr.reference_passed and sr.candidate_passed is not False
                )
                checks.append(
                    CheckResult(
                        check_id="QR-SQL",
                        item_id=res.task_id,
                        status=CheckStatus.PASS if res.sql_passed else CheckStatus.FAIL,
                        score=round(sql_pass_cnt / len(res.sql_results), 4),
                        severity=Severity.INFO if res.sql_passed else Severity.HIGH,
                        failure_codes=sql_codes,
                        message=(
                            f"SQLite SQL checks: {sql_pass_cnt}/{len(res.sql_results)} passed."
                        ),
                    )
                )

        per_domain: dict[str, dict[str, float | int]] = {}
        for dom in QuantDomain:
            dom_res = [r for r in results if r.domain == dom]
            if not dom_res:
                continue
            per_domain[dom.value] = {
                "total": len(dom_res),
                "passed": sum(1 for r in dom_res if r.passed),
                "mean_score": round(
                    sum(r.composite_score for r in dom_res) / len(dom_res), 4
                ),
            }

        passed, warned, failed, total = summarize_check_counts(checks)
        overall_score = round(sum(r.composite_score for r in results) / len(results), 4)
        status = derive_status(overall_score, failed, warned, pass_threshold=0.80, warn_threshold=0.55)

        total_sql = sum(len(r.sql_results) for r in results)
        passed_sql = sum(
            1
            for r in results
            for sr in r.sql_results
            if sr.reference_passed and sr.candidate_passed is not False
        )
        labeled = [r for r in results if r.matches_expected is not None]
        cal_acc = (
            round(sum(1 for r in labeled if r.matches_expected) / len(labeled), 4)
            if labeled
            else None
        )

        notes = [
            f"Evaluated {len(results)} multi-step quantitative task(s); "
            f"{sum(1 for r in results if r.passed)}/{len(results)} fully passed all checks.",
            f"All {sum(1 for r in results if r.reference_verified)}/{len(results)} reference "
            f"derivations verified self-consistent via safe AST evaluator.",
            f"SQLite read-only verification executed {total_sql} SQL check(s) ({passed_sql} passed).",
        ]

        summary_metrics = {
            "total_tasks": len(results),
            "passed_tasks": sum(1 for r in results if r.passed),
            "task_pass_rate": round(
                sum(1 for r in results if r.passed) / len(results), 4
            ),
            "mean_step_accuracy": round(
                sum(r.step_accuracy for r in results) / len(results), 4
            ),
            "reference_verified_tasks": sum(1 for r in results if r.reference_verified),
            "sql_checks_total": total_sql,
            "sql_checks_passed": passed_sql,
            "unit_pass_count": sum(1 for r in results if r.unit_passed),
            "rounding_pass_count": sum(1 for r in results if r.rounding_passed),
            "calibration_accuracy": cal_acc,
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
            failure_taxonomy_counts=count_failure_codes(checks),
            notes=notes,
            checks=checks,
            details={
                "per_domain_summary": per_domain,
                "task_results": [r.model_dump(mode="json") for r in results],
            },
        )
