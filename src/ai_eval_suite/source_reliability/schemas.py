"""Strict schemas for Module 5: Cross-Domain & Source Reliability Evaluation Framework."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field, model_validator

from ai_eval_suite.core.base import FixtureMetadata, StrictModel, ensure_unique_ids


class KnowledgeDomain(StrEnum):
    """Four primary cross-domain evaluation verticals."""

    SCIENCE = "science"
    ECONOMICS = "economics"
    BUSINESS = "business"
    TECHNOLOGY = "technology"


class SourceTier(StrEnum):
    """Five-tier source credibility taxonomy (Tier 1 highest, Tier 5 lowest)."""

    TIER_1_AUTHORITATIVE = "tier_1"
    TIER_2_REPUTABLE_RESEARCH = "tier_2"
    TIER_3_SECONDARY_TRADE = "tier_3"
    TIER_4_LOW_RIGOR = "tier_4"
    TIER_5_UNRELIABLE = "tier_5"


class SourceType(StrEnum):
    """Controlled vocabulary describing publication / document genre."""

    PEER_REVIEWED_JOURNAL = "peer_reviewed_journal"
    OFFICIAL_STATISTICS_AGENCY = "official_statistics_agency"
    REGULATORY_FILING = "regulatory_filing"
    TECHNICAL_STANDARD = "technical_standard"
    PREPRINT_WORKING_PAPER = "preprint_working_paper"
    RESEARCH_INSTITUTE = "research_institute"
    OFFICIAL_DOCUMENTATION = "official_documentation"
    WIRE_SERVICE_NEWS = "wire_service_news"
    TRADE_PUBLICATION = "trade_publication"
    CORPORATE_PRESS_RELEASE = "corporate_press_release"
    ANALYST_COMMENTARY = "analyst_commentary"
    VENDOR_MARKETING = "vendor_marketing"
    OPINION_BLOG = "opinion_blog"
    COMMUNITY_FORUM = "community_forum"
    ANONYMOUS_SOCIAL = "anonymous_social"
    UNVERIFIABLE = "unverifiable"


class SourceStance(StrEnum):
    """Relationship between a cited source's excerpt and the claim under audit."""

    DIRECT_SUPPORT = "direct_support"
    INDIRECT_SUPPORT = "indirect_support"
    CONTRADICTS = "contradicts"
    NEUTRAL = "neutral"


class EpistemicStatus(StrEnum):
    """Epistemic classification distinguishing verified evidence from inference or unverified claims."""

    VERIFIED_EVIDENCE = "verified_evidence"
    CORROBORATED_INFERENCE = "corroborated_inference"
    SINGLE_SOURCE_INFERENCE = "single_source_inference"
    UNVERIFIED_CLAIM = "unverified_claim"
    CONTRADICTED_CLAIM = "contradicted_claim"


class StatedCertainty(StrEnum):
    """How strongly the claim text presents itself."""

    DEFINITIVE = "definitive"
    HEDGED = "hedged"
    SPECULATIVE = "speculative"


class SourceRecord(StrictModel):
    """Metadata and excerpt for a single source cited in support of (or against) a claim."""

    source_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    publisher: str = Field(..., min_length=1)
    source_type: SourceType
    publication_year: int = Field(..., ge=1900, le=2100)
    is_primary: bool = True
    peer_reviewed: bool = False
    has_transparent_methodology: bool = True
    has_conflict_of_interest: bool = False
    is_retracted: bool = False
    has_verifiable_identifier: bool = Field(
        default=True,
        description="Whether a persistent identifier (DOI, SEC accession, RFC, ISSN) is present.",
    )
    stance: SourceStance = SourceStance.DIRECT_SUPPORT
    excerpt: str = Field(..., min_length=1)


class DomainClaim(StrictModel):
    """Single cross-domain claim audited against its attached sources."""

    claim_id: str = Field(..., min_length=1)
    domain: KnowledgeDomain
    claim_text: str = Field(..., min_length=1)
    stated_certainty: StatedCertainty | None = Field(
        default=None,
        description="Optional explicit certainty label; inferred lexically from claim_text when omitted.",
    )
    sources: list[SourceRecord] = Field(default_factory=list)
    expected_epistemic_status: EpistemicStatus | None = None

    @model_validator(mode="after")
    def _validate_unique_sources(self) -> DomainClaim:
        ensure_unique_ids(
            (s.source_id for s in self.sources),
            "source_id",
            context=f"Claim '{self.claim_id}'",
        )
        return self


class DomainRubricProfile(StrictModel):
    """Domain-specific credibility adjustments and staleness tolerances."""

    max_fresh_age_years: int = Field(..., ge=1, le=50)
    staleness_penalty_per_year: float = Field(default=0.025, ge=0.0, le=0.25)
    max_staleness_penalty: float = Field(default=0.20, ge=0.0, le=0.50)
    peer_review_bonus: float = Field(default=0.06, ge=0.0, le=0.25)
    conflict_of_interest_penalty: float = Field(default=0.18, ge=0.0, le=0.60)
    secondary_source_penalty: float = Field(default=0.06, ge=0.0, le=0.30)


class CredibilityRubricConfig(StrictModel):
    """Configurable multi-tier source-credibility rubric."""

    reference_year: int = Field(
        default=2026,
        ge=2000,
        le=2100,
        description="Fixed reference year ensuring deterministic recency calculations.",
    )
    base_type_scores: dict[SourceType, float] = Field(
        default_factory=lambda: {
            SourceType.PEER_REVIEWED_JOURNAL: 0.94,
            SourceType.OFFICIAL_STATISTICS_AGENCY: 0.95,
            SourceType.REGULATORY_FILING: 0.92,
            SourceType.TECHNICAL_STANDARD: 0.91,
            SourceType.RESEARCH_INSTITUTE: 0.82,
            SourceType.PREPRINT_WORKING_PAPER: 0.78,
            SourceType.OFFICIAL_DOCUMENTATION: 0.80,
            SourceType.WIRE_SERVICE_NEWS: 0.74,
            SourceType.TRADE_PUBLICATION: 0.62,
            SourceType.ANALYST_COMMENTARY: 0.58,
            SourceType.CORPORATE_PRESS_RELEASE: 0.54,
            SourceType.VENDOR_MARKETING: 0.36,
            SourceType.OPINION_BLOG: 0.34,
            SourceType.COMMUNITY_FORUM: 0.28,
            SourceType.ANONYMOUS_SOCIAL: 0.14,
            SourceType.UNVERIFIABLE: 0.08,
        }
    )
    tier_cutoffs: dict[str, float] = Field(
        default_factory=lambda: {
            "tier_1": 0.88,
            "tier_2": 0.72,
            "tier_3": 0.50,
            "tier_4": 0.25,
        }
    )
    domain_profiles: dict[KnowledgeDomain, DomainRubricProfile] = Field(
        default_factory=lambda: {
            KnowledgeDomain.SCIENCE: DomainRubricProfile(
                max_fresh_age_years=6,
                staleness_penalty_per_year=0.02,
                peer_review_bonus=0.08,
                conflict_of_interest_penalty=0.20,
                secondary_source_penalty=0.08,
            ),
            KnowledgeDomain.ECONOMICS: DomainRubricProfile(
                max_fresh_age_years=4,
                staleness_penalty_per_year=0.03,
                peer_review_bonus=0.05,
                conflict_of_interest_penalty=0.16,
                secondary_source_penalty=0.07,
            ),
            KnowledgeDomain.BUSINESS: DomainRubricProfile(
                max_fresh_age_years=3,
                staleness_penalty_per_year=0.035,
                peer_review_bonus=0.03,
                conflict_of_interest_penalty=0.22,
                secondary_source_penalty=0.06,
            ),
            KnowledgeDomain.TECHNOLOGY: DomainRubricProfile(
                max_fresh_age_years=2,
                staleness_penalty_per_year=0.045,
                max_staleness_penalty=0.25,
                peer_review_bonus=0.04,
                conflict_of_interest_penalty=0.18,
                secondary_source_penalty=0.05,
            ),
        }
    )
    min_excerpt_overlap_for_direct: float = Field(default=0.25, ge=0.0, le=1.0)
    verified_credibility_threshold: float = Field(default=0.72, ge=0.0, le=1.0)
    credible_source_threshold: float = Field(default=0.50, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_rubric(self) -> CredibilityRubricConfig:
        if self.credible_source_threshold > self.verified_credibility_threshold:
            raise ValueError(
                "credible_source_threshold cannot exceed verified_credibility_threshold."
            )
        t1 = self.tier_cutoffs.get("tier_1", 0.88)
        t2 = self.tier_cutoffs.get("tier_2", 0.72)
        t3 = self.tier_cutoffs.get("tier_3", 0.50)
        t4 = self.tier_cutoffs.get("tier_4", 0.25)
        if not (1.0 >= t1 >= t2 >= t3 >= t4 >= 0.0):
            raise ValueError(
                "tier_cutoffs must be monotonically non-increasing within [0.0, 1.0] "
                "(tier_1 >= tier_2 >= tier_3 >= tier_4)."
            )
        for src_type, score in self.base_type_scores.items():
            if not (0.0 <= score <= 1.0):
                raise ValueError(
                    f"base_type_scores['{src_type.value}'] must be within [0.0, 1.0], got {score}."
                )
        return self


class SourceScoreDetail(StrictModel):
    """Per-source credibility score breakdown."""

    source_id: str
    publisher: str
    source_type: SourceType
    tier: SourceTier
    stance: SourceStance
    base_score: float = Field(..., ge=0.0, le=1.0)
    adjustments: dict[str, float] = Field(default_factory=dict)
    final_credibility: float = Field(..., ge=0.0, le=1.0)
    excerpt_overlap: float = Field(..., ge=0.0, le=1.0)
    is_stale: bool
    is_retracted: bool
    flags: list[str] = Field(default_factory=list)


class ClaimAssessment(StrictModel):
    """Cross-domain reliability and epistemic assessment for a single claim."""

    claim_id: str
    domain: KnowledgeDomain
    epistemic_status: EpistemicStatus
    expected_epistemic_status: EpistemicStatus | None = None
    matches_expected: bool | None = None
    inferred_certainty: StatedCertainty
    overclaiming_detected: bool
    reliability_score: float = Field(..., ge=0.0, le=1.0)
    primary_source_ratio: float = Field(..., ge=0.0, le=1.0)
    highest_supporting_tier: SourceTier | None = None
    independent_credible_supporters: int = Field(..., ge=0)
    contradicting_credible_sources: int = Field(..., ge=0)
    source_scores: list[SourceScoreDetail] = Field(default_factory=list)
    failure_codes: list[str] = Field(default_factory=list)
    rationale: str


class SourceReliabilityDataset(StrictModel):
    """Top-level validated input dataset for Module 5."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    rubric: CredibilityRubricConfig = Field(default_factory=CredibilityRubricConfig)
    claims: list[DomainClaim] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_unique_ids(self) -> SourceReliabilityDataset:
        ensure_unique_ids((c.claim_id for c in self.claims), "claim_id")
        return self
