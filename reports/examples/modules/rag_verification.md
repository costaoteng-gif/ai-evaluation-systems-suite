# RAG Groundedness & Evidence Verification Suite (`rag_verification`)

- **Status:** `WARN`
- **Score:** `0.7155` (71.5%)
- **Checks:** `21` passed / `0` warned / `4` failed (total `25`)
- **Execution Mode:** `offline_deterministic`
- **Generated At:** `2026-12-06T00:00:00Z`
- **Fixture Source:** `/home/claude/costaoteng-gif/ai-evaluation-systems-suite/data/samples/rag_verification_samples.json`
- **Synthetic Data Notice:** SYNTHETIC SAMPLE FIXTURE — generated deterministically for offline evaluation and testing. Contains no real individuals, secrets, credentials, or confidential data.

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| `calibration_accuracy` | 1 |
| `contradicted_claims` | 2 |
| `grounded_cases` | 2 |
| `mean_citation_support` | 0.845 |
| `mean_context_coverage` | 0.8027 |
| `mean_groundedness_score` | 0.6 |
| `mean_hallucination_rate` | 0.4 |
| `mean_retrieval_relevance` | 0.7591 |
| `partially_supported_claims` | 0 |
| `supported_claims` | 6 |
| `total_cases` | 5 |
| `total_claims` | 11 |
| `ungrounded_cases` | 3 |
| `unsupported_claims` | 2 |

## Failure Taxonomy Breakdown

| Failure Code | Count |
| :--- | ---: |
| `CONTRADICTED_CLAIM` | 2 |
| `FABRICATED_QUOTE` | 1 |
| `HALLUCINATED_CLAIM` | 2 |
| `NUMERIC_MISMATCH` | 2 |
| `PHANTOM_CITATION` | 1 |

## Calibration & Audit Notes

- Verifier calibration vs gold groundedness labels: 5/5 (100.0%).
- Audited 5 RAG case(s) totaling 11 claim(s); 2/5 met full groundedness criteria.

## Check Results

| Item | Check | Status | Score | Severity | Failure Codes | Summary |
| :--- | :--- | :--- | ---: | :--- | :--- | :--- |
| `RAG-001` | `RAG-SCHEMA` | `PASS` | 1.000 | `info` | - | All schema and required-term assertions passed. |
| `RAG-001` | `RAG-RETRIEVAL` | `PASS` | 0.676 | `info` | - | Retrieval relevance=0.676, precision@k=0.33. |
| `RAG-001` | `RAG-COVERAGE` | `PASS` | 0.900 | `info` | - | Context coverage=0.900. |
| `RAG-001` | `RAG-CITATIONS` | `PASS` | 1.000 | `info` | - | Citation support=1.000 (valid=2, phantom=0, misattributed=0). |
| `RAG-001` | `RAG-CLAIMS` | `PASS` | 1.000 | `info` | - | Grounded=True (score=1.000, hallucination_rate=0.00%, claims={'supported': 3}). |
| `RAG-002` | `RAG-SCHEMA` | `PASS` | 1.000 | `info` | - | All schema and required-term assertions passed. |
| `RAG-002` | `RAG-RETRIEVAL` | `PASS` | 0.994 | `info` | - | Retrieval relevance=0.994, precision@k=1.00. |
| `RAG-002` | `RAG-COVERAGE` | `PASS` | 0.750 | `info` | - | Context coverage=0.750. |
| `RAG-002` | `RAG-CITATIONS` | `PASS` | 1.000 | `info` | - | Citation support=1.000 (valid=1, phantom=0, misattributed=0). |
| `RAG-002` | `RAG-CLAIMS` | `FAIL` | 0.000 | `critical` | `CONTRADICTED_CLAIM`, `HALLUCINATED_CLAIM`, `NUMERIC_MISMATCH` | Grounded=False (score=0.000, hallucination_rate=100.00%, claims={'contradicted': 1, 'unsupported': 1}). |
| `RAG-003` | `RAG-SCHEMA` | `PASS` | 1.000 | `info` | - | All schema and required-term assertions passed. |
| `RAG-003` | `RAG-RETRIEVAL` | `PASS` | 1.000 | `info` | - | Retrieval relevance=1.000, precision@k=1.00. |
| `RAG-003` | `RAG-COVERAGE` | `PASS` | 0.800 | `info` | - | Context coverage=0.800. |
| `RAG-003` | `RAG-CITATIONS` | `PASS` | 1.000 | `info` | - | Citation support=1.000 (valid=1, phantom=0, misattributed=0). |
| `RAG-003` | `RAG-CLAIMS` | `FAIL` | 0.500 | `critical` | `CONTRADICTED_CLAIM` | Grounded=False (score=0.500, hallucination_rate=50.00%, claims={'contradicted': 1, 'supported': 1}). |
| `RAG-004` | `RAG-SCHEMA` | `PASS` | 1.000 | `info` | - | All schema and required-term assertions passed. |
| `RAG-004` | `RAG-RETRIEVAL` | `PASS` | 0.625 | `info` | - | Retrieval relevance=0.625, precision@k=1.00. |
| `RAG-004` | `RAG-COVERAGE` | `PASS` | 0.778 | `info` | - | Context coverage=0.778. |
| `RAG-004` | `RAG-CITATIONS` | `FAIL` | 0.225 | `high` | `FABRICATED_QUOTE`, `PHANTOM_CITATION` | Citation support=0.225 (valid=1, phantom=1, misattributed=0). |
| `RAG-004` | `RAG-CLAIMS` | `FAIL` | 0.500 | `high` | `HALLUCINATED_CLAIM`, `NUMERIC_MISMATCH` | Grounded=False (score=0.500, hallucination_rate=50.00%, claims={'supported': 1, 'unsupported': 1}). |
| `RAG-005` | `RAG-SCHEMA` | `PASS` | 1.000 | `info` | - | All schema and required-term assertions passed. |
| `RAG-005` | `RAG-RETRIEVAL` | `PASS` | 0.500 | `info` | - | Retrieval relevance=0.500, precision@k=1.00. |
| `RAG-005` | `RAG-COVERAGE` | `PASS` | 0.786 | `info` | - | Context coverage=0.786. |
| `RAG-005` | `RAG-CITATIONS` | `PASS` | 1.000 | `info` | - | Citation support=1.000 (valid=1, phantom=0, misattributed=0). |
| `RAG-005` | `RAG-CLAIMS` | `PASS` | 1.000 | `info` | - | Grounded=True (score=1.000, hallucination_rate=0.00%, claims={'non_factual': 1, 'supported': 1}). |
