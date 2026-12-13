"""Compare the suite's kappa and alpha with independent reference implementations.

Reference libraries (dev extra only):
- scikit-learn ``cohen_kappa_score`` for Cohen's kappa (unweighted, linear, quadratic)
- ``krippendorff`` package for Krippendorff's alpha (nominal and ordinal)

Run from the repository root:

    python scripts/verify_statistics.py

Tolerance: the suite rounds kappa and alpha to 4 decimal places in its public output.
A rounded value can differ from the exact value by at most 0.00005. The script therefore:
  1. requires ``round(reference, 4) == suite value`` exactly, and
  2. requires ``|reference - suite value| <= 5e-5``.
A tolerance of 1e-9 cannot be checked against rounded output without changing the library.

Exit status is 0 when every comparison passes, 1 otherwise.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import krippendorff
import numpy as np
from sklearn.metrics import cohen_kappa_score

from ai_eval_suite.pairwise_ranking.agreement import (
    compute_cohens_kappa,
    compute_krippendorffs_alpha,
)

FIXTURE = Path(__file__).resolve().parents[1] / "data" / "samples" / "pairwise_ranking_samples.json"
TOLERANCE = 5e-5

failures: list[str] = []


def check(label: str, suite_value: float | None, reference: float) -> None:
    if suite_value is None:
        failures.append(f"{label}: suite returned None; reference is {reference!r}")
        print(f"FAIL  {label}: suite=None reference={reference:.10f}")
        return
    rounded_match = round(reference, 4) == suite_value
    within = abs(reference - suite_value) <= TOLERANCE
    status = "PASS" if (rounded_match and within) else "FAIL"
    if status == "FAIL":
        failures.append(f"{label}: suite={suite_value} reference={reference:.10f}")
    print(
        f"{status}  {label}: suite={suite_value:.4f} reference={reference:.10f} "
        f"|diff|={abs(reference - suite_value):.2e} round4_match={rounded_match}"
    )


def kappa_reference(a: list[object], b: list[object], categories: list[object], weights: str | None) -> float:
    pairs = [(x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    xs = [x for x, _ in pairs]
    ys = [y for _, y in pairs]
    return float(cohen_kappa_score(xs, ys, labels=categories, weights=weights))


def alpha_reference(matrix: list[list[object]], categories: list[object], level: str) -> float:
    index = {c: i for i, c in enumerate(categories)}
    data = np.array(
        [[np.nan if v is None else float(index[v]) if level == "nominal" else float(v) for v in row]
         for row in matrix],
        dtype=float,
    )
    return float(krippendorff.alpha(reliability_data=data, level_of_measurement=level))


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    studies = {s["study_id"]: s for s in fixture["iaa_studies"]}

    print("== Cohen's kappa (pairwise, two raters) ==")
    nominal = studies["iaa_nominal_preferences"]
    cats = nominal["categories"]
    raters = nominal["raters"]
    pairs = [("annotator_alpha", "annotator_beta"), ("annotator_alpha", "annotator_gamma"),
             ("annotator_beta", "annotator_gamma")]
    for ra, rb in pairs:
        a, b = raters[ra], raters[rb]
        suite = compute_cohens_kappa(a, b, categories=cats)
        check(f"kappa unweighted {ra} vs {rb}", suite.kappa, kappa_reference(a, b, cats, None))

    ordinal = studies["iaa_ordinal_likert"]
    ocats = ordinal["categories"]
    a, b = ordinal["raters"]["rater_1"], ordinal["raters"]["rater_2"]
    for weighting, ref_weights in (("linear", "linear"), ("quadratic", "quadratic")):
        suite = compute_cohens_kappa(a, b, categories=ocats, weighting=weighting)  # type: ignore[arg-type]
        check(f"kappa {weighting} rater_1 vs rater_2", suite.kappa,
              kappa_reference(a, b, ocats, ref_weights))

    print()
    print("== Krippendorff's alpha ==")
    matrix = [raters[r] for r in ("annotator_alpha", "annotator_beta", "annotator_gamma")]
    suite = compute_krippendorffs_alpha(
        {r: raters[r] for r in ("annotator_alpha", "annotator_beta", "annotator_gamma")},
        level="nominal", categories=cats,
    )
    check("alpha nominal, 3 raters", suite.alpha, alpha_reference(matrix, cats, "nominal"))

    omatrix = [ordinal["raters"][r] for r in ("rater_1", "rater_2", "rater_3", "rater_4")]
    suite = compute_krippendorffs_alpha(
        {r: ordinal["raters"][r] for r in ("rater_1", "rater_2", "rater_3", "rater_4")},
        level="ordinal", categories=ocats,
    )
    check("alpha ordinal, 4 raters", suite.alpha, alpha_reference(omatrix, ocats, "ordinal"))

    print()
    print("== Zero-variance edge case (both implementations must report undefined) ==")
    zv = studies["iaa_zero_variance_edge"]
    zsuite = compute_krippendorffs_alpha(zv["raters"], level="nominal", categories=zv["categories"])
    zkappa = compute_cohens_kappa(zv["raters"]["rater_x"], zv["raters"]["rater_y"],
                                  categories=zv["categories"])
    undefined_ok = zsuite.alpha is None and zkappa.kappa is None
    print(f"{'PASS' if undefined_ok else 'FAIL'}  zero variance: alpha={zsuite.alpha} kappa={zkappa.kappa}")
    if not undefined_ok:
        failures.append("zero variance: suite returned a numeric value where both are undefined")

    print()
    if failures:
        print(f"{len(failures)} comparison(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("All comparisons passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
