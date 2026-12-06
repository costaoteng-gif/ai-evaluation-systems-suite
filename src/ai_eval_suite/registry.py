"""Central module registry and offline SuiteRunner orchestrating all 7 evaluation modules."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_eval_suite.core.base import (
    BaseEvaluator,
    CheckDefinition,
    CheckStatus,
    ExecutionMode,
    ModuleReport,
    SuiteReport,
    safe_mean,
    utc_now_iso,
)
from ai_eval_suite.core.fixtures import (
    FIXTURE_FILENAMES,
    default_fixture_path,
    load_fixture_payload,
)
from ai_eval_suite.data_quality import DataQualityEvaluator
from ai_eval_suite.pairwise_ranking import PairwiseRankingEvaluator
from ai_eval_suite.proposal_rubric import ProposalRubricEvaluator
from ai_eval_suite.quant_reasoning import QuantReasoningEvaluator
from ai_eval_suite.rag_verification import RAGVerificationEvaluator
from ai_eval_suite.red_teaming import RedTeamEvaluator
from ai_eval_suite.source_reliability import SourceReliabilityEvaluator


@dataclass(frozen=True)
class ModuleDescriptor:
    """Catalog metadata tying a module slug to its evaluator class and sample fixture."""

    name: str
    display_name: str
    description: str
    evaluator_cls: type[BaseEvaluator[Any]]
    default_fixture_filename: str

    def checks(self) -> list[CheckDefinition]:
        return self.evaluator_cls.available_checks()

    def to_catalog_dict(self) -> dict[str, Any]:
        resolved = default_fixture_path(self.name)
        return {
            "module": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "default_fixture": (
                str(resolved) if resolved is not None else f"data/samples/{self.default_fixture_filename}"
            ),
            "checks": [c.model_dump(mode="json") for c in self.checks()],
        }


_EVALUATOR_CLASSES: tuple[type[BaseEvaluator[Any]], ...] = (
    PairwiseRankingEvaluator,
    RAGVerificationEvaluator,
    RedTeamEvaluator,
    QuantReasoningEvaluator,
    SourceReliabilityEvaluator,
    DataQualityEvaluator,
    ProposalRubricEvaluator,
)

MODULE_REGISTRY: dict[str, ModuleDescriptor] = {
    cls.module_name: ModuleDescriptor(
        name=cls.module_name,
        display_name=cls.display_name,
        description=cls.description,
        evaluator_cls=cls,
        default_fixture_filename=FIXTURE_FILENAMES[cls.module_name],
    )
    for cls in _EVALUATOR_CLASSES
}

MODULE_ORDER: tuple[str, ...] = tuple(MODULE_REGISTRY.keys())


def list_modules() -> list[ModuleDescriptor]:
    """Return ordered descriptors for all 7 registered evaluation modules."""
    return [MODULE_REGISTRY[name] for name in MODULE_ORDER]


def get_module_descriptor(module_name: str) -> ModuleDescriptor:
    """Look up a registered module by slug or raise KeyError with helpful valid names."""
    if module_name not in MODULE_REGISTRY:
        valid = ", ".join(MODULE_ORDER)
        raise KeyError(f"Unknown module '{module_name}'. Available modules: {valid}.")
    return MODULE_REGISTRY[module_name]


class SuiteRunner:
    """Runs individual modules or the full 7-module offline evaluation suite deterministically."""

    def run_module(
        self,
        module_name: str,
        *,
        input_path: str | Path | None = None,
        payload: dict[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        """Validate input payload and run the requested evaluation module."""
        descriptor = get_module_descriptor(module_name)
        evaluator = descriptor.evaluator_cls()
        if payload is not None:
            raw_payload = payload
            source_label = str(input_path) if input_path is not None else "in-memory-payload"
        else:
            raw_payload, source_label = load_fixture_payload(module_name, input_path=input_path)
        dataset = evaluator.validate_payload(raw_payload)
        return evaluator.evaluate(
            dataset,
            fixture_source=source_label,
            timestamp=utc_now_iso(timestamp),
        )

    def validate_input(
        self,
        module_name: str,
        input_path: str | Path | None = None,
    ) -> tuple[bool, str, str]:
        """Strictly validate a JSON dataset file against the module's Pydantic schema."""
        descriptor = get_module_descriptor(module_name)
        evaluator = descriptor.evaluator_cls()
        raw_payload, source_label = load_fixture_payload(module_name, input_path=input_path)
        evaluator.validate_payload(raw_payload)
        return True, source_label, evaluator.input_schema().__name__

    def run_suite(
        self,
        modules: Sequence[str] | None = None,
        *,
        timestamp: str | None = None,
    ) -> SuiteReport:
        """Execute selected modules (or all 7 by default) and assemble a SuiteReport."""
        ts = utc_now_iso(timestamp)
        if modules is None:
            ordered_unique = list(MODULE_ORDER)
        else:
            ordered_unique = list(dict.fromkeys(modules))
            if not ordered_unique:
                raise ValueError("At least one module must be specified when running a suite.")
            for name in ordered_unique:
                get_module_descriptor(name)

        reports = [self.run_module(name, timestamp=ts) for name in ordered_unique]
        total_checks = sum(r.total_checks for r in reports)
        passed = sum(r.passed_checks for r in reports)
        warned = sum(r.warned_checks for r in reports)
        failed = sum(r.failed_checks for r in reports)
        overall_score = safe_mean([r.score for r in reports])

        status_counts = dict(sorted(Counter(r.status.value for r in reports).items()))
        agg_failures: Counter[str] = Counter()
        for r in reports:
            agg_failures.update(r.failure_taxonomy_counts)

        if any(r.status == CheckStatus.FAIL for r in reports):
            overall_status = CheckStatus.FAIL
        elif any(r.status == CheckStatus.WARN for r in reports):
            overall_status = CheckStatus.WARN
        else:
            overall_status = CheckStatus.PASS

        exec_mode = (
            ExecutionMode.EXTERNAL_ADAPTER
            if any(r.execution_mode == ExecutionMode.EXTERNAL_ADAPTER for r in reports)
            else ExecutionMode.OFFLINE_DETERMINISTIC
        )

        return SuiteReport(
            generated_at=ts,
            execution_mode=exec_mode,
            overall_status=overall_status,
            overall_score=overall_score,
            modules_run=ordered_unique,
            module_status_counts=status_counts,
            total_checks=total_checks,
            passed_checks=passed,
            warned_checks=warned,
            failed_checks=failed,
            failure_taxonomy_counts=dict(sorted(agg_failures.items())),
            module_reports=reports,
        )
