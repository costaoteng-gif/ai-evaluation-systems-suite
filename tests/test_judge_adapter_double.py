"""Judge-adapter test double.

``MockPairwiseJudge`` is a deterministic test double that implements the
``PairwiseJudgeAdapter`` protocol. It is NOT a language model and makes no
judgement of its own: it returns fixed scores and records every request it
receives. These tests show how the evaluator uses an adapter's output. They do
not show that any real LLM judge is accurate or reliable.
"""

from __future__ import annotations

import pytest

from ai_eval_suite.core.adapters import PairwiseJudgeRequest, PairwiseJudgeResponse
from ai_eval_suite.pairwise_ranking import PairwiseRankingEvaluator
from ai_eval_suite.pairwise_ranking.schemas import PairwiseExample, PairwiseVerdict

CRITERIA = ["accuracy", "instruction_adherence", "reasoning_depth", "factuality", "clarity"]
RUBRIC_WEIGHTS = {"accuracy": 0.25, "instruction_adherence": 0.2, "reasoning_depth": 0.2,
                  "factuality": 0.2, "clarity": 0.15}


class MockPairwiseJudge:
    """Deterministic double: fixed scores, fixed winner, and a log of received requests."""

    def __init__(
        self,
        winner: str = "B",
        scores_a: dict[str, float] | None = None,
        scores_b: dict[str, float] | None = None,
    ) -> None:
        self._winner = winner
        self._scores_a = scores_a if scores_a is not None else dict.fromkeys(CRITERIA, 2.0)
        self._scores_b = scores_b if scores_b is not None else dict.fromkeys(CRITERIA, 4.5)
        self.requests: list[PairwiseJudgeRequest] = []

    @property
    def name(self) -> str:
        return "mock-judge-v1"

    def judge_pair(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
        self.requests.append(request)
        return PairwiseJudgeResponse(
            winner=self._winner,  # type: ignore[arg-type]
            scores_a=self._scores_a,
            scores_b=self._scores_b,
            rationale="mock decision",
            adapter_name=self.name,
        )


def _example() -> PairwiseExample:
    return PairwiseExample(
        example_id="EX-MOCK-1",
        prompt="Explain write-ahead logging.",
        model_a="m1",
        model_b="m2",
        response_a="Response A text.",
        response_b="Response B text.",
    )


def test_mock_judge_receives_exact_request_payload() -> None:
    judge = MockPairwiseJudge()
    PairwiseRankingEvaluator(judge_adapter=judge).score_pair(_example())
    assert len(judge.requests) == 1
    req = judge.requests[0]
    assert req.example_id == "EX-MOCK-1"
    assert req.prompt == "Explain write-ahead logging."
    assert req.response_a == "Response A text."
    assert req.response_b == "Response B text."
    assert req.reference_answer is None
    assert req.criteria == CRITERIA


def test_mock_judge_output_becomes_exact_judgment() -> None:
    judgment = PairwiseRankingEvaluator(judge_adapter=MockPairwiseJudge()).score_pair(_example())
    assert judgment.judge_source == "adapter:mock-judge-v1"
    assert judgment.winner == PairwiseVerdict.B
    assert judgment.winning_model == "m2"
    assert judgment.weighted_score_a == 2.0
    assert judgment.weighted_score_b == 4.5
    assert judgment.margin == 2.5
    assert judgment.tie_margin_used == 0.2
    assert judgment.failure_codes == []


def test_mock_judge_criterion_details_are_exact() -> None:
    judgment = PairwiseRankingEvaluator(judge_adapter=MockPairwiseJudge()).score_pair(_example())
    by_name = {d.criterion.value: d for d in judgment.criterion_scores}
    assert set(by_name) == set(CRITERIA)
    for name in CRITERIA:
        detail = by_name[name]
        assert detail.weight == RUBRIC_WEIGHTS[name]
        assert detail.score_a == 2.0
        assert detail.score_b == 4.5
        assert detail.delta_a_minus_b == -2.5
        assert detail.winner == PairwiseVerdict.B
    assert sum(RUBRIC_WEIGHTS.values()) == pytest.approx(1.0)


def test_missing_criterion_scores_default_to_three() -> None:
    """A judge that omits a criterion gets the evaluator's neutral default of 3.0."""
    partial = {"accuracy": 4.0}
    judgment = PairwiseRankingEvaluator(
        judge_adapter=MockPairwiseJudge(winner="A", scores_a=partial, scores_b=partial)
    ).score_pair(_example())
    by_name = {d.criterion.value: d.score_a for d in judgment.criterion_scores}
    assert by_name["accuracy"] == 4.0
    for name in CRITERIA[1:]:
        assert by_name[name] == 3.0


def test_out_of_range_judge_scores_are_clamped_to_rubric_scale() -> None:
    """Scores above 5 or below 1 are clamped to the 1-5 rubric scale."""
    high = dict.fromkeys(CRITERIA, 9.0)
    low = dict.fromkeys(CRITERIA, -2.0)
    judgment = PairwiseRankingEvaluator(
        judge_adapter=MockPairwiseJudge(winner="A", scores_a=high, scores_b=low)
    ).score_pair(_example())
    assert judgment.weighted_score_a == 5.0
    assert judgment.weighted_score_b == 1.0
    assert judgment.winner == PairwiseVerdict.A
