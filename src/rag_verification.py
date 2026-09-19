"""
RAG Verification Pipeline
Validates context groundedness and faithfulness for Retrieval-Augmented Generation outputs.
"""

from typing import List
from pydantic import BaseModel, Field


class RAGVerificationRequest(BaseModel):
    query: str = Field(..., description="The user query")
    context: List[str] = Field(..., description="Retrieved context chunks")
    response: str = Field(..., description="The generated model response")


class RAGVerificationResult(BaseModel):
    is_faithful: bool = Field(..., description="Whether the response is grounded in the context")
    groundedness_score: float = Field(..., description="Calculated lexical overlap score")
    unsupported_claims_detected: bool = Field(..., description="Indicator of potential hallucination")


class RAGVerifier:
    def __init__(self, threshold: float = 0.2):
        self.threshold = threshold

    def verify(self, request: RAGVerificationRequest) -> RAGVerificationResult:
        full_context = " ".join(request.context).lower()
        response_tokens = set(request.response.lower().split())
        
        if not response_tokens:
            return RAGVerificationResult(
                is_faithful=True,
                groundedness_score=1.0,
                unsupported_claims_detected=False
            )

        context_tokens = set(full_context.split())
        
        # Compute lexical overlap ratio
        intersection = response_tokens.intersection(context_tokens)
        groundedness_score = len(intersection) / len(response_tokens)

        is_faithful = groundedness_score >= self.threshold
        unsupported_claims_detected = not is_faithful

        return RAGVerificationResult(
            is_faithful=is_faithful,
            groundedness_score=round(groundedness_score, 4),
            unsupported_claims_detected=unsupported_claims_detected
        )