"""Property-based tests for the agreement and Bradley-Terry statistics (Hypothesis)."""

from __future__ import annotations

import random

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from ai_eval_suite.pairwise_ranking.agreement import (
    compute_bradley_terry_ratings,
    compute_cohens_kappa,
    compute_krippendorffs_alpha,
)

CATEGORIES = ["A", "B", "tie"]
label = st.sampled_from(CATEGORIES)
optional_label = st.one_of(st.none(), label)


@settings(max_examples=200, deadline=None)
@given(labels=st.lists(label, min_size=10, max_size=60))
def test_kappa_is_one_for_perfect_agreement(labels: list[str]) -> None:
    """Identical labels from both raters give kappa exactly 1 when at least two categories occur."""
    assume(len(set(labels)) >= 2)
    result = compute_cohens_kappa(labels, list(labels))
    assert result.status == "computed"
    assert result.kappa == 1.0


@settings(max_examples=200, deadline=None)
@given(
    rater_a=st.lists(label, min_size=2, max_size=60),
    rater_b=st.lists(label, min_size=2, max_size=60),
)
def test_kappa_lies_in_unit_interval_when_computed(rater_a: list[str], rater_b: list[str]) -> None:
    """Whenever kappa is defined, it is clamped to the closed interval [-1, 1]."""
    n = min(len(rater_a), len(rater_b))
    result = compute_cohens_kappa(rater_a[:n], rater_b[:n])
    if result.status == "computed":
        assert result.kappa is not None
        assert -1.0 <= result.kappa <= 1.0


@settings(max_examples=150, deadline=None)
@given(
    matrix=st.lists(
        st.lists(optional_label, min_size=6, max_size=6),
        min_size=2,
        max_size=4,
    ),
    seed=st.integers(min_value=0, max_value=10_000),
)
def test_alpha_is_invariant_to_relabelling_nominal_categories(
    matrix: list[list[str | None]], seed: int
) -> None:
    """Renaming categories through a bijection leaves nominal Krippendorff's alpha unchanged."""
    annotations = {f"rater_{i}": row for i, row in enumerate(matrix)}
    original = compute_krippendorffs_alpha(annotations, level="nominal")
    assume(original.alpha is not None)

    shuffled = CATEGORIES[:]
    random.Random(seed).shuffle(shuffled)
    mapping = {c: f"label_{shuffled.index(c)}" for c in CATEGORIES}
    relabelled = {
        name: [None if v is None else mapping[v] for v in row] for name, row in annotations.items()
    }
    renamed = compute_krippendorffs_alpha(relabelled, level="nominal")

    assert renamed.alpha == original.alpha


@settings(max_examples=150, deadline=None)
@given(
    matches=st.lists(
        st.tuples(
            st.sampled_from(["m0", "m1", "m2", "m3"]),
            st.sampled_from(["m0", "m1", "m2", "m3"]),
            st.sampled_from(["A", "B", "tie"]),
        ).filter(lambda m: m[0] != m[1]),
        min_size=4,
        max_size=40,
    ),
    seed=st.integers(min_value=0, max_value=10_000),
)
def test_bradley_terry_ratings_are_invariant_to_match_order(
    matches: list[tuple[str, str, str]], seed: int
) -> None:
    """Shuffling the order of comparisons does not change any Bradley-Terry rating.

    Note: ``compute_bradley_terry_ratings`` has no shift parameter. Its strengths are
    normalized to a geometric mean of 1, so the property tested here is order invariance
    (plus normalization in the next test), not invariance to an added constant.
    """
    original = {r.model: r.elo_rating for r in compute_bradley_terry_ratings(matches)}
    shuffled_matches = matches[:]
    random.Random(seed).shuffle(shuffled_matches)
    shuffled = {r.model: r.elo_rating for r in compute_bradley_terry_ratings(shuffled_matches)}
    assert original.keys() == shuffled.keys()
    for model, rating in original.items():
        assert abs(rating - shuffled[model]) <= 0.01  # ratings are rounded to 2 decimals


@settings(max_examples=150, deadline=None)
@given(
    matches=st.lists(
        st.tuples(
            st.sampled_from(["m0", "m1", "m2", "m3"]),
            st.sampled_from(["m0", "m1", "m2", "m3"]),
            st.sampled_from(["A", "B", "tie"]),
        ).filter(lambda m: m[0] != m[1]),
        min_size=4,
        max_size=40,
    ),
)
def test_bradley_terry_ratings_are_centred_on_1000(matches: list[tuple[str, str, str]]) -> None:
    """Strengths have geometric mean 1, so Elo-scaled ratings average to 1000."""
    ratings = compute_bradley_terry_ratings(matches)
    mean_elo = sum(r.elo_rating for r in ratings) / len(ratings)
    assert abs(mean_elo - 1000.0) <= 0.01
