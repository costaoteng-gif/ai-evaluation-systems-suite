"""Tests for Module 5: Cross-Domain & Source Reliability Evaluation Framework."""

from __future__ import annotations

from ai_eval_suite.registry import SuiteRunner
from ai_eval_suite.source_reliability import (
    CredibilityRubricConfig,
    DomainClaim,
    EpistemicStatus,
    KnowledgeDomain,
    SourceRecord,
    SourceReliabilityEvaluator,
    SourceStance,
    SourceTier,
    SourceType,
    StatedCertainty,
    infer_stated_certainty,
)


def test_source_reliability_sample_fixture_cross_domain(
    runner: SuiteRunner, fixed_timestamp: str
) -> None:
    report = runner.run_module("source_reliability", timestamp=fixed_timestamp)
    assert report.summary_metrics["calibration_accuracy"] == 1.0
    assert report.summary_metrics["domains_covered"] == 4
    assert set(report.details["per_domain_summary"].keys()) == {
        "science",
        "economics",
        "business",
        "technology",
    }
    assert report.summary_metrics["verified_evidence_count"] == 3
    assert report.summary_metrics["corroborated_inference_count"] == 1
    assert report.summary_metrics["single_source_inference_count"] == 1
    assert report.summary_metrics["unverified_claim_count"] == 1
    assert report.summary_metrics["contradicted_claim_count"] == 2
    assert "RETRACTED_SOURCE" in report.failure_taxonomy_counts
    assert "OVERCLAIMING_CERTAINTY" in report.failure_taxonomy_counts


def test_no_sources_staleness_and_custom_rubric() -> None:
    ev = SourceReliabilityEvaluator()
    rubric = CredibilityRubricConfig(reference_year=2026)

    # Zero sources with definitive statement -> UNVERIFIED_CLAIM + OVERCLAIMING_CERTAINTY
    empty_claim = DomainClaim(
        claim_id="C-EMPTY",
        domain=KnowledgeDomain.SCIENCE,
        claim_text="Solar flares always triple server failure rates.",
        sources=[],
    )
    a_empty = ev.assess_claim(empty_claim, rubric)
    assert a_empty.epistemic_status == EpistemicStatus.UNVERIFIED_CLAIM
    assert a_empty.overclaiming_detected is True
    assert "NO_SOURCES_PROVIDED" in a_empty.failure_codes
    assert a_empty.reliability_score == 0.0

    # Technology ages faster than science: 2020 official docs are stale in tech (max_fresh=2)
    old_doc = SourceRecord(
        source_id="OLD-1",
        title="Legacy API Guide",
        publisher="Cloud Vendor Docs",
        source_type=SourceType.OFFICIAL_DOCUMENTATION,
        publication_year=2018,
        is_primary=True,
        has_conflict_of_interest=True,
        stance=SourceStance.DIRECT_SUPPORT,
        excerpt="Legacy API supports version 1 authentication flows.",
    )
    score_tech = ev.score_source(old_doc, "Legacy API supports version 1 auth.", KnowledgeDomain.TECHNOLOGY, rubric)
    assert score_tech.is_stale is True
    assert "STALE_SOURCE" in score_tech.flags
    assert "CONFLICT_OF_INTEREST" in score_tech.flags
    assert score_tech.tier in {SourceTier.TIER_4_LOW_RIGOR, SourceTier.TIER_3_SECONDARY_TRADE}

    # Certainty inference heuristics
    assert infer_stated_certainty("Results might possibly improve latency.") == StatedCertainty.SPECULATIVE
    assert infer_stated_certainty("Data suggests throughput likely increases.") == StatedCertainty.HEDGED
    assert infer_stated_certainty("This method conclusively proves superiority.") == StatedCertainty.DEFINITIVE


def test_source_reliability_partial_domain_profiles_and_tier_validation() -> None:
    import pytest
    from pydantic import ValidationError

    from ai_eval_suite.source_reliability import CredibilityRubricConfig

    with pytest.raises(ValidationError):
        CredibilityRubricConfig(tier1_min=0.5, tier2_min=0.7, tier3_min=0.3)

    sparse_rubric = CredibilityRubricConfig(domain_profiles={})
    doc = SourceRecord(
        source_id="DOC-1",
        title="Peer Reviewed Study",
        publisher="Journal",
        source_type=SourceType.PEER_REVIEWED_JOURNAL,
        publication_year=2026,
        is_primary=True,
        stance=SourceStance.DIRECT_SUPPORT,
        excerpt="Controlled experiment verified latency reduction of 15%.",
    )
    detail = SourceReliabilityEvaluator().score_source(
        doc, "Latency decreased by 15%.", KnowledgeDomain.TECHNOLOGY, sparse_rubric
    )
    assert 0.0 <= detail.final_credibility <= 1.0

