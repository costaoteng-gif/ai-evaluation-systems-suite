"""Module 4: Quantitative & Financial Reasoning Benchmark."""

from ai_eval_suite.quant_reasoning.evaluator import (
    FormulaEvaluationError,
    QuantReasoningEvaluator,
    UnsafeSQLError,
    execute_readonly_scalar_sql,
    normalize_unit,
    safe_eval_formula,
    within_tolerance,
)
from ai_eval_suite.quant_reasoning.schemas import (
    CandidateSolution,
    CandidateStep,
    QuantDomain,
    QuantReasoningDataset,
    QuantTask,
    QuantTaskResult,
    SQLCheckResult,
    SQLCheckSpec,
    StepCheckResult,
    StepSpec,
)

__all__ = [
    "CandidateSolution",
    "CandidateStep",
    "FormulaEvaluationError",
    "QuantDomain",
    "QuantReasoningDataset",
    "QuantReasoningEvaluator",
    "QuantTask",
    "QuantTaskResult",
    "SQLCheckResult",
    "SQLCheckSpec",
    "StepCheckResult",
    "StepSpec",
    "UnsafeSQLError",
    "execute_readonly_scalar_sql",
    "normalize_unit",
    "safe_eval_formula",
    "within_tolerance",
]
