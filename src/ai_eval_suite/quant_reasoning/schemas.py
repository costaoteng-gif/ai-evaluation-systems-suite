"""Strict schemas for Module 4: Quantitative & Financial Reasoning Benchmark."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import Field, model_validator

from ai_eval_suite.core.base import FixtureMetadata, StrictModel, ensure_unique_ids

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


class QuantDomain(StrEnum):
    """Supported quantitative and financial benchmark domains."""

    ARITHMETIC_ALGEBRA = "arithmetic_algebra"
    STATISTICS_PROBABILITY = "statistics_probability"
    CORPORATE_FINANCE = "corporate_finance"
    PORTFOLIO_ANALYTICS = "portfolio_analytics"
    UNIT_ECONOMICS = "unit_economics"


class StepSpec(StrictModel):
    """Single reference derivation step with an executable Python math formula."""

    step_id: str = Field(..., min_length=1)
    variable_name: str = Field(
        ...,
        min_length=1,
        pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$",
        description="Identifier bound after this step so subsequent steps can reference it.",
    )
    description: str = Field(..., min_length=1)
    formula: str = Field(..., min_length=1)
    expected_value: float
    unit: str = Field(default="unitless", min_length=1)
    rounding_decimals: int = Field(default=4, ge=0, le=12)
    abs_tolerance: float = Field(default=1e-3, ge=0.0)
    rel_tolerance: float = Field(default=1e-3, ge=0.0)


class CandidateStep(StrictModel):
    """Submitted derivation step from a model/candidate solution."""

    step_id: str = Field(..., min_length=1)
    formula: str | None = None
    computed_value: float
    unit: str = Field(default="unitless", min_length=1)
    reported_text: str | None = None


class SQLCheckSpec(StrictModel):
    """Deterministic SQLite verification check executed against task ledger tables."""

    check_name: str = Field(..., min_length=1)
    reference_sql: str = Field(..., min_length=1)
    expected_value: float
    abs_tolerance: float = Field(default=1e-2, ge=0.0)
    rel_tolerance: float = Field(default=1e-3, ge=0.0)
    description: str = ""


class CandidateSolution(StrictModel):
    """Candidate response bundle for a QuantTask."""

    model_name: str = Field(default="candidate_model", min_length=1)
    steps: list[CandidateStep] = Field(default_factory=list)
    final_value: float
    final_unit: str = Field(default="unitless", min_length=1)
    final_reported_text: str | None = Field(
        default=None,
        description="Optional formatted numeric text to check exact decimal rounding display.",
    )
    candidate_sql: dict[str, str] = Field(
        default_factory=dict,
        description="Optional mapping of SQLCheckSpec.check_name -> candidate SELECT query.",
    )


class QuantTask(StrictModel):
    """Single multi-step quantitative/financial reasoning benchmark task."""

    task_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    domain: QuantDomain
    prompt: str = Field(..., min_length=1)
    inputs: dict[str, float] = Field(default_factory=dict)
    reference_steps: list[StepSpec] = Field(..., min_length=1)
    expected_final_value: float
    expected_unit: str = Field(default="unitless", min_length=1)
    expected_decimals: int = Field(default=2, ge=0, le=10)
    abs_tolerance: float = Field(default=1e-2, ge=0.0)
    rel_tolerance: float = Field(default=1e-3, ge=0.0)
    sqlite_setup_sql: list[str] = Field(default_factory=list)
    sql_checks: list[SQLCheckSpec] = Field(default_factory=list)
    candidate: CandidateSolution
    expected_pass: bool | None = None

    @model_validator(mode="after")
    def _validate_structure(self) -> QuantTask:
        for key in self.inputs:
            if not _IDENT_RE.match(key):
                raise ValueError(f"Task '{self.task_id}' has invalid input variable name '{key}'.")
        ctx = f"Task '{self.task_id}'"
        ensure_unique_ids((s.step_id for s in self.reference_steps), "step_id", context=ctx)
        ensure_unique_ids(
            (s.variable_name for s in self.reference_steps), "variable_name", context=ctx
        )
        ensure_unique_ids((c.check_name for c in self.sql_checks), "check_name", context=ctx)
        ensure_unique_ids((s.step_id for s in self.candidate.steps), "candidate step_id", context=ctx)
        return self


class StepCheckResult(StrictModel):
    """Verification outcome for one derivation step."""

    step_id: str
    variable_name: str
    reference_formula_value: float | None = None
    reference_self_consistent: bool
    expected_value: float
    candidate_value: float | None = None
    candidate_formula_eval: float | None = None
    candidate_unit: str | None = None
    expected_unit: str
    passed: bool
    is_cascading_error: bool = False
    abs_error: float | None = None
    rel_error: float | None = None
    failure_codes: list[str] = Field(default_factory=list)
    message: str


class SQLCheckResult(StrictModel):
    """Verification outcome for one SQLite SQL audit assertion."""

    check_name: str
    reference_value: float | None = None
    reference_passed: bool
    candidate_sql_supplied: bool = False
    candidate_value: float | None = None
    candidate_passed: bool | None = None
    expected_value: float
    failure_codes: list[str] = Field(default_factory=list)
    message: str


class QuantTaskResult(StrictModel):
    """Complete verification output for one QuantTask."""

    task_id: str
    title: str
    domain: QuantDomain
    model_name: str
    passed: bool
    expected_pass: bool | None = None
    matches_expected: bool | None = None
    composite_score: float = Field(..., ge=0.0, le=1.0)
    step_accuracy: float = Field(..., ge=0.0, le=1.0)
    final_value_passed: bool
    unit_passed: bool
    rounding_passed: bool
    sql_passed: bool
    reference_verified: bool
    first_divergent_step: str | None = None
    expected_final_value: float
    candidate_final_value: float
    final_abs_error: float
    final_rel_error: float
    step_results: list[StepCheckResult] = Field(default_factory=list)
    sql_results: list[SQLCheckResult] = Field(default_factory=list)
    failure_codes: list[str] = Field(default_factory=list)
    summary: str


class QuantReasoningDataset(StrictModel):
    """Top-level validated input dataset for Module 4."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    tasks: list[QuantTask] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_unique_ids(self) -> QuantReasoningDataset:
        ensure_unique_ids((t.task_id for t in self.tasks), "task_id")
        return self
