# Structured Proposal & Executive Deliverable Rubric Evaluator (`proposal_rubric`)

- **Status:** `WARN`
- **Score:** `0.6745` (67.5%)
- **Checks:** `6` passed / `2` warned / `4` failed (total `12`)
- **Execution Mode:** `offline_deterministic`
- **Generated At:** `2026-12-06T00:00:00Z`
- **Fixture Source:** `/home/claude/costaoteng-gif/ai-evaluation-systems-suite/data/samples/proposal_rubric_samples.json`
- **Synthetic Data Notice:** SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation and testing. Contains no real individuals, secrets, credentials, or confidential data.

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| `calibration_accuracy` | 1 |
| `do_not_submit_count` | 1 |
| `major_revisions_count` | 0 |
| `mean_normalized_score` | 0.6745 |
| `mean_score_out_of_5` | 3.37 |
| `minor_revisions_count` | 1 |
| `p0_blocker_items` | 9 |
| `ready_for_submission_count` | 1 |
| `top_proposal_id` | PROP-001 |
| `total_proposals` | 3 |
| `total_revision_items` | 27 |
| `total_rfps` | 1 |

## Failure Taxonomy Breakdown

| Failure Code | Count |
| :--- | ---: |
| `BUDGET_CAP_EXCEEDED` | 1 |
| `HIGH_BUZZWORD_DENSITY` | 1 |
| `LOW_CLARITY` | 1 |
| `MISSING_MUST_HAVE_REQUIREMENT` | 1 |
| `MISSING_REQUIRED_SECTION` | 1 |
| `MISSING_REQUIREMENT_QUANTIFICATION` | 1 |
| `MISSING_STRUCTURED_ARTIFACTS` | 1 |
| `POOR_SECTION_ORDER` | 1 |
| `THIN_SECTION` | 2 |
| `TIMELINE_EXCEEDED` | 1 |
| `UNBALANCED_SECTIONS` | 1 |
| `UNRESOLVED_PLACEHOLDER` | 1 |

## Calibration & Audit Notes

- Scored 3 proposal(s) across 1 RFP brief(s). Top-ranked: PROP-001 (Keystone Analytics Partners (Synthetic), 4.86/5.00, ready_for_submission).
- Generated 27 prioritized revision item(s) including 9 P0 blocker(s).
- Readiness gate calibration: 3/3 (100.0%).

## Check Results

| Item | Check | Status | Score | Severity | Failure Codes | Summary |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `PROP-001` | `PROP-CLARITY` | `PASS` | 0.956 | `info` | - | clarity: 4.78/5.00 (95.6%) — meets rubric bar. |
| `PROP-001` | `PROP-COMPLETENESS` | `PASS` | 1.000 | `info` | - | completeness: 5.00/5.00 (100.0%) — meets rubric bar. |
| `PROP-001` | `PROP-STRUCTURE` | `PASS` | 1.000 | `info` | - | structure: 5.00/5.00 (100.0%) — meets rubric bar. |
| `PROP-001` | `PROP-ALIGNMENT` | `PASS` | 0.943 | `info` | - | rfp_alignment: 4.72/5.00 (94.3%) — meets rubric bar. |
| `PROP-002` | `PROP-CLARITY` | `PASS` | 0.951 | `info` | - | clarity: 4.76/5.00 (95.1%) — meets rubric bar. |
| `PROP-002` | `PROP-COMPLETENESS` | `WARN` | 0.924 | `medium` | `THIN_SECTION` | completeness: 4.62/5.00 (92.4%) — gaps: Thin section(s) below 25 words: risk_mitigation, success_metrics. |
| `PROP-002` | `PROP-STRUCTURE` | `PASS` | 0.950 | `info` | - | structure: 4.75/5.00 (95.0%) — meets rubric bar. |
| `PROP-002` | `PROP-ALIGNMENT` | `WARN` | 0.743 | `medium` | - | rfp_alignment: 3.71/5.00 (74.3%) — meets rubric bar. |
| `PROP-003` | `PROP-CLARITY` | `FAIL` | 0.264 | `critical` | `HIGH_BUZZWORD_DENSITY`, `LOW_CLARITY`, `UNRESOLVED_PLACEHOLDER` | clarity: 1.32/5.00 (26.4%) — gaps: High vague buzzword density (13 hit(s): best-in-class, cutting-edge, disruptive innovation, game-changing, holistic approach).; Unresolved placeholder text detected: ['TBD', 'TODO', '[CLIENT NAME]', '[INSERT PRICE]']. |
| `PROP-003` | `PROP-COMPLETENESS` | `FAIL` | 0.258 | `high` | `MISSING_REQUIRED_SECTION`, `THIN_SECTION` | completeness: 1.29/5.00 (25.8%) — gaps: Missing 6 required section(s): problem_understanding, deliverables, timeline, team_governance, risk_mitigation, success_metrics.; Thin section(s) below 25 words: executive_summary, pricing_budget. |
| `PROP-003` | `PROP-STRUCTURE` | `FAIL` | 0.197 | `high` | `MISSING_STRUCTURED_ARTIFACTS`, `POOR_SECTION_ORDER`, `UNBALANCED_SECTIONS` | structure: 0.98/5.00 (19.7%) — gaps: Does not open with the Executive Summary.; Section ordering diverges from logical RFP sequence (concordance=0.33).; Lacks scannable formatting artifacts (bulleted lists, numbered phases, or summary tables).; Unbalanced section distribution (largest section holds 59% of words). |
| `PROP-003` | `PROP-ALIGNMENT` | `FAIL` | 0.000 | `critical` | `BUDGET_CAP_EXCEEDED`, `MISSING_MUST_HAVE_REQUIREMENT`, `MISSING_REQUIREMENT_QUANTIFICATION`, `TIMELINE_EXCEEDED` | rfp_alignment: 0.00/5.00 (0.0%) — gaps: Must-have requirement gaps: 4 missing, 0 partial.; Proposed budget exceeds the client RFP ceiling.; Proposed delivery schedule exceeds the client deadline. |
