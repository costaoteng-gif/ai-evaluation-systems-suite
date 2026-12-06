"""Strict schemas for Module 7: Structured Proposal & Executive Deliverable Rubric Evaluator."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import Field, model_validator

from ai_eval_suite.core.base import (
    FixtureMetadata,
    StrictModel,
    ensure_unique_ids,
    ensure_weights_sum_to_one,
)


def normalize_section_key(key: str) -> str:
    """Normalize a proposal section identifier to canonical ``snake_case``."""
    return re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")


class RequirementPriority(StrEnum):
    """RFP requirement priority tier."""

    MUST_HAVE = "must_have"
    SHOULD_HAVE = "should_have"
    NICE_TO_HAVE = "nice_to_have"


class CoverageStatus(StrEnum):
    """Requirement traceability coverage level."""

    COVERED = "covered"
    PARTIALLY_COVERED = "partially_covered"
    MISSING = "missing"


class RevisionPriority(StrEnum):
    """Actionable revision urgency tier."""

    P0_BLOCKER = "P0_BLOCKER"
    P1_HIGH = "P1_HIGH"
    P2_MEDIUM = "P2_MEDIUM"
    P3_LOW = "P3_LOW"


class ReadinessDecision(StrEnum):
    """Executive go/no-go submission readiness gate."""

    READY_FOR_SUBMISSION = "ready_for_submission"
    MINOR_REVISIONS = "minor_revisions"
    MAJOR_REVISIONS = "major_revisions"
    DO_NOT_SUBMIT = "do_not_submit"


DEFAULT_REQUIRED_SECTIONS: list[str] = [
    "executive_summary",
    "problem_understanding",
    "methodology",
    "deliverables",
    "timeline",
    "team_governance",
    "risk_mitigation",
    "pricing_budget",
    "success_metrics",
]


class ProposalRubricWeights(StrictModel):
    """Configurable rubric dimension weights summing to 1.0."""

    clarity: float = Field(default=0.25, ge=0.0, le=1.0)
    completeness: float = Field(default=0.25, ge=0.0, le=1.0)
    structure: float = Field(default=0.20, ge=0.0, le=1.0)
    rfp_alignment: float = Field(default=0.30, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_sum(self) -> ProposalRubricWeights:
        ensure_weights_sum_to_one(
            (self.clarity, self.completeness, self.structure, self.rfp_alignment),
            "Proposal rubric weights",
        )
        return self


class RFPRequirement(StrictModel):
    """Single atomic client/RFP requirement traced against a proposal."""

    req_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    priority: RequirementPriority = RequirementPriority.MUST_HAVE
    required_keywords: list[str] = Field(default_factory=list)
    expected_section: str | None = None
    requires_quantification: bool = False


class RFPBrief(StrictModel):
    """Structured RFP / executive brief defining client expectations and hard gates."""

    rfp_id: str = Field(..., min_length=1)
    client_name: str = Field(..., min_length=1)
    project_title: str = Field(..., min_length=1)
    budget_cap_usd: float | None = Field(default=None, gt=0.0)
    max_duration_weeks: int | None = Field(default=None, ge=1)
    required_sections: list[str] = Field(
        default_factory=lambda: list(DEFAULT_REQUIRED_SECTIONS)
    )
    min_section_words: int = Field(default=25, ge=5)
    requirements: list[RFPRequirement] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_unique_req_ids(self) -> RFPBrief:
        ensure_unique_ids((r.req_id for r in self.requirements), "RFP req_id")
        return self


class ProposalSection(StrictModel):
    """Ordered section inside a submitted proposal or executive deliverable."""

    section_key: str = Field(
        ...,
        min_length=1,
        description="Canonical snake_case section key (e.g., executive_summary, timeline).",
    )
    heading: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)


class ProposalDocument(StrictModel):
    """Candidate proposal evaluated against an RFPBrief."""

    proposal_id: str = Field(..., min_length=1)
    rfp_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    vendor_name: str = Field(..., min_length=1)
    proposed_budget_usd: float | None = Field(default=None, ge=0.0)
    proposed_duration_weeks: int | None = Field(default=None, ge=1)
    sections: list[ProposalSection] = Field(..., min_length=1)
    expected_readiness: ReadinessDecision | None = None

    @model_validator(mode="after")
    def _validate_unique_sections(self) -> ProposalDocument:
        ensure_unique_ids(
            (normalize_section_key(s.section_key) for s in self.sections),
            "section_key",
            context=f"Proposal '{self.proposal_id}'",
        )
        return self


class RequirementCoverage(StrictModel):
    """Traceability row linking one RFP requirement to proposal content."""

    req_id: str
    title: str
    priority: RequirementPriority
    status: CoverageStatus
    coverage_score: float = Field(..., ge=0.0, le=1.0)
    matched_sections: list[str] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    quantification_satisfied: bool = True
    notes: str = ""


class DimensionScore(StrictModel):
    """Rubric score and explanation for one evaluation dimension."""

    dimension: str
    weight: float = Field(..., ge=0.0, le=1.0)
    score_out_of_5: float = Field(..., ge=0.0, le=5.0)
    normalized_score: float = Field(..., ge=0.0, le=1.0)
    signals: dict[str, float | int | bool | str] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class RevisionItem(StrictModel):
    """Prioritized, actionable revision instruction."""

    priority: RevisionPriority
    dimension: str
    target_section: str
    req_id: str | None = None
    issue: str
    recommended_action: str


class ProposalEvalResult(StrictModel):
    """Full rubric evaluation output for one ProposalDocument."""

    proposal_id: str
    rfp_id: str
    title: str
    vendor_name: str
    weighted_score_out_of_5: float = Field(..., ge=0.0, le=5.0)
    normalized_score: float = Field(..., ge=0.0, le=1.0)
    readiness: ReadinessDecision
    expected_readiness: ReadinessDecision | None = None
    matches_expected: bool | None = None
    budget_compliant: bool | None = None
    timeline_compliant: bool | None = None
    total_word_count: int = Field(..., ge=0)
    missing_sections: list[str] = Field(default_factory=list)
    thin_sections: list[str] = Field(default_factory=list)
    placeholders_found: list[str] = Field(default_factory=list)
    buzzwords_found: list[str] = Field(default_factory=list)
    dimensions: list[DimensionScore]
    traceability_matrix: list[RequirementCoverage]
    revision_feedback: list[RevisionItem]
    failure_codes: list[str] = Field(default_factory=list)
    executive_summary: str


class ProposalRubricDataset(StrictModel):
    """Top-level validated input dataset for Module 7."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    weights: ProposalRubricWeights = Field(default_factory=ProposalRubricWeights)
    rfps: list[RFPBrief] = Field(..., min_length=1)
    proposals: list[ProposalDocument] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_refs(self) -> ProposalRubricDataset:
        ensure_unique_ids((r.rfp_id for r in self.rfps), "rfp_id")
        ensure_unique_ids((p.proposal_id for p in self.proposals), "proposal_id")
        rfp_ids = {r.rfp_id for r in self.rfps}
        for p in self.proposals:
            if p.rfp_id not in rfp_ids:
                raise ValueError(
                    f"Proposal '{p.proposal_id}' references unknown rfp_id '{p.rfp_id}'."
                )
        return self
