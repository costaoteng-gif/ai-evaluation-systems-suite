"""Inter-annotator agreement (Cohen's kappa, Krippendorff's alpha) and Bradley-Terry ranking.

All statistical estimators are implemented deterministically in pure Python standard
library math with explicit handling for missing annotations, singleton units, zero-variance
degeneracy, and tie semantics.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Literal

from ai_eval_suite.pairwise_ranking.schemas import (
    BradleyTerryRating,
    CohensKappaResult,
    DisagreementItem,
    KrippendorffsAlphaResult,
    LabelValue,
)


def _is_numeric_label(value: LabelValue) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_finite_labels(values: Sequence[LabelValue | None]) -> None:
    for val in values:
        if isinstance(val, float) and not math.isfinite(val):
            raise ValueError(f"Non-finite numeric rating label rejected: {val!r}.")


def _canonical_key(value: LabelValue) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _resolve_categories(
    observed_values: Sequence[LabelValue],
    explicit_categories: Sequence[LabelValue] | None,
    *,
    require_order: bool,
) -> tuple[list[LabelValue], dict[LabelValue, int]]:
    """Build deterministic category list & index map, rejecting ambiguous ordinal strings."""
    if explicit_categories is not None:
        ordered: list[LabelValue] = []
        seen_keys: set[str] = set()
        for cat in explicit_categories:
            key = _canonical_key(cat)
            if key not in seen_keys:
                seen_keys.add(key)
                ordered.append(cat)
        missing_obs = [v for v in observed_values if _canonical_key(v) not in seen_keys]
        if missing_obs:
            raise ValueError(
                f"Observed rating value(s) {sorted({_canonical_key(v) for v in missing_obs})} "
                f"not present in declared categories {[ _canonical_key(c) for c in ordered ]}."
            )
        # Map via canonical key matching back to original Python values
        key_to_idx = {_canonical_key(c): i for i, c in enumerate(ordered)}
        val_to_idx = {v: key_to_idx[_canonical_key(v)] for v in observed_values}
        for c in ordered:
            val_to_idx[c] = key_to_idx[_canonical_key(c)]
        return ordered, val_to_idx

    unique_by_key: dict[str, LabelValue] = {}
    for val in observed_values:
        k = _canonical_key(val)
        if k not in unique_by_key:
            unique_by_key[k] = val

    vals = list(unique_by_key.values())
    if not vals:
        return [], {}

    all_numeric = all(_is_numeric_label(v) for v in vals)
    if all_numeric:
        ordered = sorted(vals, key=lambda x: float(x))
    else:
        if require_order:
            raise ValueError(
                "Explicit ordered 'categories' must be supplied for non-numeric ordinal ratings "
                "to prevent arbitrary alphabetical ordering."
            )
        ordered = sorted(vals, key=lambda x: _canonical_key(x))

    key_to_idx = {_canonical_key(c): i for i, c in enumerate(ordered)}
    val_to_idx = {v: key_to_idx[_canonical_key(v)] for v in observed_values}
    for c in ordered:
        val_to_idx[c] = key_to_idx[_canonical_key(c)]
    return ordered, val_to_idx


def interpret_kappa(kappa: float) -> str:
    """Landis & Koch (1977) qualitative agreement benchmark for Cohen's kappa."""
    if kappa < 0.0:
        return "Poor agreement (worse than chance)"
    if kappa <= 0.20:
        return "Slight agreement"
    if kappa <= 0.40:
        return "Fair agreement"
    if kappa <= 0.60:
        return "Moderate agreement"
    if kappa <= 0.80:
        return "Substantial agreement"
    return "Almost perfect agreement"


def interpret_alpha(alpha: float) -> str:
    """Krippendorff (2004/2011) reliability decision thresholds."""
    if alpha < 0.0:
        return "Systematic disagreement (worse than chance)"
    if alpha < 0.667:
        return "Insufficient reliability (alpha < 0.667; discard or recalibrate)"
    if alpha < 0.800:
        return "Tentative reliability (0.667 <= alpha < 0.800; cautious conclusions only)"
    return "Acceptable reliability (alpha >= 0.800)"


def compute_cohens_kappa(
    rater_a: Sequence[LabelValue | None],
    rater_b: Sequence[LabelValue | None],
    *,
    item_ids: Sequence[str] | None = None,
    categories: Sequence[LabelValue] | None = None,
    weighting: Literal["unweighted", "linear", "quadratic"] = "unweighted",
    rater_a_name: str = "rater_a",
    rater_b_name: str = "rater_b",
) -> CohensKappaResult:
    """Compute Cohen's kappa with missing-value filtering, weighting, and zero-variance handling.

    Supports ``unweighted`` (nominal), ``linear``, and ``quadratic`` (ordinal) weights.
    Pairwise items where either rater emitted ``None`` are excluded and counted in
    ``dropped_missing_items``.
    """
    if len(rater_a) != len(rater_b):
        raise ValueError(
            f"Rater rating sequences must have equal length ({len(rater_a)} != {len(rater_b)})."
        )
    total_items = len(rater_a)
    resolved_ids = (
        list(item_ids)
        if item_ids is not None
        else [f"item_{i + 1:03d}" for i in range(total_items)]
    )
    if len(resolved_ids) != total_items:
        raise ValueError("item_ids length must match rater sequence length.")
    _validate_finite_labels(rater_a)
    _validate_finite_labels(rater_b)
    if categories is not None:
        _validate_finite_labels(categories)

    valid_pairs: list[tuple[str, LabelValue, LabelValue]] = []
    for iid, va, vb in zip(resolved_ids, rater_a, rater_b, strict=True):
        if va is None or vb is None:
            continue
        valid_pairs.append((iid, va, vb))

    evaluated = len(valid_pairs)
    dropped = total_items - evaluated

    if evaluated == 0:
        empty_notes = [
            "No overlapping non-missing annotation pairs are available; Cohen's kappa is undefined.",
            "Assign at least two shared items to both annotators before computing IAA.",
        ]
        return CohensKappaResult(
            rater_a_name=rater_a_name,
            rater_b_name=rater_b_name,
            weighting=weighting,
            status="undefined_insufficient_data",
            kappa=None,
            total_items=total_items,
            evaluated_items=0,
            dropped_missing_items=dropped,
            agreement_count=0,
            disagreement_count=0,
            zero_variance=False,
            interpretation="Undefined (no overlapping non-missing ratings)",
            calibration_notes=empty_notes,
        )

    observed_vals = [v for _, va, vb in valid_pairs for v in (va, vb)]
    ordered_cats, val_to_idx = _resolve_categories(
        observed_vals,
        categories,
        require_order=weighting in {"linear", "quadratic"},
    )
    cat_labels = [_canonical_key(c) for c in ordered_cats]
    k = len(ordered_cats)

    matrix: list[list[int]] = [[0] * k for _ in range(k)]
    disagreements: list[DisagreementItem] = []
    agree_count = 0

    for iid, va, vb in valid_pairs:
        ia = val_to_idx[va]
        ib = val_to_idx[vb]
        matrix[ia][ib] += 1
        if ia == ib:
            agree_count += 1
        else:
            gap = float(abs(ia - ib)) if weighting in {"linear", "quadratic"} else None
            disagreements.append(
                DisagreementItem(
                    item_id=iid,
                    ratings={rater_a_name: va, rater_b_name: vb},
                    unique_values=sorted({_canonical_key(va), _canonical_key(vb)}),
                    max_ordinal_gap=gap,
                )
            )

    confusion_dict = {
        cat_labels[i]: {cat_labels[j]: matrix[i][j] for j in range(k)} for i in range(k)
    }
    disagree_count = evaluated - agree_count

    row_marginals = [sum(matrix[i]) / evaluated for i in range(k)]
    col_marginals = [sum(matrix[i][j] for i in range(k)) / evaluated for j in range(k)]

    # Build disagreement weights w[i][j] in [0, 1]
    weights: list[list[float]] = [[0.0] * k for _ in range(k)]
    for i in range(k):
        for j in range(k):
            if i == j:
                weights[i][j] = 0.0
            elif weighting == "unweighted" or k <= 1:
                weights[i][j] = 1.0
            elif weighting == "linear":
                weights[i][j] = abs(i - j) / (k - 1)
            else:  # quadratic
                weights[i][j] = ((i - j) ** 2) / ((k - 1) ** 2)

    obs_disagree = sum(
        weights[i][j] * (matrix[i][j] / evaluated) for i in range(k) for j in range(k)
    )
    exp_disagree = sum(
        weights[i][j] * row_marginals[i] * col_marginals[j] for i in range(k) for j in range(k)
    )
    po = 1.0 - obs_disagree
    pe = 1.0 - exp_disagree

    notes: list[str] = []
    if dropped > 0:
        notes.append(
            f"Excluded {dropped}/{total_items} item(s) with missing ratings (complete-case filtering)."
        )

    # Active categories observed at least once
    active_cats = sum(1 for i in range(k) if row_marginals[i] > 0 or col_marginals[i] > 0)
    if exp_disagree <= 1e-12 or active_cats <= 1:
        notes.append(
            "Zero variance detected: both raters assigned the exact same constant label to all "
            "evaluated items (Pe = 1.0), leaving Cohen's kappa mathematically undefined (0/0). "
            "Include balanced negative/minority examples in calibration sets."
        )
        return CohensKappaResult(
            rater_a_name=rater_a_name,
            rater_b_name=rater_b_name,
            weighting=weighting,
            status="undefined_zero_variance",
            kappa=None,
            pabak=1.0 if k >= 2 else None,
            observed_agreement=round(po, 4),
            expected_agreement=round(pe, 4),
            total_items=total_items,
            evaluated_items=evaluated,
            dropped_missing_items=dropped,
            agreement_count=agree_count,
            disagreement_count=disagree_count,
            zero_variance=True,
            categories=cat_labels,
            confusion_matrix=confusion_dict,
            disagreements=disagreements,
            interpretation="Undefined (zero variance — constant identical ratings)",
            calibration_notes=notes,
        )

    kappa = 1.0 - (obs_disagree / exp_disagree)
    kappa_clamped = max(-1.0, min(1.0, kappa))

    pabak: float | None = None
    if weighting == "unweighted" and k >= 2:
        raw_po = agree_count / evaluated
        pabak = round((k * raw_po - 1.0) / (k - 1.0), 4)

    prevalence_idx: float | None = None
    bias_idx: float | None = None
    if k == 2:
        p00 = matrix[0][0] / evaluated
        p11 = matrix[1][1] / evaluated
        p01 = matrix[0][1] / evaluated
        p10 = matrix[1][0] / evaluated
        prevalence_idx = round(abs(p11 - p00), 4)
        bias_idx = round(abs(p10 - p01), 4)
        if prevalence_idx >= 0.50:
            notes.append(
                f"High binary prevalence skew (prevalence index = {prevalence_idx:.2f}); "
                f"kappa can appear depressed despite high raw agreement (PABAK = {pabak})."
            )
        if bias_idx >= 0.20:
            notes.append(
                f"Systematic marginal bias detected between raters (bias index = {bias_idx:.2f}); "
                "review decision threshold calibration."
            )
    else:
        max_marginal = max(max(row_marginals), max(col_marginals))
        if max_marginal >= 0.70:
            notes.append(
                f"Category prevalence skew detected (dominant class share = {max_marginal:.0%}); "
                "interpret kappa alongside observed agreement and PABAK."
            )
        marginal_shift = max(abs(row_marginals[i] - col_marginals[i]) for i in range(k))
        if marginal_shift >= 0.20:
            notes.append(
                f"Marginal distribution drift of {marginal_shift:.0%} between "
                f"'{rater_a_name}' and '{rater_b_name}'; schedule tie/threshold alignment."
            )

    if disagreements:
        pair_counts: Counter[tuple[str, str]] = Counter()
        for i in range(k):
            for j in range(k):
                if i != j and matrix[i][j] > 0:
                    pair_counts[(cat_labels[i], cat_labels[j])] += matrix[i][j]
        top_pair, top_n = pair_counts.most_common(1)[0]
        notes.append(
            f"Top confusion hotspot: {rater_a_name}='{top_pair[0]}' vs "
            f"{rater_b_name}='{top_pair[1]}' ({top_n} item(s))."
        )
    else:
        notes.append("Perfect observed agreement across all evaluated items.")

    if evaluated < 10:
        notes.append(
            f"Small sample size (n={evaluated}); treat kappa estimate as preliminary with wide CI."
        )

    return CohensKappaResult(
        rater_a_name=rater_a_name,
        rater_b_name=rater_b_name,
        weighting=weighting,
        status="computed",
        kappa=round(kappa_clamped, 4),
        pabak=pabak,
        observed_agreement=round(po, 4),
        expected_agreement=round(pe, 4),
        prevalence_index=prevalence_idx,
        bias_index=bias_idx,
        total_items=total_items,
        evaluated_items=evaluated,
        dropped_missing_items=dropped,
        agreement_count=agree_count,
        disagreement_count=disagree_count,
        zero_variance=False,
        categories=cat_labels,
        confusion_matrix=confusion_dict,
        disagreements=disagreements,
        interpretation=interpret_kappa(kappa_clamped),
        calibration_notes=notes,
    )


def compute_krippendorffs_alpha(
    rater_annotations: Mapping[str, Sequence[LabelValue | None]],
    *,
    level: Literal["nominal", "ordinal"] = "nominal",
    item_ids: Sequence[str] | None = None,
    categories: Sequence[LabelValue] | None = None,
) -> KrippendorffsAlphaResult:
    """Compute Krippendorff's alpha using exact coincidence matrices (Krippendorff, 2011).

    Supports arbitrary numbers of raters (>= 2), missing annotations (``None``),
    nominal and ordinal metric levels, singleton-unit exclusion, and zero-variance handling.
    """
    if len(rater_annotations) < 2:
        raise ValueError("Krippendorff's alpha requires at least 2 raters.")

    rater_names = list(rater_annotations.keys())
    lengths = {len(seq) for seq in rater_annotations.values()}
    if len(lengths) != 1:
        raise ValueError("All rater sequences must have identical length.")

    total_units = next(iter(lengths))
    resolved_ids = (
        list(item_ids)
        if item_ids is not None
        else [f"unit_{i + 1:03d}" for i in range(total_units)]
    )
    if len(resolved_ids) != total_units:
        raise ValueError("item_ids length must match number of rated units.")
    for seq in rater_annotations.values():
        _validate_finite_labels(seq)
    if categories is not None:
        _validate_finite_labels(categories)

    missing_entries = 0
    pairable_unit_values: list[tuple[str, dict[str, LabelValue | None], list[LabelValue]]] = []
    for u_idx in range(total_units):
        row_map: dict[str, LabelValue | None] = {}
        non_missing: list[LabelValue] = []
        for rname in rater_names:
            val = rater_annotations[rname][u_idx]
            row_map[rname] = val
            if val is None:
                missing_entries += 1
            else:
                non_missing.append(val)
        if len(non_missing) >= 2:
            pairable_unit_values.append((resolved_ids[u_idx], row_map, non_missing))

    pairable_units = len(pairable_unit_values)
    excluded_units = total_units - pairable_units
    total_non_missing = sum(len(vals) for _, _, vals in pairable_unit_values)

    if pairable_units == 0 or total_non_missing < 2:
        return KrippendorffsAlphaResult(
            level=level,
            status="undefined_insufficient_data",
            alpha=None,
            num_raters=len(rater_names),
            total_units=total_units,
            pairable_units=0,
            excluded_units=excluded_units,
            total_non_missing_values=total_non_missing,
            missing_entries=missing_entries,
            perfect_agreement_units=0,
            disagreement_units=0,
            zero_variance=False,
            interpretation="Undefined (no unit has >= 2 non-missing ratings)",
            calibration_notes=[
                "Every unit has fewer than 2 non-missing ratings; cannot construct pairable coincidences.",
                "Ensure overlap across at least 2 annotators per unit before running reliability audits.",
            ],
        )

    all_pairable_vals = [v for _, _, vals in pairable_unit_values for v in vals]
    ordered_cats, val_to_idx = _resolve_categories(
        all_pairable_vals,
        categories,
        require_order=(level == "ordinal"),
    )
    cat_labels = [_canonical_key(c) for c in ordered_cats]
    k = len(ordered_cats)

    # Exact symmetric coincidence matrix o[c][j]
    coincidence: list[list[float]] = [[0.0] * k for _ in range(k)]
    marginals: list[float] = [0.0] * k
    perfect_units = 0
    disagreements: list[DisagreementItem] = []

    for uid, row_map, vals in pairable_unit_values:
        m_u = len(vals)
        unit_counts: Counter[int] = Counter(val_to_idx[v] for v in vals)
        for c_idx, cnt in unit_counts.items():
            marginals[c_idx] += float(cnt)
        for c_idx, cnt_c in unit_counts.items():
            if cnt_c > 1:
                coincidence[c_idx][c_idx] += (cnt_c * (cnt_c - 1)) / (m_u - 1)
            for j_idx, cnt_j in unit_counts.items():
                if c_idx != j_idx:
                    coincidence[c_idx][j_idx] += (cnt_c * cnt_j) / (m_u - 1)

        if len(unit_counts) == 1:
            perfect_units += 1
        else:
            present_indices = sorted(unit_counts.keys())
            gap = float(present_indices[-1] - present_indices[0]) if level == "ordinal" else None
            disagreements.append(
                DisagreementItem(
                    item_id=uid,
                    ratings=row_map,
                    unique_values=[cat_labels[idx] for idx in present_indices],
                    max_ordinal_gap=gap,
                )
            )

    coincidence_dict = {
        cat_labels[i]: {cat_labels[j]: round(coincidence[i][j], 4) for j in range(k)}
        for i in range(k)
    }

    n = float(total_non_missing)
    # Build difference-squared matrix delta^2(c, j)
    delta_sq: list[list[float]] = [[0.0] * k for _ in range(k)]
    for c in range(k):
        for j in range(c + 1, k):
            if level == "nominal":
                d2 = 1.0
            else:
                # Krippendorff (2011) ordinal difference metric
                cumulative = sum(marginals[g] for g in range(c, j + 1))
                d2 = (cumulative - (marginals[c] + marginals[j]) / 2.0) ** 2
            delta_sq[c][j] = d2
            delta_sq[j][c] = d2

    # Sum over upper triangle (c < j); factor of 2 cancels between Do and De,
    # and we divide full symmetric sums by n for standard reported Do and De.
    do_num = 0.0
    de_num = 0.0
    for c in range(k):
        for j in range(c + 1, k):
            d2 = delta_sq[c][j]
            do_num += 2.0 * coincidence[c][j] * d2
            expected_cj = (marginals[c] * marginals[j]) / (n - 1.0)
            de_num += 2.0 * expected_cj * d2

    observed_disagreement = do_num / n
    expected_disagreement = de_num / n

    notes: list[str] = []
    if missing_entries > 0:
        missing_rate = missing_entries / (len(rater_names) * total_units)
        notes.append(
            f"Handled {missing_entries} missing annotation entry(ies) "
            f"({missing_rate:.1%} missingness) natively via coincidence weights."
        )
    if excluded_units > 0:
        notes.append(
            f"Excluded {excluded_units}/{total_units} unit(s) having <2 non-missing ratings."
        )

    active_categories = sum(1 for m in marginals if m > 0)
    if expected_disagreement <= 1e-12 or active_categories <= 1:
        notes.append(
            "Zero variance detected: all pairable units received the exact same rating value "
            "(De = 0), so Krippendorff's alpha is mathematically undefined (0/0)."
        )
        return KrippendorffsAlphaResult(
            level=level,
            status="undefined_zero_variance",
            alpha=None,
            observed_disagreement=0.0,
            expected_disagreement=0.0,
            num_raters=len(rater_names),
            total_units=total_units,
            pairable_units=pairable_units,
            excluded_units=excluded_units,
            total_non_missing_values=total_non_missing,
            missing_entries=missing_entries,
            perfect_agreement_units=perfect_units,
            disagreement_units=len(disagreements),
            zero_variance=True,
            categories=cat_labels,
            coincidence_matrix=coincidence_dict,
            disagreements=disagreements,
            interpretation="Undefined (zero variance — constant identical ratings)",
            calibration_notes=notes,
        )

    alpha = 1.0 - (observed_disagreement / expected_disagreement)

    if alpha < 0.667:
        notes.append(
            "Reliability is below Krippendorff's 0.667 floor; prioritize adjudication on "
            f"{len(disagreements)} disagreement unit(s) and refine rubric anchors."
        )
    elif alpha < 0.800:
        notes.append(
            "Reliability sits in the tentative zone (0.667-0.799); adjudicate edge cases "
            "before treating annotations as gold benchmarks."
        )
    else:
        notes.append("Reliability meets Krippendorff's >= 0.800 threshold for dependable use.")

    if level == "ordinal" and disagreements:
        wide_gaps = [d for d in disagreements if (d.max_ordinal_gap or 0.0) >= 2.0]
        if wide_gaps:
            notes.append(
                f"{len(wide_gaps)} unit(s) show severe ordinal spread (>= 2 scale steps): "
                f"{', '.join(d.item_id for d in wide_gaps[:5])}."
            )

    return KrippendorffsAlphaResult(
        level=level,
        status="computed",
        alpha=round(alpha, 4),
        observed_disagreement=round(observed_disagreement, 6),
        expected_disagreement=round(expected_disagreement, 6),
        num_raters=len(rater_names),
        total_units=total_units,
        pairable_units=pairable_units,
        excluded_units=excluded_units,
        total_non_missing_values=total_non_missing,
        missing_entries=missing_entries,
        perfect_agreement_units=perfect_units,
        disagreement_units=len(disagreements),
        zero_variance=False,
        categories=cat_labels,
        coincidence_matrix=coincidence_dict,
        disagreements=disagreements,
        interpretation=interpret_alpha(alpha),
        calibration_notes=notes,
    )


def compute_bradley_terry_ratings(
    matches: Sequence[tuple[str, str, Literal["A", "B", "tie"]]],
    *,
    prior_strength: float = 0.05,
    max_iter: int = 500,
    tol: float = 1e-10,
) -> list[BradleyTerryRating]:
    """Fit deterministic Bradley-Terry pairwise preference ratings via Hunter's MM algorithm.

    Parameters
    ----------
    matches:
        Sequence of ``(model_a, model_b, winner)`` tuples where ``winner`` is
        ``"A"``, ``"B"``, or ``"tie"`` (split as 0.5 win to each side).
    prior_strength:
        Small symmetric virtual tie weight per unordered model pair preventing divergence
        on undefeated models or disconnected match graphs.
    """
    if prior_strength < 0.0 or not math.isfinite(prior_strength):
        raise ValueError(f"prior_strength must be finite and >= 0.0, got {prior_strength!r}.")
    if max_iter < 1:
        raise ValueError(f"max_iter must be >= 1, got {max_iter!r}.")
    if tol <= 0.0 or not math.isfinite(tol):
        raise ValueError(f"tol must be finite and > 0.0, got {tol!r}.")
    if not matches:
        return []

    models = sorted({m for ma, mb, _ in matches for m in (ma, mb)})
    n_models = len(models)
    idx = {m: i for i, m in enumerate(models)}

    raw_wins: list[float] = [0.0] * n_models
    raw_losses: list[float] = [0.0] * n_models
    raw_ties: list[int] = [0] * n_models
    match_counts: list[int] = [0] * n_models

    # Smoothed win matrix for MLE stability
    win_mat: list[list[float]] = [[0.0] * n_models for _ in range(n_models)]
    if prior_strength > 0.0 and n_models >= 2:
        for i in range(n_models):
            for j in range(n_models):
                if i != j:
                    win_mat[i][j] = prior_strength

    for ma, mb, winner in matches:
        if winner not in {"A", "B", "tie"}:
            raise ValueError(f"Invalid match winner {winner!r}; expected 'A', 'B', or 'tie'.")
        ia, ib = idx[ma], idx[mb]
        if ia == ib:
            continue
        match_counts[ia] += 1
        match_counts[ib] += 1
        if winner == "A":
            win_mat[ia][ib] += 1.0
            raw_wins[ia] += 1.0
            raw_losses[ib] += 1.0
        elif winner == "B":
            win_mat[ib][ia] += 1.0
            raw_wins[ib] += 1.0
            raw_losses[ia] += 1.0
        else:
            win_mat[ia][ib] += 0.5
            win_mat[ib][ia] += 0.5
            raw_wins[ia] += 0.5
            raw_wins[ib] += 0.5
            raw_losses[ia] += 0.5
            raw_losses[ib] += 0.5
            raw_ties[ia] += 1
            raw_ties[ib] += 1

    if n_models == 1:
        return [
            BradleyTerryRating(
                model=models[0],
                strength=1.0,
                elo_rating=1000.0,
                normalized_rating=1000.0,
                wins=raw_wins[0],
                losses=raw_losses[0],
                ties=raw_ties[0],
                matches=match_counts[0],
                win_rate=round(raw_wins[0] / match_counts[0], 4) if match_counts[0] else 0.0,
            )
        ]

    strengths = [1.0] * n_models
    for _ in range(max_iter):
        next_strengths = strengths[:]
        for i in range(n_models):
            w_i = sum(win_mat[i][j] for j in range(n_models) if j != i)
            denom = 0.0
            for j in range(n_models):
                if i == j:
                    continue
                n_ij = win_mat[i][j] + win_mat[j][i]
                if n_ij > 0.0:
                    denom += n_ij / (strengths[i] + strengths[j])
            next_strengths[i] = (w_i / denom) if denom > 0.0 else strengths[i]

        # Geometric mean normalization keeps log-scale centered at 0
        geo_mean = math.exp(sum(math.log(max(s, 1e-15)) for s in next_strengths) / n_models)
        next_strengths = [s / geo_mean for s in next_strengths]
        max_delta = max(abs(next_strengths[i] - strengths[i]) for i in range(n_models))
        strengths = next_strengths
        if max_delta < tol:
            break

    mean_strength = sum(strengths) / n_models
    ratings: list[BradleyTerryRating] = []
    for i, model in enumerate(models):
        s = strengths[i]
        elo = 1000.0 + 400.0 * math.log10(max(s, 1e-12))
        norm = (s / mean_strength) * 1000.0
        wr = raw_wins[i] / match_counts[i] if match_counts[i] > 0 else 0.0
        ratings.append(
            BradleyTerryRating(
                model=model,
                strength=max(1e-6, round(s, 4)),
                elo_rating=round(elo, 2),
                normalized_rating=round(norm, 2),
                wins=round(raw_wins[i], 2),
                losses=round(raw_losses[i], 2),
                ties=raw_ties[i],
                matches=match_counts[i],
                win_rate=round(wr, 4),
            )
        )

    ratings.sort(key=lambda r: (-r.elo_rating, r.model))
    return ratings
