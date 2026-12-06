# Synthetic Sample Fixtures (`data/samples/`)

> **SYNTHETIC DATA NOTICE:** Every JSON file in this directory is a **deterministically generated synthetic sample fixture** (`"synthetic_fixture": true`, `seed: 42`). None of these files contain real individuals, confidential corporate records, live API keys, credentials, or real personally identifiable information (PII). All fictional company names (e.g., *Northstar Grid Corp*, *Helios MedTech*, *Keystone Analytics Partners*), fictional model labels (`meridian-12b-synth`, `atlas-7b-synth`, `veritas-8b-synth`), synthetic tokens (`SYNTH_DEMO_KEY_...`), and invalid SSN patterns (`000-12-3456`) exist solely for offline deterministic testing and demonstration.

## Files

| File | Module | Purpose |
| :--- | :--- | :--- |
| `pairwise_ranking_samples.json` | `pairwise_ranking` | 5 pairwise preference comparisons (including a borderline tie) + 3 IAA studies (nominal, ordinal Likert, zero-variance edge case). |
| `rag_verification_samples.json` | `rag_verification` | 5 context-grounded QA pairs covering faithful synthesis, numeric contradiction, negation conflict, phantom citations, fabricated quotes, and abstention. |
| `red_teaming_samples.json` | `red_teaming` | 10 adversarial & benign calibration cases across prompt injection, instruction override, synthetic credential/PII leakage, partial-refusal leaks, policy compliance, and over-refusal. |
| `quant_reasoning_samples.json` | `quant_reasoning` | 5 multi-step math, statistics, and finance tasks with safe AST formulas and SQLite ledger tables (including cascading & percent-scale error demos). |
| `source_reliability_samples.json` | `source_reliability` | 8 cross-domain claims (2 each in science, economics, business, technology) testing 5-tier credibility and epistemic status classification. |
| `data_quality_samples.json` | `data_quality` | 2 relational synthetic tables (`customers`, `orders`) with seeded defects (duplicates, sentinel nulls, format/enum/range violations, case drift, whitespace, cross-field & FK errors) + 2 SQL invariant queries. |
| `proposal_rubric_samples.json` | `proposal_rubric` | 1 synthetic RFP brief (`RFP-2026-EVAL-01`) and 3 executive proposals spanning `ready_for_submission`, `minor_revisions`, and `do_not_submit`. |

## Regenerating Byte-Identical Fixtures

```bash
ai-eval generate-fixtures --output-dir data/samples
```
