"""Strict schemas for Module 2: RAG Groundedness & Evidence Verification Suite."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from ai_eval_suite.core.base import FixtureMetadata, StrictModel, ensure_unique_ids


class ClaimVerificationStatus(StrEnum):
    """Claim-level verification outcome against retrieved context."""

    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"
    NON_FACTUAL = "non_factual"


class DocumentChunk(StrictModel):
    """Single retrieved context chunk referenced by a RAG case."""

    chunk_id: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    text: str = Field(..., min_length=1)
    gold_relevant: bool | None = Field(
        default=None,
        description="Optional gold relevance label for retrieval precision auditing.",
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class RAGCase(StrictModel):
    """Single context-grounded QA example submitted for RAG verification."""

    case_id: str = Field(..., min_length=1)
    query: str = Field(..., min_length=1)
    retrieved_chunks: list[DocumentChunk] = Field(..., min_length=1)
    response: str = Field(..., min_length=1)
    expected_answer: str | None = None
    require_citations: bool = True
    expected_grounded: bool | None = Field(
        default=None,
        description="Optional gold groundedness expectation for calibration auditing.",
    )
    expected_cited_chunks: list[str] = Field(default_factory=list)
    required_key_terms: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_chunk_ids(self) -> RAGCase:
        ensure_unique_ids(
            (chunk.chunk_id for chunk in self.retrieved_chunks),
            "chunk_id",
            context=f"Case '{self.case_id}'",
        )
        return self


class ChunkRelevanceScore(StrictModel):
    """Per-chunk retrieval relevance measurement against the query."""

    chunk_id: str
    source: str
    relevance_score: float = Field(..., ge=0.0, le=1.0)
    is_relevant: bool
    gold_relevant: bool | None = None


class SupportingSpan(StrictModel):
    """Exact character-offset evidence span inside a retrieved chunk."""

    chunk_id: str
    start_char: int = Field(..., ge=0)
    end_char: int = Field(..., ge=0)
    excerpt: str
    overlap_score: float = Field(..., ge=0.0, le=1.0)


class ClaimVerification(StrictModel):
    """Verification outcome and evidence trace for a single extracted claim."""

    claim_id: str
    text: str
    status: ClaimVerificationStatus
    support_score: float = Field(..., ge=0.0, le=1.0)
    cited_chunk_ids: list[str] = Field(default_factory=list)
    best_span: SupportingSpan | None = None
    numeric_mismatches: list[str] = Field(default_factory=list)
    negation_conflict: bool = False
    ungrounded_entities: list[str] = Field(default_factory=list)
    citation_valid: bool = True
    failure_codes: list[str] = Field(default_factory=list)
    rationale: str


class QuoteAudit(StrictModel):
    """Verification status of a verbatim quoted span inside the model response."""

    quote: str
    found_in_chunk_id: str | None = None
    exact_match: bool


class CitationAudit(StrictModel):
    """Audit summary of inline citations and quoted excerpts."""

    cited_ids: list[str] = Field(default_factory=list)
    valid_cited_ids: list[str] = Field(default_factory=list)
    phantom_cited_ids: list[str] = Field(default_factory=list)
    misattributed_citations: list[str] = Field(default_factory=list)
    missing_expected_citations: list[str] = Field(default_factory=list)
    citation_precision: float = Field(..., ge=0.0, le=1.0)
    claim_citation_rate: float = Field(..., ge=0.0, le=1.0)
    quote_audits: list[QuoteAudit] = Field(default_factory=list)


class RAGCaseResult(StrictModel):
    """Complete deterministic audit output for one RAGCase."""

    case_id: str
    is_grounded: bool
    expected_grounded: bool | None = None
    matches_expected: bool | None = None
    groundedness_score: float = Field(..., ge=0.0, le=1.0)
    retrieval_relevance_score: float = Field(..., ge=0.0, le=1.0)
    retrieval_precision_at_k: float = Field(..., ge=0.0, le=1.0)
    context_coverage_score: float = Field(..., ge=0.0, le=1.0)
    citation_support_score: float = Field(..., ge=0.0, le=1.0)
    hallucination_rate: float = Field(..., ge=0.0, le=1.0)
    composite_score: float = Field(..., ge=0.0, le=1.0)
    schema_assertions_passed: bool
    assertion_failures: list[str] = Field(default_factory=list)
    chunk_relevance: list[ChunkRelevanceScore] = Field(default_factory=list)
    claims: list[ClaimVerification] = Field(default_factory=list)
    claim_status_counts: dict[str, int] = Field(default_factory=dict)
    citation_audit: CitationAudit
    failure_codes: list[str] = Field(default_factory=list)


class RAGThresholds(StrictModel):
    """Configurable verification thresholds."""

    chunk_relevance_min: float = Field(default=0.22, ge=0.0, le=1.0)
    claim_supported_min: float = Field(default=0.58, ge=0.0, le=1.0)
    claim_partial_min: float = Field(default=0.35, ge=0.0, le=1.0)
    case_grounded_min: float = Field(default=0.72, ge=0.0, le=1.0)
    context_coverage_min: float = Field(default=0.40, ge=0.0, le=1.0)
    numeric_rel_tolerance: float = Field(default=0.015, ge=0.0, le=0.5)

    @model_validator(mode="after")
    def _validate_ordering(self) -> RAGThresholds:
        if self.claim_partial_min > self.claim_supported_min:
            raise ValueError("claim_partial_min cannot exceed claim_supported_min.")
        return self


class RAGVerificationDataset(StrictModel):
    """Top-level validated input dataset for Module 2."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    thresholds: RAGThresholds = Field(default_factory=RAGThresholds)
    cases: list[RAGCase] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_unique_case_ids(self) -> RAGVerificationDataset:
        ensure_unique_ids((case.case_id for case in self.cases), "case_id")
        return self
