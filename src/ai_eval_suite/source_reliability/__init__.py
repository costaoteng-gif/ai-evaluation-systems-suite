"""Module 5: Cross-Domain & Source Reliability Evaluation Framework."""

from ai_eval_suite.source_reliability.evaluator import (
    SourceReliabilityEvaluator,
    assign_source_tier,
    infer_stated_certainty,
)
from ai_eval_suite.source_reliability.schemas import (
    ClaimAssessment,
    CredibilityRubricConfig,
    DomainClaim,
    DomainRubricProfile,
    EpistemicStatus,
    KnowledgeDomain,
    SourceRecord,
    SourceReliabilityDataset,
    SourceScoreDetail,
    SourceStance,
    SourceTier,
    SourceType,
    StatedCertainty,
)

__all__ = [
    "ClaimAssessment",
    "CredibilityRubricConfig",
    "DomainClaim",
    "DomainRubricProfile",
    "EpistemicStatus",
    "KnowledgeDomain",
    "SourceRecord",
    "SourceReliabilityDataset",
    "SourceReliabilityEvaluator",
    "SourceScoreDetail",
    "SourceStance",
    "SourceTier",
    "SourceType",
    "StatedCertainty",
    "assign_source_tier",
    "infer_stated_certainty",
]
