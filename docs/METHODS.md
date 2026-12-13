# Methods

This document gives the formulas the suite implements. Each one matches the function named in the source file. Run `pytest -q tests/test_pairwise_ranking.py` to see the checks for these functions.

## Cohen's kappa (two raters)

Source: `compute_cohens_kappa` in `src/ai_eval_suite/pairwise_ranking/agreement.py`.

Observed and expected agreement over the items both raters labelled:

- p_o = observed agreement
- p_e = agreement expected by chance from each rater's marginal label distribution

κ = (p_o − p_e) / (1 − p_e)

The code computes the same value as κ = 1 − D_o / D_e, where D_o and D_e are observed and expected disagreement.

**Weighted kappa.** Disagreements are weighted by distance between ordinal categories i and j, where k is the number of categories:

- `linear`: w_ij = |i − j| / (k − 1)
- `quadratic`: w_ij = (i − j)² / (k − 1)²

**PABAK** (prevalence-adjusted and bias-adjusted kappa), reported alongside kappa:

PABAK = (k · p_o − 1) / (k − 1)

The suite reports PABAK when kappa may be low despite high raw agreement. This is common when one label dominates.

**Missing values.** Items with a missing label from either rater are excluded from the calculation. The count of excluded items is reported.

**Zero variance.** If every item receives the same label from both raters, p_e = 1 and κ is undefined (0/0). The suite reports this as a flag rather than returning a value.

*References:* Cohen, J. (1960). A coefficient of agreement for nominal scales. *Educational and Psychological Measurement*, 20(1), 37–46. Byrt, T., Bishop, J., & Carlin, J. B. (1993). Bias, prevalence and kappa. *Journal of Clinical Epidemiology*, 46(5), 423–429.

## Krippendorff's alpha (two or more raters)

Source: `compute_krippendorffs_alpha` in `src/ai_eval_suite/pairwise_ranking/agreement.py`.

α = 1 − D_o / D_e

The suite builds a coincidence matrix o_cj from all pairable values within each item, which handles missing values and any number of raters. Expected disagreement D_e is computed from the marginal totals n_c.

- **Nominal level:** δ²(c, j) = 1 if c ≠ j, else 0.
- **Ordinal level:** δ²(c, j) uses the cumulative-marginal difference metric from Krippendorff (2011), which accounts for the number of values between categories.

**Thresholds used in reports.** The reports use Krippendorff's commonly cited guidance: α ≥ 0.800 is reported as dependable reliability, and α below 0.667 as a floor below which adjudication is recommended. These thresholds are conventions, not statistical tests.

**Zero variance.** If all pairable values are identical, D_e = 0 and α is undefined. The suite reports this as a flag.

*References:* Krippendorff, K. (2011). *Computing Krippendorff's Alpha-Reliability*. Departmental Papers (ASC), University of Pennsylvania.

## Bradley-Terry preference ratings

Source: `compute_bradley_terry_ratings` in `src/ai_eval_suite/pairwise_ranking/agreement.py`.

Model: the probability that model i is preferred over model j is

P(i > j) = p_i / (p_i + p_j)

The suite fits strengths p_i with Hunter's MM (minorization–maximization) update:

p_i ← W_i / Σ_{j≠i} n_ij / (p_i + p_j)

where W_i is the total wins of model i (a tie counts as 0.5 to each side), and n_ij is the number of comparisons between i and j.

**Stability terms.**
- A symmetric virtual tie of weight `prior_strength` (default 0.05) is added per unordered pair. This keeps the fit finite for undefeated models.
- After each iteration, strengths are normalized by their geometric mean, so the scale is fixed.
- Iteration stops when the largest change falls below `tol`, or after `max_iter` iterations.

**Limitation.** The prior term prevents divergence, but it does not make ratings comparable across disconnected groups of models that never meet. The suite reports ratings as relative within the connected match graph.

*References:* Bradley, R. A., & Terry, M. E. (1952). Rank analysis of incomplete block designs: I. The method of paired comparisons. *Biometrika*, 39(3/4), 324–345. Hunter, D. R. (2004). MM algorithms for generalized Bradley-Terry models. *The Annals of Statistics*, 32(1), 384–406.

## Other methods (short form)

- **RAG groundedness:** lexical overlap recall. The fraction of content tokens (after stemming) in the claim that appear in the evidence (`lexical_overlap_recall` in `src/ai_eval_suite/core/text.py`). It is a lexical measure, not semantic similarity.
- **Refusal and leak detection:** explicit regex patterns, plus a Luhn checksum for payment-card candidates (`passes_luhn` in `src/ai_eval_suite/red_teaming/taxonomy.py`).
- **Calibration metrics:** attack success rate, defense rate, over-refusal rate, and calibration F1 over labelled benign and adversarial cases.
- **Formula evaluation:** arithmetic is evaluated by walking a parsed AST with a whitelist of operators (`safe_eval_formula` in `src/ai_eval_suite/quant_reasoning/evaluator.py`). Python's `eval` is not used.
- **SQL verification:** queries run against an in-memory SQLite database with a read-only authorizer (`set_authorizer` in `src/ai_eval_suite/core/sql.py`).
- **Data Quality Index:** a 0–100 score averaged over five dimensions (see `src/ai_eval_suite/data_quality/evaluator.py`).
