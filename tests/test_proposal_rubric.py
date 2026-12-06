"""Tests for Module 7: Structured Proposal & Executive Deliverable Rubric Evaluator."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ai_eval_suite.proposal_rubric import (
    CoverageStatus,
    ProposalDocument,
    ProposalRubricDataset,
    ProposalRubricEvaluator,
    ProposalRubricWeights,
    ProposalSection,
    ReadinessDecision,
    RequirementPriority,
    RevisionPriority,
    RFPBrief,
    RFPRequirement,
)
from ai_eval_suite.registry import SuiteRunner


def test_proposal_rubric_sample_fixture_readiness_and_ranking(
    runner: SuiteRunner, fixed_timestamp: str
) -> None:
    report = runner.run_module("proposal_rubric", timestamp=fixed_timestamp)
    assert report.summary_metrics["calibration_accuracy"] == 1.0
    assert report.summary_metrics["ready_for_submission_count"] == 1
    assert report.summary_metrics["minor_revisions_count"] == 1
    assert report.summary_metrics["do_not_submit_count"] == 1
    assert report.summary_metrics["top_proposal_id"] == "PROP-001"

    ranking = report.details["ranking"]
    assert [r["proposal_id"] for r in ranking] == ["PROP-001", "PROP-002", "PROP-003"]
    assert ranking[0]["score_out_of_5"] > ranking[1]["score_out_of_5"] > ranking[2]["score_out_of_5"]

    by_id = {p["proposal_id"]: p for p in report.details["proposal_results"]}
    assert by_id["PROP-001"]["budget_compliant"] is True
    assert by_id["PROP-001"]["timeline_compliant"] is True
    assert by_id["PROP-003"]["budget_compliant"] is False
    assert by_id["PROP-003"]["timeline_compliant"] is False
    assert len(by_id["PROP-003"]["placeholders_found"]) >= 3
    assert any(
        rev["priority"] == RevisionPriority.P0_BLOCKER.value
        for rev in by_id["PROP-003"]["revision_feedback"]
    )


def test_proposal_quantification_requirement_and_weight_validation() -> None:
    with pytest.raises(ValidationError, match=r"sum to 1\.0"):
        ProposalRubricWeights(clarity=0.4, completeness=0.4, structure=0.4, rfp_alignment=0.1)

    rfp = RFPBrief(
        rfp_id="RFP-1",
        client_name="Test Client",
        project_title="Mini Brief",
        budget_cap_usd=50_000.0,
        max_duration_weeks=8,
        required_sections=["executive_summary", "methodology"],
        min_section_words=10,
        requirements=[
            RFPRequirement(
                req_id="R1",
                title="Uptime SLA",
                description="Specify concrete uptime SLA target.",
                priority=RequirementPriority.MUST_HAVE,
                required_keywords=["uptime", "sla"],
                requires_quantification=True,
            )
        ],
    )
    # Mentions keywords "uptime" and "sla" WITHOUT any numeric figure!
    prop = ProposalDocument(
        proposal_id="P-1",
        rfp_id="RFP-1",
        title="Unquantified Draft",
        vendor_name="Vendor A",
        proposed_budget_usd=45_000.0,
        proposed_duration_weeks=6,
        sections=[
            ProposalSection(
                section_key="executive_summary",
                heading="Executive Summary",
                content="We deliver strong uptime and dependable sla governance across all internal workflows reliably.",
            ),
            ProposalSection(
                section_key="methodology",
                heading="Methodology",
                content="- Implement repeatable uptime checks and sla reviews with clear operational ownership across engineering.",
            ),
        ],
    )
    res = ProposalRubricEvaluator().evaluate_proposal(prop, rfp)
    assert "MISSING_REQUIREMENT_QUANTIFICATION" in res.failure_codes
    assert res.traceability_matrix[0].quantification_satisfied is False
    assert res.traceability_matrix[0].status != CoverageStatus.COVERED
    assert res.readiness != ReadinessDecision.READY_FOR_SUBMISSION


def test_proposal_empty_required_sections_and_blank_keywords() -> None:
    rfp = RFPBrief(
        rfp_id="RFP-OPT",
        client_name="Test Client",
        project_title="Open Format Brief",
        required_sections=[],
        min_section_words=5,
        requirements=[
            RFPRequirement(
                req_id="R1",
                title="Monitoring",
                description="Provide latency monitoring dashboards and alerts.",
                priority=RequirementPriority.SHOULD_HAVE,
                required_keywords=["   ", "latency"],
            )
        ],
    )
    prop = ProposalDocument(
        proposal_id="P-OPT",
        rfp_id="RFP-OPT",
        title="Concise Proposal",
        vendor_name="Vendor B",
        sections=[
            ProposalSection(
                section_key="executive_summary",
                heading="Executive Summary",
                content="We deliver 99.9% latency monitoring dashboards and alerts with 5 minute response SLAs.",
            )
        ],
    )
    res = ProposalRubricEvaluator().evaluate_proposal(prop, rfp)
    dim_map = {d.dimension: d.normalized_score for d in res.dimensions}
    assert dim_map["completeness"] == 1.0
    assert res.traceability_matrix[0].matched_keywords == ["latency"]

    with pytest.raises(ValidationError, match="duplicate section_key"):
        ProposalDocument(
            proposal_id="P-DUP",
            rfp_id="RFP-OPT",
            title="Dup Sections",
            vendor_name="Vendor B",
            sections=[
                ProposalSection(section_key="exec-summary", heading="A", content="Alpha content."),
                ProposalSection(section_key="exec_summary", heading="B", content="Beta content."),
            ],
        )


    # Unknown rfp_id reference raises ValidationError
    with pytest.raises(ValidationError, match="unknown rfp_id"):
        ProposalRubricDataset(
            rfps=[rfp],
            proposals=[prop.model_copy(update={"rfp_id": "RFP-MISSING"})],
        )
