"""Core schemas, status enums, validation helpers, and evaluator base classes."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0.0"
SUITE_VERSION = "1.0.0"
DEFAULT_FIXTURE_NOTICE = (
    "SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation "
    "and testing. Contains no real individuals, secrets, credentials, or confidential data."
)


class StrictModel(BaseModel):
    """Base Pydantic model rejecting unknown fields and non-finite floats while preserving raw whitespace."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        populate_by_name=True,
        str_strip_whitespace=False,
        allow_inf_nan=False,
    )


class CheckStatus(StrEnum):
    """Standard outcome status for checks, modules, and full suite runs."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


class Severity(StrEnum):
    """Standard failure severity levels across evaluation taxonomies."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


SEVERITY_ORDER: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}


class ExecutionMode(StrEnum):
    """Execution backend indicator guaranteeing auditability."""

    OFFLINE_DETERMINISTIC = "offline_deterministic"
    EXTERNAL_ADAPTER = "external_adapter"


class FixtureMetadata(StrictModel):
    """Provenance metadata carried by every sample or user-provided dataset file."""

    synthetic_fixture: bool = Field(
        default=False,
        description="Explicit marker indicating whether records are synthetic sample data.",
    )
    fixture_notice: str = Field(
        default="",
        description="Human-readable disclosure describing dataset provenance.",
    )
    fixture_version: str = Field(default="1.0.0", description="Semantic version of fixture format.")
    seed: int | None = Field(
        default=None,
        description="Deterministic seed used when generating synthetic fixtures.",
    )
    description: str = Field(default="", description="Short dataset description.")


class CheckDefinition(StrictModel):
    """Catalog metadata describing an available check inside an evaluation module."""

    check_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    failure_codes: list[str] = Field(default_factory=list)


class CheckResult(StrictModel):
    """Atomic deterministic check outcome included in a ModuleReport."""

    check_id: str = Field(..., min_length=1)
    item_id: str = Field(..., min_length=1)
    status: CheckStatus
    score: float = Field(..., ge=0.0, le=1.0)
    severity: Severity = Severity.INFO
    failure_codes: list[str] = Field(default_factory=list)
    message: str = Field(..., min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModuleReport(StrictModel):
    """Standardized, serializable audit report produced by any evaluation module."""

    schema_version: str = Field(default=SCHEMA_VERSION)
    suite_version: str = Field(default=SUITE_VERSION)
    module: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    generated_at: str = Field(
        ...,
        description="ISO-8601 UTC timestamp (can be pinned for byte-identical reproducible output).",
    )
    execution_mode: ExecutionMode = ExecutionMode.OFFLINE_DETERMINISTIC
    status: CheckStatus
    score: float = Field(..., ge=0.0, le=1.0)
    passed_checks: int = Field(..., ge=0)
    warned_checks: int = Field(..., ge=0)
    failed_checks: int = Field(..., ge=0)
    total_checks: int = Field(..., ge=0)
    fixture_source: str | None = None
    synthetic_data_used: bool = False
    fixture_notice: str = ""
    summary_metrics: dict[str, Any] = Field(default_factory=dict)
    failure_taxonomy_counts: dict[str, int] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    checks: list[CheckResult] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class SuiteReport(StrictModel):
    """Aggregated audit report combining one or more ModuleReport instances."""

    schema_version: str = Field(default=SCHEMA_VERSION)
    suite_version: str = Field(default=SUITE_VERSION)
    generated_at: str
    execution_mode: ExecutionMode = ExecutionMode.OFFLINE_DETERMINISTIC
    overall_status: CheckStatus
    overall_score: float = Field(..., ge=0.0, le=1.0)
    modules_run: list[str] = Field(default_factory=list)
    module_status_counts: dict[str, int] = Field(default_factory=dict)
    total_checks: int = Field(..., ge=0)
    passed_checks: int = Field(..., ge=0)
    warned_checks: int = Field(..., ge=0)
    failed_checks: int = Field(..., ge=0)
    failure_taxonomy_counts: dict[str, int] = Field(default_factory=dict)
    module_reports: list[ModuleReport] = Field(default_factory=list)


def utc_now_iso(fixed_timestamp: str | None = None) -> str:
    """Return an ISO-8601 UTC timestamp, honoring an explicit pinned value when provided."""
    if fixed_timestamp is not None:
        cleaned = fixed_timestamp.strip()
        if not cleaned:
            raise ValueError("Timestamp cannot be empty or whitespace.")
        return cleaned
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clamp_unit(value: float, *, decimals: int = 4) -> float:
    """Clamp a finite numeric score to [0.0, 1.0] and round deterministically."""
    if not math.isfinite(value):
        raise ValueError(f"Expected finite score, got {value!r}.")
    return round(max(0.0, min(1.0, value)), decimals)


def safe_mean(
    values: Sequence[float], *, default: float = 0.0, decimals: int = 4
) -> float:
    """Return the rounded arithmetic mean of ``values``, or ``default`` when empty."""
    if not values:
        return default
    return round(sum(values) / len(values), decimals)


def compute_calibration_accuracy(
    matches: Iterable[bool | None],
) -> tuple[float | None, int, int]:
    """Return ``(accuracy, matched_count, labeled_count)`` ignoring unlabeled ``None`` entries."""
    labeled = [m for m in matches if m is not None]
    if not labeled:
        return None, 0, 0
    matched = sum(1 for m in labeled if m)
    return round(matched / len(labeled), 4), matched, len(labeled)


def filter_failure_codes(codes: Iterable[str], allowed: AbstractSet[str]) -> list[str]:
    """Return failure codes belonging to ``allowed``, preserving order without duplicates."""
    seen: set[str] = set()
    result: list[str] = []
    for code in codes:
        if code in allowed and code not in seen:
            seen.add(code)
            result.append(code)
    return result


def ensure_unique_ids(
    values: Iterable[str], label: str, *, context: str | None = None
) -> None:
    """Raise ``ValueError`` on the first duplicate identifier encountered."""
    seen: set[str] = set()
    for val in values:
        if val in seen:
            prefix = f"{context} has duplicate" if context else "Duplicate"
            raise ValueError(f"{prefix} {label} detected: '{val}'.")
        seen.add(val)


def ensure_weights_sum_to_one(
    weights: Iterable[float], label: str = "Rubric weights", *, tol: float = 1e-6
) -> None:
    """Raise ``ValueError`` if numeric weights do not sum to 1.0 within ``tol``."""
    total = sum(weights)
    if abs(total - 1.0) > tol:
        raise ValueError(f"{label} must sum to 1.0, got {total:.6f}.")


def max_severity(severities: Iterable[Severity]) -> Severity:
    """Return the highest Severity in ``severities``, or ``Severity.INFO`` when empty."""
    return max(severities, key=lambda s: SEVERITY_ORDER[s], default=Severity.INFO)


def count_failure_codes(checks: Sequence[CheckResult]) -> dict[str, int]:
    """Return deterministically sorted frequency counts of failure taxonomy codes."""
    counter: Counter[str] = Counter()
    for check in checks:
        counter.update(check.failure_codes)
    return dict(sorted(counter.items()))


def summarize_check_counts(checks: Sequence[CheckResult]) -> tuple[int, int, int, int]:
    """Return ``(passed, warned, failed, total)`` counts from ``checks``."""
    passed = sum(1 for c in checks if c.status == CheckStatus.PASS)
    warned = sum(1 for c in checks if c.status == CheckStatus.WARN)
    failed = sum(1 for c in checks if c.status == CheckStatus.FAIL)
    return passed, warned, failed, len(checks)


def derive_status(
    score: float,
    failed_checks: int,
    warned_checks: int,
    pass_threshold: float = 0.80,
    warn_threshold: float = 0.55,
) -> CheckStatus:
    """Derive module-level status deterministically from score and check outcomes."""
    if score >= pass_threshold and failed_checks == 0:
        return CheckStatus.WARN if warned_checks > 0 else CheckStatus.PASS
    if score >= warn_threshold:
        return CheckStatus.WARN
    return CheckStatus.FAIL


DatasetT = TypeVar("DatasetT", bound=BaseModel)


class BaseEvaluator(ABC, Generic[DatasetT]):
    """Abstract base class implemented by all 7 domain evaluators."""

    module_name: str
    display_name: str
    description: str

    @classmethod
    @abstractmethod
    def input_schema(cls) -> type[DatasetT]:
        """Return the strict Pydantic dataset schema accepted by this evaluator."""

    @classmethod
    @abstractmethod
    def available_checks(cls) -> list[CheckDefinition]:
        """Return metadata for all checks executed by this module."""

    @abstractmethod
    def evaluate(
        self,
        dataset: DatasetT,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        """Run deterministic evaluation and return a standardized ModuleReport."""

    def validate_payload(self, raw_payload: dict[str, Any]) -> DatasetT:
        """Validate a raw JSON dictionary strictly against the module input schema."""
        return self.input_schema().model_validate(raw_payload)

    def build_report(
        self,
        *,
        metadata: FixtureMetadata,
        checks: list[CheckResult],
        score: float,
        summary_metrics: dict[str, Any],
        notes: list[str],
        details: dict[str, Any],
        fixture_source: str | None = None,
        timestamp: str | None = None,
        execution_mode: ExecutionMode = ExecutionMode.OFFLINE_DETERMINISTIC,
        pass_threshold: float = 0.80,
        warn_threshold: float = 0.55,
        failure_taxonomy_counts: dict[str, int] | None = None,
    ) -> ModuleReport:
        """Assemble a standardized ``ModuleReport`` using shared count and status logic."""
        passed, warned, failed, total = summarize_check_counts(checks)
        bounded_score = clamp_unit(score)
        status = derive_status(
            bounded_score,
            failed,
            warned,
            pass_threshold=pass_threshold,
            warn_threshold=warn_threshold,
        )
        return ModuleReport(
            module=self.module_name,
            display_name=self.display_name,
            generated_at=utc_now_iso(timestamp),
            execution_mode=execution_mode,
            status=status,
            score=bounded_score,
            passed_checks=passed,
            warned_checks=warned,
            failed_checks=failed,
            total_checks=total,
            fixture_source=fixture_source,
            synthetic_data_used=metadata.synthetic_fixture,
            fixture_notice=metadata.fixture_notice,
            summary_metrics=summary_metrics,
            failure_taxonomy_counts=(
                failure_taxonomy_counts
                if failure_taxonomy_counts is not None
                else count_failure_codes(checks)
            ),
            notes=notes,
            checks=checks,
            details=details,
        )
