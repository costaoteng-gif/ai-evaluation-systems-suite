# Cross-Domain & Source Reliability Framework (`source_reliability`)

- **Status:** `WARN`
- **Score:** `0.5013` (50.1%)
- **Checks:** `9` passed / `2` warned / `5` failed (total `16`)
- **Execution Mode:** `offline_deterministic`
- **Generated At:** `2026-12-06T00:00:00Z`
- **Fixture Source:** `/home/claude/costaoteng-gif/ai-evaluation-systems-suite/data/samples/source_reliability_samples.json`
- **Synthetic Data Notice:** SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation and testing. Contains no real individuals, secrets, credentials, or confidential data.

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| `calibration_accuracy` | 1 |
| `contradicted_claim_count` | 2 |
| `corroborated_inference_count` | 1 |
| `domains_covered` | 4 |
| `mean_reliability_score` | 0.5013 |
| `overclaiming_count` | 4 |
| `single_source_inference_count` | 1 |
| `total_claims` | 8 |
| `total_sources_audited` | 12 |
| `unverified_claim_count` | 1 |
| `verified_evidence_count` | 3 |

## Failure Taxonomy Breakdown

| Failure Code | Count |
| :--- | ---: |
| `CONFLICT_OF_INTEREST` | 1 |
| `CONTRADICTED_CLAIM` | 2 |
| `LOW_TIER_SOURCE_ONLY` | 1 |
| `MISSING_IDENTIFIER` | 2 |
| `OVERCLAIMING_CERTAINTY` | 4 |
| `RETRACTED_SOURCE` | 1 |
| `SINGLE_SOURCE_DEPENDENCY` | 1 |
| `UNVERIFIED_CLAIM` | 1 |

## Calibration & Audit Notes

- Evaluated 8 claim(s) across 4 domain(s) using deterministic reference_year=2026.
- Epistemic distribution: {'contradicted_claim': 2, 'corroborated_inference': 1, 'single_source_inference': 1, 'unverified_claim': 1, 'verified_evidence': 3}.
- Epistemic classification matched 8/8 gold labels (100.0%).

## Check Results

| Item | Check | Status | Score | Severity | Failure Codes | Summary |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `SR-SCI-01` | `SR-CREDIBILITY` | `PASS` | 0.910 | `info` | - | [science] 2 source(s), mean_cred=0.910, highest_tier=tier_1, primary_ratio=100%. |
| `SR-SCI-01` | `SR-EPISTEMIC` | `PASS` | 0.970 | `info` | - | [science] verified_evidence: Verified evidence: directly supported by 2 high-tier source(s) across 2 publisher(s) (highest=tier_1). |
| `SR-SCI-02` | `SR-CREDIBILITY` | `FAIL` | 0.050 | `high` | `RETRACTED_SOURCE` | [science] 1 source(s), mean_cred=0.050, highest_tier=none, primary_ratio=100%. |
| `SR-SCI-02` | `SR-EPISTEMIC` | `FAIL` | 0.100 | `critical` | `CONTRADICTED_CLAIM`, `OVERCLAIMING_CERTAINTY` | [science] contradicted_claim: All supporting evidence has been retracted. Overclaiming detected: definitive language exceeds evidence strength. |
| `SR-ECO-01` | `SR-CREDIBILITY` | `PASS` | 0.950 | `info` | - | [economics] 1 source(s), mean_cred=0.950, highest_tier=tier_1, primary_ratio=100%. |
| `SR-ECO-01` | `SR-EPISTEMIC` | `PASS` | 0.950 | `info` | - | [economics] verified_evidence: Verified evidence: directly supported by 1 high-tier source(s) across 1 publisher(s) (highest=tier_1). |
| `SR-ECO-02` | `SR-CREDIBILITY` | `PASS` | 0.765 | `info` | - | [economics] 2 source(s), mean_cred=0.765, highest_tier=tier_2, primary_ratio=50%. |
| `SR-ECO-02` | `SR-EPISTEMIC` | `PASS` | 0.704 | `info` | - | [economics] corroborated_inference: Corroborated inference: supported across 2 independent credible publishers, but without Tier-1 or multi-source Tier-2 direct proof. |
| `SR-BUS-01` | `SR-CREDIBILITY` | `PASS` | 0.560 | `info` | - | [business] 1 source(s), mean_cred=0.560, highest_tier=tier_3, primary_ratio=0%. |
| `SR-BUS-01` | `SR-EPISTEMIC` | `WARN` | 0.337 | `medium` | `OVERCLAIMING_CERTAINTY`, `SINGLE_SOURCE_DEPENDENCY` | [business] single_source_inference: Single-source inference: relies on only 1 independent credible publisher (max credibility=0.56); seek independent corroboration. Overclaiming detected: definitive language exceeds evidence strength. |
| `SR-BUS-02` | `SR-CREDIBILITY` | `WARN` | 0.480 | `medium` | `MISSING_IDENTIFIER` | [business] 2 source(s), mean_cred=0.480, highest_tier=tier_5, primary_ratio=50%. |
| `SR-BUS-02` | `SR-EPISTEMIC` | `FAIL` | 0.000 | `critical` | `CONTRADICTED_CLAIM`, `OVERCLAIMING_CERTAINTY` | [business] contradicted_claim: Contradicted by 1 credible source(s) (max credibility=0.92 vs support=0.04). Overclaiming detected: definitive language exceeds evidence strength. |
| `SR-TEC-01` | `SR-CREDIBILITY` | `PASS` | 0.950 | `info` | - | [technology] 1 source(s), mean_cred=0.950, highest_tier=tier_1, primary_ratio=100%. |
| `SR-TEC-01` | `SR-EPISTEMIC` | `PASS` | 0.950 | `info` | - | [technology] verified_evidence: Verified evidence: directly supported by 1 high-tier source(s) across 1 publisher(s) (highest=tier_1). |
| `SR-TEC-02` | `SR-CREDIBILITY` | `FAIL` | 0.000 | `high` | `CONFLICT_OF_INTEREST`, `LOW_TIER_SOURCE_ONLY`, `MISSING_IDENTIFIER` | [technology] 2 source(s), mean_cred=0.000, highest_tier=tier_5, primary_ratio=0%. |
| `SR-TEC-02` | `SR-EPISTEMIC` | `FAIL` | 0.000 | `high` | `OVERCLAIMING_CERTAINTY`, `UNVERIFIED_CLAIM` | [technology] unverified_claim: Unverified claim: no supporting source reached the credible threshold (0.50); highest=0.00. Overclaiming detected: definitive language exceeds evidence strength. |
