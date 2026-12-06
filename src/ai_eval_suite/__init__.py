"""AI Evaluation Systems Suite — 100% offline, deterministic evaluation package.

Exposes all 7 domain evaluators, core report/adapter models, synthetic fixture helpers,
and the unified ``SuiteRunner`` without requiring any external API keys.
"""

from ai_eval_suite.core.base import (
    SCHEMA_VERSION,
    SUITE_VERSION,
    BaseEvaluator,
    CheckDefinition,
    CheckResult,
    CheckStatus,
    ExecutionMode,
    FixtureMetadata,
    ModuleReport,
    Severity,
    SuiteReport,
)
from ai_eval_suite.core.fixtures import generate_sample_fixtures, load_fixture_payload
from ai_eval_suite.core.reporting import (
    render_json,
    render_markdown,
    write_report_files,
)
from ai_eval_suite.data_quality import DataQualityEvaluator
from ai_eval_suite.pairwise_ranking import PairwiseRankingEvaluator
from ai_eval_suite.proposal_rubric import ProposalRubricEvaluator
from ai_eval_suite.quant_reasoning import QuantReasoningEvaluator
from ai_eval_suite.rag_verification import RAGVerificationEvaluator
from ai_eval_suite.red_teaming import RedTeamEvaluator
from ai_eval_suite.registry import (
    MODULE_ORDER,
    MODULE_REGISTRY,
    ModuleDescriptor,
    SuiteRunner,
    get_module_descriptor,
    list_modules,
)
from ai_eval_suite.source_reliability import SourceReliabilityEvaluator

__version__ = SUITE_VERSION

__all__ = [
    "MODULE_ORDER",
    "MODULE_REGISTRY",
    "SCHEMA_VERSION",
    "SUITE_VERSION",
    "BaseEvaluator",
    "CheckDefinition",
    "CheckResult",
    "CheckStatus",
    "DataQualityEvaluator",
    "ExecutionMode",
    "FixtureMetadata",
    "ModuleDescriptor",
    "ModuleReport",
    "PairwiseRankingEvaluator",
    "ProposalRubricEvaluator",
    "QuantReasoningEvaluator",
    "RAGVerificationEvaluator",
    "RedTeamEvaluator",
    "Severity",
    "SourceReliabilityEvaluator",
    "SuiteReport",
    "SuiteRunner",
    "__version__",
    "generate_sample_fixtures",
    "get_module_descriptor",
    "list_modules",
    "load_fixture_payload",
    "render_json",
    "render_markdown",
    "write_report_files",
]
