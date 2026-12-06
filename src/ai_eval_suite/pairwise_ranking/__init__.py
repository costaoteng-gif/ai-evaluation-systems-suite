"""Module 1: LLM Human Preference & Pairwise Ranking Benchmark."""

from ai_eval_suite.pairwise_ranking.agreement import (
    compute_bradley_terry_ratings,
    compute_cohens_kappa,
    compute_krippendorffs_alpha,
    interpret_alpha,
    interpret_kappa,
)
from ai_eval_suite.pairwise_ranking.evaluator import PairwiseRankingEvaluator
from ai_eval_suite.pairwise_ranking.schemas import (
    DEFAULT_RUBRIC_WEIGHTS,
    AnnotationMatrixSpec,
    BradleyTerryRating,
    CohensKappaResult,
    CriterionScoreDetail,
    DisagreementItem,
    ExpectedFormat,
    KrippendorffsAlphaResult,
    PairwiseExample,
    PairwiseJudgment,
    PairwiseRankingDataset,
    PairwiseVerdict,
    PromptConstraints,
    ReferenceComparison,
    RubricCriterion,
    RubricWeights,
)

__all__ = [
    "DEFAULT_RUBRIC_WEIGHTS",
    "AnnotationMatrixSpec",
    "BradleyTerryRating",
    "CohensKappaResult",
    "CriterionScoreDetail",
    "DisagreementItem",
    "ExpectedFormat",
    "KrippendorffsAlphaResult",
    "PairwiseExample",
    "PairwiseJudgment",
    "PairwiseRankingDataset",
    "PairwiseRankingEvaluator",
    "PairwiseVerdict",
    "PromptConstraints",
    "ReferenceComparison",
    "RubricCriterion",
    "RubricWeights",
    "compute_bradley_terry_ratings",
    "compute_cohens_kappa",
    "compute_krippendorffs_alpha",
    "interpret_alpha",
    "interpret_kappa",
]
