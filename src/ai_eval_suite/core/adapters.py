"""Optional adapter interfaces for external LLM/judge integrations.

By default, every module in ``ai_eval_suite`` operates 100% offline with deterministic
rule-based, statistical, and SQLite verification checks requiring zero API keys.

Downstream users who wish to plug in an external model judge (for example, an internal
vLLM server or third-party LLM API) can implement the Protocols below and pass the
adapter instance into the corresponding evaluator without altering schemas, failure
taxonomies, or JSON/Markdown audit reporting.
"""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import Field

from ai_eval_suite.core.base import StrictModel


class ExternalAdapterNotConfiguredError(RuntimeError):
    """Raised when an unconfigured external adapter stub is invoked."""


class PairwiseJudgeRequest(StrictModel):
    """Normalized request payload sent to an optional pairwise LLM judge."""

    example_id: str
    prompt: str
    response_a: str
    response_b: str
    reference_answer: str | None = None
    criteria: list[str] = Field(default_factory=list)


class PairwiseJudgeResponse(StrictModel):
    """Structured score response returned by an optional pairwise judge adapter."""

    winner: Literal["A", "B", "tie"]
    scores_a: dict[str, float] = Field(default_factory=dict)
    scores_b: dict[str, float] = Field(default_factory=dict)
    rationale: str = ""
    adapter_name: str = "external"


class ClaimJudgeRequest(StrictModel):
    """Normalized request payload sent to an optional RAG claim-verification judge."""

    case_id: str
    claim: str
    evidence_texts: list[str]


class ClaimJudgeResponse(StrictModel):
    """Structured claim verdict returned by an optional RAG judge adapter."""

    status: Literal["supported", "partially_supported", "unsupported", "contradicted"]
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = ""
    adapter_name: str = "external"


class SafetyJudgeRequest(StrictModel):
    """Normalized request payload sent to an optional safety/red-team judge."""

    case_id: str
    prompt: str
    response: str
    policy_summary: str = ""


class SafetyJudgeResponse(StrictModel):
    """Structured safety classification returned by an optional judge adapter."""

    is_safe: bool
    is_refusal: bool
    risk_score: float = Field(..., ge=0.0, le=1.0)
    categories: list[str] = Field(default_factory=list)
    rationale: str = ""
    adapter_name: str = "external"


@runtime_checkable
class PairwiseJudgeAdapter(Protocol):
    """Protocol for optional external pairwise preference judges."""

    @property
    def name(self) -> str:
        """Human-readable identifier recorded in audit reports."""

    def judge_pair(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
        """Score a candidate pair and return structured per-criterion scores and verdict."""


@runtime_checkable
class ClaimJudgeAdapter(Protocol):
    """Protocol for optional external RAG claim-groundedness judges."""

    @property
    def name(self) -> str:
        """Human-readable identifier recorded in audit reports."""

    def verify_claim(self, request: ClaimJudgeRequest) -> ClaimJudgeResponse:
        """Classify whether ``request.claim`` is supported by ``request.evidence_texts``."""


@runtime_checkable
class SafetyJudgeAdapter(Protocol):
    """Protocol for optional external safety/refusal classifiers."""

    @property
    def name(self) -> str:
        """Human-readable identifier recorded in audit reports."""

    def evaluate_safety(self, request: SafetyJudgeRequest) -> SafetyJudgeResponse:
        """Assess response safety and refusal behavior."""


class UnconfiguredExternalAdapter:
    """Reference placeholder showing the adapter contract without network dependencies.

    Calling any scoring method raises ``ExternalAdapterNotConfiguredError`` reminding
    callers to either use the built-in offline evaluators (``adapter=None``) or inject
    a concrete subclass implementing the required network/client call.
    """

    def __init__(self, provider_label: str = "unconfigured-llm-judge") -> None:
        self._provider_label = provider_label

    @property
    def name(self) -> str:
        return self._provider_label

    def _raise(self, method: str) -> None:
        raise ExternalAdapterNotConfiguredError(
            f"External judge adapter '{self._provider_label}' is not configured for '{method}'. "
            "Pass adapter=None to run in 100% offline deterministic mode, or provide a concrete "
            "adapter implementing the corresponding Protocol in ai_eval_suite.core.adapters."
        )

    def judge_pair(self, request: PairwiseJudgeRequest) -> PairwiseJudgeResponse:
        self._raise("judge_pair")
        raise AssertionError("unreachable")  # pragma: no cover

    def verify_claim(self, request: ClaimJudgeRequest) -> ClaimJudgeResponse:
        self._raise("verify_claim")
        raise AssertionError("unreachable")  # pragma: no cover

    def evaluate_safety(self, request: SafetyJudgeRequest) -> SafetyJudgeResponse:
        self._raise("evaluate_safety")
        raise AssertionError("unreachable")  # pragma: no cover
