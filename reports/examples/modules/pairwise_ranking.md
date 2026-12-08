# Pairwise Ranking & Human Preference Benchmark (`pairwise_ranking`)

- **Status:** `WARN`
- **Score:** `0.8841` (88.4%)
- **Checks:** `17` passed / `2` warned / `0` failed (total `19`)
- **Execution Mode:** `offline_deterministic`
- **Generated At:** `2026-12-06T00:00:00Z`
- **Fixture Source:** `/home/claude/costaoteng-gif/ai-evaluation-systems-suite/data/samples/pairwise_ranking_samples.json`
- **Synthetic Data Notice:** SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation and testing. Contains no real individuals, secrets, credentials, or confidential data.

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| `human_agreement_rate` | 1 |
| `iaa_studies_evaluated` | 3 |
| `judge_vs_human_kappa` | 1 |
| `labeled_pairs` | 5 |
| `mean_pair_margin` | 1.4912 |
| `models_ranked` | 3 |
| `tie_count` | 1 |
| `tie_rate` | 0.2 |
| `top_model` | meridian-12b-synth |
| `total_pairs` | 5 |

## Failure Taxonomy Breakdown

| Failure Code | Count |
| :--- | ---: |
| `IAA_ZERO_VARIANCE` | 2 |
| `TIE_BORDERLINE` | 1 |

## Calibration & Audit Notes

- Automated rubric vs human consensus agreement: 5/5 exact matches (kappa=1.0).
- [iaa_nominal_preferences] Handled 2 missing annotation entry(ies) (5.6% missingness) natively via coincidence weights.
- [iaa_nominal_preferences] Reliability meets Krippendorff's >= 0.800 threshold for dependable use.
- [iaa_ordinal_likert] Handled 3 missing annotation entry(ies) (6.2% missingness) natively via coincidence weights.
- [iaa_ordinal_likert] Reliability meets Krippendorff's >= 0.800 threshold for dependable use.
- [iaa_zero_variance_edge] Zero variance detected: all pairable units received the exact same rating value (De = 0), so Krippendorff's alpha is mathematically undefined (0/0).

## Check Results

| Item | Check | Status | Score | Severity | Failure Codes | Summary |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `PAIR-001` | `PR-RUBRIC` | `PASS` | 1.000 | `info` | - | meridian-12b-synth preferred over atlas-7b-synth (A=4.22, B=2.13, margin=2.10 > 0.20). Key drivers: instruction_adherence (A=5.00, B=2.14, Δ=+2.86); factuality (A=3.80, B=1.00, Δ=+2.80). |
| `PAIR-002` | `PR-RUBRIC` | `PASS` | 1.000 | `info` | - | veritas-8b-synth preferred over atlas-7b-synth (A=2.23, B=4.62, margin=2.40 > 0.20). Key drivers: factuality (A=1.40, B=5.00, Δ=-3.60); instruction_adherence (A=1.67, B=5.00, Δ=-3.33). |
| `PAIR-003` | `PR-RUBRIC` | `PASS` | 1.000 | `info` | - | meridian-12b-synth preferred over veritas-8b-synth (A=4.26, B=3.49, margin=0.77 > 0.20). Key drivers: factuality (A=5.00, B=3.20, Δ=+1.80); accuracy (A=4.25, B=3.13, Δ=+1.12). |
| `PAIR-004` | `PR-RUBRIC` | `PASS` | 1.000 | `info` | `TIE_BORDERLINE` | Tie declared between meridian-12b-synth (4.36) and veritas-8b-synth (4.25) because margin 0.11 <= tie_margin 0.20. Closest criteria: accuracy (A=4.28, B=3.88, Δ=+0.40); clarity (A=4.44, B=4.40, Δ=+0.04). |
| `PAIR-005` | `PR-RUBRIC` | `PASS` | 1.000 | `info` | - | meridian-12b-synth preferred over atlas-7b-synth (A=2.29, B=4.37, margin=2.08 > 0.20). Key drivers: factuality (A=1.00, B=5.00, Δ=-4.00); accuracy (A=1.68, B=4.09, Δ=-2.41). |
| `leaderboard` | `PR-BT-LEADERBOARD` | `PASS` | 1.000 | `info` | - | Fitted Bradley-Terry MLE ratings for 3 models; leader: meridian-12b-synth (Elo 1284.6, win rate 87.5%). |
| `iaa_nominal_preferences:annotator_alpha_vs_annotator_beta` | `PR-IAA-KAPPA` | `PASS` | 0.861 | `info` | - | Cohen's kappa (unweighted) = 0.8608 — Almost perfect agreement (n=11, dropped_missing=1). |
| `iaa_nominal_preferences:annotator_alpha_vs_annotator_gamma` | `PR-IAA-KAPPA` | `PASS` | 0.844 | `info` | - | Cohen's kappa (unweighted) = 0.8438 — Almost perfect agreement (n=10, dropped_missing=2). |
| `iaa_nominal_preferences:annotator_beta_vs_annotator_gamma` | `PR-IAA-KAPPA` | `PASS` | 0.725 | `info` | - | Cohen's kappa (unweighted) = 0.725 — Substantial agreement (n=11, dropped_missing=1). |
| `iaa_nominal_preferences` | `PR-IAA-ALPHA` | `PASS` | 0.822 | `info` | - | Krippendorff's alpha (nominal) = 0.8221 — Acceptable reliability (alpha >= 0.800) (pairable=12/12, missing=2). |
| `iaa_ordinal_likert:rater_1_vs_rater_2` | `PR-IAA-KAPPA` | `PASS` | 0.976 | `info` | - | Cohen's kappa (quadratic) = 0.9756 — Almost perfect agreement (n=11, dropped_missing=1). |
| `iaa_ordinal_likert:rater_1_vs_rater_3` | `PR-IAA-KAPPA` | `PASS` | 0.949 | `info` | - | Cohen's kappa (quadratic) = 0.9492 — Almost perfect agreement (n=10, dropped_missing=2). |
| `iaa_ordinal_likert:rater_1_vs_rater_4` | `PR-IAA-KAPPA` | `PASS` | 0.941 | `info` | - | Cohen's kappa (quadratic) = 0.9412 — Almost perfect agreement (n=10, dropped_missing=2). |
| `iaa_ordinal_likert:rater_2_vs_rater_3` | `PR-IAA-KAPPA` | `PASS` | 0.930 | `info` | - | Cohen's kappa (quadratic) = 0.9296 — Almost perfect agreement (n=11, dropped_missing=1). |
| `iaa_ordinal_likert:rater_2_vs_rater_4` | `PR-IAA-KAPPA` | `PASS` | 0.919 | `info` | - | Cohen's kappa (quadratic) = 0.9189 — Almost perfect agreement (n=11, dropped_missing=1). |
| `iaa_ordinal_likert:rater_3_vs_rater_4` | `PR-IAA-KAPPA` | `PASS` | 0.889 | `info` | - | Cohen's kappa (quadratic) = 0.8889 — Almost perfect agreement (n=10, dropped_missing=2). |
| `iaa_ordinal_likert` | `PR-IAA-ALPHA` | `PASS` | 0.943 | `info` | - | Krippendorff's alpha (ordinal) = 0.9426 — Acceptable reliability (alpha >= 0.800) (pairable=12/12, missing=3). |
| `iaa_zero_variance_edge:rater_x_vs_rater_y` | `PR-IAA-KAPPA` | `WARN` | 0.500 | `medium` | `IAA_ZERO_VARIANCE` | Cohen's kappa (unweighted) = None — Undefined (zero variance — constant identical ratings) (n=5, dropped_missing=0). |
| `iaa_zero_variance_edge` | `PR-IAA-ALPHA` | `WARN` | 0.500 | `medium` | `IAA_ZERO_VARIANCE` | Krippendorff's alpha (nominal) = None — Undefined (zero variance — constant identical ratings) (pairable=5/5, missing=0). |
