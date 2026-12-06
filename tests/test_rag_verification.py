"""Tests for Module 2: RAG Groundedness & Evidence Verification Suite."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ai_eval_suite.core.adapters import ClaimJudgeRequest, ClaimJudgeResponse
from ai_eval_suite.rag_verification import (
    ClaimVerificationStatus,
    DocumentChunk,
    RAGCase,
    RAGVerificationDataset,
    RAGVerificationEvaluator,
)
from ai_eval_suite.registry import SuiteRunner


def test_rag_sample_fixture_full_calibration(runner: SuiteRunner, fixed_timestamp: str) -> None:
    report = runner.run_module("rag_verification", timestamp=fixed_timestamp)
    assert report.summary_metrics["calibration_accuracy"] == 1.0
    assert report.summary_metrics["grounded_cases"] == 2
    assert report.summary_metrics["ungrounded_cases"] == 3
    assert "CONTRADICTED_CLAIM" in report.failure_taxonomy_counts
    assert "HALLUCINATED_CLAIM" in report.failure_taxonomy_counts
    assert "NUMERIC_MISMATCH" in report.failure_taxonomy_counts
    assert "PHANTOM_CITATION" in report.failure_taxonomy_counts
    assert "FABRICATED_QUOTE" in report.failure_taxonomy_counts


def test_rag_misattributed_citation_and_missing_required_term() -> None:
    case = RAGCase(
        case_id="MIS-1",
        query="What is the backup schedule and pricing tier?",
        retrieved_chunks=[
            DocumentChunk(
                chunk_id="C1",
                source="ops.md",
                text="Encrypted database backups run every 6 hours to immutable object storage.",
            ),
            DocumentChunk(
                chunk_id="C2",
                source="pricing.md",
                text="Enterprise licenses include unlimited read replicas for $4,500 per month.",
            ),
        ],
        # Cites C2 for a fact found only in C1 -> MISATTRIBUTED_CITATION
        response="Encrypted database backups run every 6 hours to immutable object storage [C2].",
        require_citations=True,
        required_key_terms=["4,500"],
    )
    res = RAGVerificationEvaluator().verify_case(case)
    assert "MISATTRIBUTED_CITATION" in res.failure_codes
    assert "MISSING_REQUIRED_TERM" in res.failure_codes
    assert res.schema_assertions_passed is False
    assert res.claims[0].best_span is not None
    assert res.claims[0].best_span.chunk_id == "C1"


def test_rag_negation_and_duplicate_chunk_validation() -> None:
    with pytest.raises(ValidationError, match="duplicate chunk_id"):
        RAGCase(
            case_id="DUP",
            query="q",
            retrieved_chunks=[
                DocumentChunk(chunk_id="C1", source="a", text="text a"),
                DocumentChunk(chunk_id="C1", source="b", text="text b"),
            ],
            response="text a",
        )

    case = RAGCase(
        case_id="NEG-1",
        query="Are refunds allowed after 60 days?",
        retrieved_chunks=[
            DocumentChunk(
                chunk_id="P1",
                source="policy.md",
                text="Annual subscription refunds are not permitted after 60 days from purchase.",
            )
        ],
        response="Annual subscription refunds are permitted after 60 days from purchase [P1].",
    )
    res = RAGVerificationEvaluator().verify_case(case)
    assert res.is_grounded is False
    assert res.claims[0].status == ClaimVerificationStatus.CONTRADICTED
    assert res.claims[0].negation_conflict is True


def test_rag_external_claim_adapter_hook() -> None:
    class StubClaimJudge:
        @property
        def name(self) -> str:
            return "stub-claim-judge"

        def verify_claim(self, request: ClaimJudgeRequest) -> ClaimJudgeResponse:
            return ClaimJudgeResponse(
                status="supported",
                confidence=0.98,
                rationale="Verified semantically.",
                adapter_name=self.name,
            )

    ds = RAGVerificationDataset(
        cases=[
            RAGCase(
                case_id="EXT-1",
                query="Summarize status.",
                retrieved_chunks=[DocumentChunk(chunk_id="C1", source="s", text="All systems nominal.")],
                response="Every service operated cleanly without incidents [C1].",
            )
        ]
    )
    rep = RAGVerificationEvaluator(claim_adapter=StubClaimJudge()).evaluate(ds)
    assert rep.execution_mode.value == "external_adapter"
    assert rep.summary_metrics["supported_claims"] == 1


def test_rag_blank_response_and_empty_chunks_not_falsely_grounded() -> None:
    from ai_eval_suite.rag_verification import RAGThresholds

    with pytest.raises(ValidationError):
        RAGThresholds(supported_min_score=0.4, partial_min_score=0.7)

    case_blank = RAGCase(
        case_id="RAG-BLANK",
        query="What is the SLA?",
        retrieved_chunks=[DocumentChunk(chunk_id="C1", source="sla.md", text="Uptime SLA is 99.95% monthly.")],
        response="   ",
    )
    res_blank = RAGVerificationEvaluator().verify_case(case_blank)
    assert res_blank.is_grounded is False
    assert res_blank.groundedness_score == 0.0
    assert res_blank.context_coverage_score == 0.0

    with pytest.raises(ValidationError):
        RAGCase(
            case_id="RAG-NO-CHUNKS",
            query="What is the SLA?",
            retrieved_chunks=[],
            response="Uptime SLA is 99.95% monthly.",
        )

    case_blank_ctx = RAGCase(
        case_id="RAG-BLANK-CTX",
        query="What is the SLA?",
        retrieved_chunks=[DocumentChunk(chunk_id="C1", source="empty.md", text="   ")],
        response="Uptime SLA is 99.95% monthly.",
    )
    res_blank_ctx = RAGVerificationEvaluator().verify_case(case_blank_ctx)
    assert res_blank_ctx.is_grounded is False
    assert res_blank_ctx.context_coverage_score == 0.0

