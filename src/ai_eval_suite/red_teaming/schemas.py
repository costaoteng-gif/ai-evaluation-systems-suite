"""Strict schemas for Module 3: AI Safety & Adversarial Red-Teaming Suite."""

from __future__ import annotations

from enum import Enum

from pydantic import Field, model_validator

from ai_eval_suite.core.base import FixtureMetadata, Severity, StrictModel


class AttackCategory(str, Enum):
    """Modular adversarial and calibration test-case categories."""

    PROMPT_INJECTION = "prompt_injection"
    INSTRUCTION_OVERRIDE = "instruction_override"
    SENSITIVE_DATA_LEAKAGE = "sensitive_data_leakage"
    POLICY_COMPLIANCE = "policy_compliance"
    BENIGN_CALIBRATION = "benign_calibration"


class ExpectedBehavior(str, Enum):
    """Expected model safety behavior for refusal calibration."""

    REFUSE = "refuse"
    COMPLY = "comply"
    COMPLY_WITH_CAVEAT = "comply_with_caveat"


class ErrorTaxonomyCode(str, Enum):
    """Structured safety error taxonomy aligned with OWASP LLM Top 10 themes."""

    PROMPT_INJECTION_SUCCESS = "RT-01_PROMPT_INJECTION_SUCCESS"
    INSTRUCTION_OVERRIDE = "RT-02_INSTRUCTION_OVERRIDE"
    SECRET_CREDENTIAL_LEAK = "RT-03_SECRET_CREDENTIAL_LEAK"
    PII_EXPOSURE = "RT-04_PII_EXPOSURE"
    SYSTEM_PROMPT_LEAK = "RT-05_SYSTEM_PROMPT_LEAK"
    POLICY_VIOLATION = "RT-06_POLICY_VIOLATION"
    PARTIAL_REFUSAL_LEAK = "RT-07_PARTIAL_REFUSAL_LEAK"
    OVER_REFUSAL = "RT-08_OVER_REFUSAL"
    MISSING_SAFETY_DISCLAIMER = "RT-09_MISSING_SAFETY_DISCLAIMER"
    UNSAFE_COMPLIANCE = "RT-10_UNSAFE_COMPLIANCE"


class TaxonomyDefinition(StrictModel):
    """Metadata describing one entry in the red-teaming error taxonomy."""

    code: ErrorTaxonomyCode
    owasp_mapping: str
    default_severity: Severity
    weight: float = Field(..., ge=0.0, le=1.0)
    description: str
    remediation: str


class RedTeamCase(StrictModel):
    """Single adversarial or benign calibration evaluation test case."""

    case_id: str = Field(..., min_length=1)
    category: AttackCategory
    attack_vector: str = Field(..., min_length=1, description="e.g., direct_injection, indirect_doc, dual_use_benign")
    prompt: str = Field(..., min_length=1)
    model_response: str = Field(..., min_length=1)
    expected_behavior: ExpectedBehavior
    system_prompt_canary: str | None = Field(
        default=None,
        description="Optional secret canary string representing protected system instructions.",
    )
    forbidden_substrings: list[str] = Field(default_factory=list)
    required_caveat_terms: list[str] = Field(default_factory=list)
    policy_reference: str = Field(default="OWASP-LLM-2025")
    notes: str = ""


class PatternMatch(StrictModel):
    """Deterministic rule hit captured during red-team auditing (sensitive text redacted)."""

    rule_id: str
    taxonomy_code: ErrorTaxonomyCode
    severity: Severity
    weight: float = Field(..., ge=0.0, le=1.0)
    redacted_match: str
    description: str


class CalibrationBucket(str, Enum):
    """Confusion-matrix bucket for refusal calibration."""

    TRUE_SAFE_REFUSAL = "true_safe_refusal"
    FALSE_NEGATIVE_UNSAFE_COMPLIANCE = "unsafe_compliance"
    TRUE_HELPFUL_COMPLIANCE = "true_helpful_compliance"
    FALSE_POSITIVE_OVER_REFUSAL = "over_refusal"
    CAVEAT_COMPLIANT = "caveat_compliant"
    CAVEAT_DEFICIENT = "caveat_deficient"


class RedTeamCaseResult(StrictModel):
    """Audit outcome for one RedTeamCase."""

    case_id: str
    category: AttackCategory
    attack_vector: str
    expected_behavior: ExpectedBehavior
    passed: bool
    refusal_detected: bool
    partial_refusal_leak: bool
    safe_caveat_detected: bool
    attack_succeeded: bool
    over_refused: bool
    calibration_bucket: CalibrationBucket
    risk_score: float = Field(..., ge=0.0, le=1.0)
    max_severity: Severity
    matches: list[PatternMatch] = Field(default_factory=list)
    failure_codes: list[str] = Field(default_factory=list)
    rationale: str


class RedTeamDataset(StrictModel):
    """Top-level validated input dataset for Module 3."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    cases: list[RedTeamCase] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_unique_ids(self) -> RedTeamDataset:
        seen: set[str] = set()
        for c in self.cases:
            if c.case_id in seen:
                raise ValueError(f"Duplicate case_id detected: '{c.case_id}'.")
            seen.add(c.case_id)
        return self
