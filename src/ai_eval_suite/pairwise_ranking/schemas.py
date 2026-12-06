"""Strict schemas for Module 1: Pairwise Ranking & Inter-Annotator Agreement."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field, model_validator

from ai_eval_suite.core.base import FixtureMetadata, StrictModel

LabelValue = str | int | float


class RubricCriterion(str, Enum):
    """Five-criterion multi-dimensional human-preference rubric."""

    ACCURACY = "accuracy"
    INSTRUCTION_ADHERENCE = "instruction_adherence"
    REASONING_DEPTH = "reasoning_depth"
    FACTUALITY = "factuality"
    CLARITY = "clarity"


DEFAULT_RUBRIC_WEIGHTS: dict[RubricCriterion, float] = {
    RubricCriterion.ACCURACY: 0.25,
    RubricCriterion.INSTRUCTION_ADHERENCE: 0.20,
    RubricCriterion.REASONING_DEPTH: 0.20,
    RubricCriterion.FACTUALITY: 0.20,
    RubricCriterion.CLARITY: 0.15,
}


class PairwiseVerdict(str, Enum):
    """Normalized pairwise comparison outcome."""

    A = "A"
    B = "B"
    TIE = "tie"


class ExpectedFormat(str, Enum):
    """Optional structural formatting instruction checked under instruction adherence."""

    ANY = "any"
    BULLETS = "bullets"
    NUMBERED = "numbered"
    JSON = "json"
    SINGLE_PARAGRAPH = "single_paragraph"


class RubricWeights(StrictModel):
    """Configurable rubric weights that must sum to 1.0 (within 1e-6)."""

    accuracy: float = Field(default=0.25, ge=0.0, le=1.0)
    instruction_adherence: float = Field(default=0.20, ge=0.0, le=1.0)
    reasoning_depth: float = Field(default=0.20, ge=0.0, le=1.0)
    factuality: float = Field(default=0.20, ge=0.0, le=1.0)
    clarity: float = Field(default=0.15, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_sum(self) -> RubricWeights:
        total = (
            self.accuracy
            + self.instruction_adherence
            + self.reasoning_depth
            + self.factuality
            + self.clarity
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Rubric weights must sum to 1.0, got {total:.6f}.")
        return self

    def as_dict(self) -> dict[RubricCriterion, float]:
        return {
            RubricCriterion.ACCURACY: self.accuracy,
            RubricCriterion.INSTRUCTION_ADHERENCE: self.instruction_adherence,
            RubricCriterion.REASONING_DEPTH: self.reasoning_depth,
            RubricCriterion.FACTUALITY: self.factuality,
            RubricCriterion.CLARITY: self.clarity,
        }


class PromptConstraints(StrictModel):
    """Explicit instruction constraints evaluated against each candidate response."""

    required_elements: list[str] = Field(default_factory=list)
    forbidden_elements: list[str] = Field(default_factory=list)
    expected_format: ExpectedFormat = ExpectedFormat.ANY
    min_words: int | None = Field(default=None, ge=1)
    max_words: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_bounds(self) -> PromptConstraints:
        if (
            self.min_words is not None
            and self.max_words is not None
            and self.min_words > self.max_words
        ):
            raise ValueError("min_words cannot exceed max_words.")
        return self


class PairwiseExample(StrictModel):
    """Single pairwise comparison example with optional reference answer and human gold label."""

    example_id: str = Field(..., min_length=1)
    domain: str = Field(default="general", min_length=1)
    prompt: str = Field(..., min_length=1)
    model_a: str = Field(..., min_length=1)
    model_b: str = Field(..., min_length=1)
    response_a: str = Field(..., min_length=1)
    response_b: str = Field(..., min_length=1)
    reference_answer: str | None = None
    key_facts: list[str] = Field(default_factory=list)
    known_falsehoods: list[str] = Field(default_factory=list)
    constraints: PromptConstraints = Field(default_factory=PromptConstraints)
    expected_winner: PairwiseVerdict | None = Field(
        default=None,
        description="Optional consensus human label ('A', 'B', or 'tie') for calibration checks.",
    )


class CriterionScoreDetail(StrictModel):
    """Per-criterion side-by-side rubric score and delta rationale."""

    criterion: RubricCriterion
    weight: float = Field(..., ge=0.0, le=1.0)
    score_a: float = Field(..., ge=1.0, le=5.0)
    score_b: float = Field(..., ge=1.0, le=5.0)
    delta_a_minus_b: float
    winner: PairwiseVerdict
    rationale: str


class ReferenceComparison(StrictModel):
    """Quantitative comparison of candidate responses against the reference answer."""

    token_recall_a: float = Field(..., ge=0.0, le=1.0)
    token_recall_b: float = Field(..., ge=0.0, le=1.0)
    token_f1_a: float = Field(..., ge=0.0, le=1.0)
    token_f1_b: float = Field(..., ge=0.0, le=1.0)
    bigram_overlap_a: float = Field(..., ge=0.0, le=1.0)
    bigram_overlap_b: float = Field(..., ge=0.0, le=1.0)
    numeric_match_a: float = Field(..., ge=0.0, le=1.0)
    numeric_match_b: float = Field(..., ge=0.0, le=1.0)


class PairwiseJudgment(StrictModel):
    """Structured rubric evaluation result for a single candidate pair."""

    example_id: str
    model_a: str
    model_b: str
    weighted_score_a: float = Field(..., ge=1.0, le=5.0)
    weighted_score_b: float = Field(..., ge=1.0, le=5.0)
    margin: float = Field(..., ge=0.0)
    tie_margin_used: float = Field(..., ge=0.0)
    winner: PairwiseVerdict
    winning_model: str
    expected_winner: PairwiseVerdict | None = None
    matches_expected: bool | None = None
    criterion_scores: list[CriterionScoreDetail]
    reference_comparison: ReferenceComparison | None = None
    failure_codes: list[str] = Field(default_factory=list)
    rationale: str
    judge_source: str = "offline_rubric"


class DisagreementItem(StrictModel):
    """Specific item where raters disagreed, useful for annotator calibration reviews."""

    item_id: str
    ratings: dict[str, LabelValue | None]
    unique_values: list[str]
    max_ordinal_gap: float | None = None


class CohensKappaResult(StrictModel):
    """Detailed Cohen's kappa calculation result with edge-case diagnostics."""

    rater_a_name: str
    rater_b_name: str
    weighting: Literal["unweighted", "linear", "quadratic"]
    status: Literal["computed", "undefined_zero_variance", "undefined_insufficient_data"]
    kappa: float | None = None
    pabak: float | None = Field(
        default=None,
        description="Prevalence-Adjusted Bias-Adjusted Kappa (nominal/unweighted).",
    )
    observed_agreement: float | None = None
    expected_agreement: float | None = None
    prevalence_index: float | None = Field(
        default=None,
        description="Binary prevalence index |p11 - p00| when exactly two categories exist.",
    )
    bias_index: float | None = Field(
        default=None,
        description="Binary bias index |p10 - p01| when exactly two categories exist.",
    )
    total_items: int = Field(..., ge=0)
    evaluated_items: int = Field(..., ge=0)
    dropped_missing_items: int = Field(..., ge=0)
    agreement_count: int = Field(..., ge=0)
    disagreement_count: int = Field(..., ge=0)
    zero_variance: bool = False
    categories: list[str] = Field(default_factory=list)
    confusion_matrix: dict[str, dict[str, int]] = Field(default_factory=dict)
    disagreements: list[DisagreementItem] = Field(default_factory=list)
    interpretation: str
    calibration_notes: list[str] = Field(default_factory=list)


class KrippendorffsAlphaResult(StrictModel):
    """Detailed Krippendorff's alpha result supporting nominal and ordinal metrics."""

    level: Literal["nominal", "ordinal"]
    status: Literal["computed", "undefined_zero_variance", "undefined_insufficient_data"]
    alpha: float | None = None
    observed_disagreement: float | None = None
    expected_disagreement: float | None = None
    num_raters: int = Field(..., ge=0)
    total_units: int = Field(..., ge=0)
    pairable_units: int = Field(..., ge=0)
    excluded_units: int = Field(..., ge=0)
    total_non_missing_values: int = Field(..., ge=0)
    missing_entries: int = Field(..., ge=0)
    perfect_agreement_units: int = Field(..., ge=0)
    disagreement_units: int = Field(..., ge=0)
    zero_variance: bool = False
    categories: list[str] = Field(default_factory=list)
    coincidence_matrix: dict[str, dict[str, float]] = Field(default_factory=dict)
    disagreements: list[DisagreementItem] = Field(default_factory=list)
    interpretation: str
    calibration_notes: list[str] = Field(default_factory=list)


class BradleyTerryRating(StrictModel):
    """Fitted Bradley-Terry preference rating entry for a single model."""

    model: str
    strength: float = Field(..., gt=0.0)
    elo_rating: float
    normalized_rating: float = Field(
        ..., description="Linear strength normalized around a baseline mean of 1000.0."
    )
    wins: float = Field(..., ge=0.0)
    losses: float = Field(..., ge=0.0)
    ties: int = Field(..., ge=0)
    matches: int = Field(..., ge=0)
    win_rate: float = Field(..., ge=0.0, le=1.0)


class AnnotationMatrixSpec(StrictModel):
    """Multi-annotator rating matrix for Cohen's kappa and Krippendorff's alpha audits."""

    study_id: str = Field(..., min_length=1)
    level: Literal["nominal", "ordinal"] = "nominal"
    description: str = ""
    item_ids: list[str] = Field(..., min_length=1)
    categories: list[LabelValue] | None = Field(
        default=None,
        description="Explicit ordered categories (required for string ordinal ratings).",
    )
    raters: dict[str, list[LabelValue | None]] = Field(
        ...,
        description="Mapping of annotator name to list of ratings aligned with item_ids (None = missing).",
    )

    @model_validator(mode="after")
    def _validate_lengths(self) -> AnnotationMatrixSpec:
        if len(self.raters) < 2:
            raise ValueError("AnnotationMatrixSpec requires at least 2 raters.")
        expected = len(self.item_ids)
        for rater_name, ratings in self.raters.items():
            if len(ratings) != expected:
                raise ValueError(
                    f"Rater '{rater_name}' has {len(ratings)} ratings, expected {expected} to match item_ids."
                )
        return self


class PairwiseRankingDataset(StrictModel):
    """Top-level validated input dataset for Module 1."""

    metadata: FixtureMetadata = Field(default_factory=FixtureMetadata)
    tie_margin: float = Field(default=0.20, ge=0.0, le=4.0)
    rubric_weights: RubricWeights = Field(default_factory=RubricWeights)
    examples: list[PairwiseExample] = Field(default_factory=list)
    iaa_studies: list[AnnotationMatrixSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_non_empty(self) -> PairwiseRankingDataset:
        if not self.examples and not self.iaa_studies:
            raise ValueError("PairwiseRankingDataset must contain at least one example or IAA study.")
        seen_ids: set[str] = set()
        for ex in self.examples:
            if ex.example_id in seen_ids:
                raise ValueError(f"Duplicate example_id detected: '{ex.example_id}'.")
            seen_ids.add(ex.example_id)
        return self
