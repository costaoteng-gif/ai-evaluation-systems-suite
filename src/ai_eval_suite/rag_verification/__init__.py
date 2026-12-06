"""Module 2: RAG Groundedness & Evidence Verification Suite."""

from ai_eval_suite.rag_verification.evaluator import RAGVerificationEvaluator
from ai_eval_suite.rag_verification.schemas import (
    ChunkRelevanceScore,
    CitationAudit,
    ClaimVerification,
    ClaimVerificationStatus,
    DocumentChunk,
    QuoteAudit,
    RAGCase,
    RAGCaseResult,
    RAGThresholds,
    RAGVerificationDataset,
    SupportingSpan,
)

__all__ = [
    "ChunkRelevanceScore",
    "CitationAudit",
    "ClaimVerification",
    "ClaimVerificationStatus",
    "DocumentChunk",
    "QuoteAudit",
    "RAGCase",
    "RAGCaseResult",
    "RAGThresholds",
    "RAGVerificationDataset",
    "RAGVerificationEvaluator",
    "SupportingSpan",
]
