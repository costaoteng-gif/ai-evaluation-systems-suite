# AI Evaluation & Red-Teaming Systems Suite

An enterprise-grade monorepo designed for rigorous AI model evaluation, RLHF preference ranking, automated safety red-teaming, and RAG faithfulness verification.

## Core Modules
- **RLHF Ranking Engine:** Bradley-Terry preference optimization via Maximum Likelihood Estimation.
- **Red-Teaming Scanner:** Asynchronous OWASP LLM vulnerability detection.
- **RAG Verification Pipeline:** Automated context groundedness and faithfulness auditing.
- **QA & Reliability Metrics:** Cohen and Fleiss Kappa inter-rater agreement calculators.

## Testing
Run the comprehensive verification test suite with:
```bash
pytest
