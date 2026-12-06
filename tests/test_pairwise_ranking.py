"""Tests for Module 1: Pairwise Ranking, Cohen's kappa, Krippendorff's alpha, & Bradley-Terry."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ai_eval_suite.core.adapters import PairwiseJudgeRequest, PairwiseJudgeResponse
from ai_eval_suite.pairwise_ranking import (
    AnnotationMatrixSpec,
    PairwiseExample,
    PairwiseRankingDataset,
    PairwiseRankingEvaluator,
    PairwiseVerdict,
    PromptConstraints,
    RubricWeights,
    compute_bradley_terry_ratings,
    compute_cohens_kappa,
    compute_krippendorffs_alpha,
)
from ai_eval_suite.registry import SuiteRunner


def test_cohens_kappa_perfect_chance_and_weighted() -> None:
    perfect = compute_cohens_kappa(["A", "B", "tie", "A", "B"], ["A", "B", "tie", "A", "B"])
    assert perfect.status == "computed"
    assert perfect.kappa == 1.0
    assert perfect.observed_agreement == 1.0
    assert perfect.disagreement_count == 0
    assert perfect.pabak == 1.0

    # Complete opposite binary labels -> kappa = -1.0
    opposite = compute_cohens_kappa([1, 0, 1, 0], [0, 1, 0, 1])
    assert opposite.kappa == -1.0
    assert "Poor" in opposite.interpretation

    # Known hand-calculated binary case: a=[1,1,1,0,0,0,1,0], b=[1,1,0,0,0,0,1,1]
    # Po = 6/8 = 0.75; p_a1 = 0.5, p_b1 = 0.5 -> Pe = 0.5 -> kappa = 0.5
    known = compute_cohens_kappa([1, 1, 1, 0, 0, 0, 1, 0], [1, 1, 0, 0, 0, 0, 1, 1])
    assert known.kappa == pytest.approx(0.5, abs=1e-4)
    assert known.prevalence_index == pytest.approx(0.0, abs=1e-4)
    assert known.bias_index == pytest.approx(0.0, abs=1e-4)

    # Linear vs quadratic weighted kappa on near-adjacent ordinal ratings
    ord_a = [1, 2, 3, 4, 5, 1, 2, 3, 4, 5]
    ord_b = [1, 2, 3, 4, 4, 2, 2, 3, 4, 5]
    unw = compute_cohens_kappa(ord_a, ord_b, weighting="unweighted")
    lin = compute_cohens_kappa(ord_a, ord_b, weighting="linear")
    quad = compute_cohens_kappa(ord_a, ord_b, weighting="quadratic")
    assert unw.kappa is not None and lin.kappa is not None and quad.kappa is not None
    assert quad.kappa > lin.kappa > unw.kappa


def test_cohens_kappa_edge_cases_missing_and_zero_variance() -> None:
    # Missing value filtering
    res = compute_cohens_kappa(
        ["A", None, "B", "A", "B", None],
        ["A", "B", "B", None, "A", None],
        item_ids=["i1", "i2", "i3", "i4", "i5", "i6"],
    )
    assert res.total_items == 6
    assert res.evaluated_items == 3
    assert res.dropped_missing_items == 3
    assert len(res.disagreements) == 1
    assert res.disagreements[0].item_id == "i5"

    # All missing -> undefined_insufficient_data
    empty = compute_cohens_kappa([None, "A"], ["B", None])
    assert empty.status == "undefined_insufficient_data"
    assert empty.kappa is None

    # Zero variance (constant identical labels)
    zv = compute_cohens_kappa(["A", "A", "A", "A"], ["A", "A", "A", "A"], categories=["A", "B"])
    assert zv.status == "undefined_zero_variance"
    assert zv.zero_variance is True
    assert zv.kappa is None
    assert zv.observed_agreement == 1.0
    assert zv.expected_agreement == 1.0
    assert any("Zero variance" in n for n in zv.calibration_notes)

    # Prevalence skew note triggers (kappa paradox)
    skew = compute_cohens_kappa(
        [1, 1, 1, 1, 1, 1, 1, 1, 1, 0],
        [1, 1, 1, 1, 1, 1, 1, 1, 0, 1],
    )
    assert skew.observed_agreement == 0.8
    assert skew.kappa is not None and skew.kappa < 0.0
    assert skew.pabak == pytest.approx(0.6, abs=1e-4)
    assert any("prevalence" in n.lower() for n in skew.calibration_notes)

    # Validation errors
    with pytest.raises(ValueError, match="equal length"):
        compute_cohens_kappa([1, 2], [1])
    with pytest.raises(ValueError, match="ordered 'categories'"):
        compute_cohens_kappa(["low", "high"], ["low", "mid"], weighting="linear")


def test_krippendorffs_alpha_textbook_2011_benchmark() -> None:
    """Verify exact coincidence-matrix outputs against Krippendorff (2011) canonical 12-unit dataset."""
    # From Klaus Krippendorff (2011), 'Computing Krippendorff's Alpha-Reliability', Section C:
    # 4 observers x 12 units with missing entries (unit 6 is a singleton -> excluded!).
    observers = {
        "obs_1": [1, 2, 3, 3, 2, 1, 4, 1, 2, None, None, None],
        "obs_2": [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, None, 3],
        "obs_3": [None, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, None],
        "obs_4": [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, None],
    }
    nom = compute_krippendorffs_alpha(observers, level="nominal")
    assert nom.status == "computed"
    assert nom.pairable_units == 11
    assert nom.excluded_units == 1
    assert nom.total_non_missing_values == 40
    # Published Krippendorff (2011) exact nominal alpha = 1 - (6/40)/(19/130) -> wait: exact is 0.7434!
    assert nom.alpha == pytest.approx(0.7434, abs=0.001)

    ord_res = compute_krippendorffs_alpha(observers, level="ordinal")
    assert ord_res.status == "computed"
    # Published Krippendorff (2011) exact ordinal alpha = 0.815!
    assert ord_res.alpha == pytest.approx(0.8153, abs=0.001)


def test_krippendorffs_alpha_edge_cases() -> None:
    # Zero variance
    zv = compute_krippendorffs_alpha(
        {"r1": [3, 3, None, 3], "r2": [3, 3, 3, 3], "r3": [3, None, 3, 3]},
        level="ordinal",
    )
    assert zv.status == "undefined_zero_variance"
    assert zv.zero_variance is True
    assert zv.alpha is None

    # All singleton units -> insufficient data
    singletons = compute_krippendorffs_alpha(
        {"r1": ["A", None, None], "r2": [None, "B", None], "r3": [None, None, "A"]},
        level="nominal",
    )
    assert singletons.status == "undefined_insufficient_data"
    assert singletons.alpha is None
    assert singletons.pairable_units == 0

    # Ordinal string ratings require explicit categories
    with pytest.raises(ValueError, match="ordered 'categories'"):
        compute_krippendorffs_alpha(
            {"r1": ["poor", "good"], "r2": ["poor", "fair"]},
            level="ordinal",
        )

    # With explicit ordered categories, ordinal alpha succeeds
    ok = compute_krippendorffs_alpha(
        {"r1": ["poor", "fair", "good", "good"], "r2": ["poor", "fair", "good", "fair"]},
        level="ordinal",
        categories=["poor", "fair", "good"],
    )
    assert ok.status == "computed" and ok.alpha is not None and ok.alpha > 0.6


def test_bradley_terry_ranking_order_and_ties() -> None:
    matches = [
        ("m_strong", "m_mid", "A"),
        ("m_strong", "m_mid", "A"),
        ("m_strong", "m_weak", "A"),
        ("m_mid", "m_weak", "A"),
        ("m_mid", "m_weak", "tie"),
    ]
    ratings = compute_bradley_terry_ratings(matches)
    assert [r.model for r in ratings] == ["m_strong", "m_mid", "m_weak"]
    assert ratings[0].elo_rating > ratings[1].elo_rating > ratings[2].elo_rating
    assert compute_bradley_terry_ratings([]) == []


def test_schema_validation_guards() -> None:
    with pytest.raises(ValidationError, match=r"sum to 1\.0"):
        RubricWeights(accuracy=0.5, instruction_adherence=0.5, reasoning_depth=0.1, factuality=0.0, clarity=0.0)
    with pytest.raises(ValidationError, match="min_words"):
        PromptConstraints(min_words=50, max_words=10)
    with pytest.raises(ValidationError, match="at least 2 raters"):
        AnnotationMatrixSpec(study_id="s", item_ids=["1"], raters={"only_one": ["A"]})
    with pytest.raises(ValidationError, match="expected 2"):
        AnnotationMatrixSpec(study_id="s", item_ids=["1", "2"], raters={"a": ["A"], "b": ["A", "B"]})
    with pytest.raises(ValidationError, match="at least one example or IAA study"):
        PairwiseRankingDataset(examples=[], iaa_studies=[])


def test_pairwise_module_sample_run_and_external_adapter_hook(
    runner: SuiteRunner, fixed_timestamp: str
) -> None:
    report = runner.run_module("pairwise_ranking", timestamp=fixed_timestamp)
    assert report.summary_metrics["human_agreement_rate"] == 1.0
    assert report.summary_metrics["judge_vs_human_kappa"] == 1.0
    assert report.summary_metrics["tie_count"] == 1
    assert report.summary_metrics["top_model"] == "meridian-12b-synth"
    assert "IAA_ZERO_VARIANCE" in report.failure_taxonomy_counts
    assert "FACTUAL_ERROR" not in report.failure_taxonomy_counts

    # Test optional PairwiseJudgeAdapter hook
    class StubJudge:
        @property
        def name(self) -> str:
            return "stub-offline-judge"

        def judge_pair(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            return PairwiseJudgeResponse(
                winner="B",
                scores_a=dict.fromkeys(request.criteria, 2.0),
                scores_b=dict.fromkeys(request.criteria, 4.5),
                rationale="Stub judge prefers B.",
                adapter_name=self.name,
            )

    ex = PairwiseExample(
        example_id="EX-1",
        prompt="Explain WAL.",
        model_a="m1",
        model_b="m2",
        response_a="A",
        response_b="B",
    )
    ev = PairwiseRankingEvaluator(judge_adapter=StubJudge())
    j = ev.score_pair(ex)
    assert j.winner == PairwiseVerdict.B
    assert j.judge_source == "adapter:stub-offline-judge"


def test_pairwise_edge_cases_and_winner_override() -> None:
    with pytest.raises(ValueError, match="finite"):
        compute_cohens_kappa([1.0, float("nan")], [1.0, 2.0])
    with pytest.raises(ValueError, match="finite"):
        compute_krippendorffs_alpha({"r1": [1.0, float("inf")], "r2": [1.0, 2.0]})
    with pytest.raises(ValueError, match="Invalid match winner"):
        compute_bradley_terry_ratings([("m1", "m2", "INVALID")])
    with pytest.raises(ValueError, match="max_iter"):
        compute_bradley_terry_ratings([("m1", "m2", "A")], max_iter=0)

    ex = PairwiseExample(
        example_id="DUP-1",
        prompt="Explain WAL.",
        model_a="m1",
        model_b="m2",
        response_a="Write-ahead logging records changes before applying them.",
        response_b="Short.",
    )
    with pytest.raises(ValidationError, match="Duplicate"):
        PairwiseRankingDataset(examples=[ex, ex])

    class WinnerOnlyJudge:
        @property
        def name(self) -> str:
            return "winner-only"

        def judge_pair(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
            return PairwiseJudgeResponse(
                winner="B",
                scores_a={},
                scores_b={},
                rationale="Override winner without criterion scores.",
                adapter_name=self.name,
            )

    verdict = PairwiseRankingEvaluator(judge_adapter=WinnerOnlyJudge()).score_pair(ex)
    assert verdict.winner == PairwiseVerdict.B
    assert verdict.judge_source == "adapter:winner-only"

