"""Module 5 Evaluator: Cross-Domain & Source Reliability Evaluation Framework."""

from __future__ import annotations

import re
from collections import Counter

from ai_eval_suite.core.base import (
    BaseEvaluator,
    CheckDefinition,
    CheckResult,
    CheckStatus,
    ExecutionMode,
    ModuleReport,
    Severity,
    count_failure_codes,
    derive_status,
    summarize_check_counts,
    utc_now_iso,
)
from ai_eval_suite.core.text import lexical_overlap_recall
from ai_eval_suite.source_reliability.schemas import (
    ClaimAssessment,
    CredibilityRubricConfig,
    DomainClaim,
    EpistemicStatus,
    KnowledgeDomain,
    SourceRecord,
    SourceReliabilityDataset,
    SourceScoreDetail,
    SourceStance,
    SourceTier,
    StatedCertainty,
)

_DEFINITIVE_RE = re.compile(
    r"\b(?:proves?|proved|proven|definitively|conclusively|guarantees?|guaranteed|always|never|undeniably|establishes?\s+beyond\s+doubt|100%\s+certain)\b",
    re.IGNORECASE,
)
_SPECULATIVE_RE = re.compile(
    r"\b(?:might|rumored|speculated|unconfirmed|allegedly|could\s+potentially|hypothesized|possibly|perhaps)\b",
    re.IGNORECASE,
)
_HEDGED_RE = re.compile(
    r"\b(?:suggests?|indicates?|appears?\s+to|likely|estimated|approximately|associated\s+with|points?\s+to|consistent\s+with|preliminary)\b",
    re.IGNORECASE,
)


def infer_stated_certainty(claim_text: str) -> StatedCertainty:
    """Deterministically infer stated epistemic certainty from claim phrasing."""
    if _SPECULATIVE_RE.search(claim_text):
        return StatedCertainty.SPECULATIVE
    if _HEDGED_RE.search(claim_text):
        return StatedCertainty.HEDGED
    if _DEFINITIVE_RE.search(claim_text):
        return StatedCertainty.DEFINITIVE
    return StatedCertainty.DEFINITIVE


def assign_source_tier(score: float, cutoffs: dict[str, float]) -> SourceTier:
    """Map a normalized [0, 1] credibility score to its SourceTier."""
    if score >= cutoffs.get("tier_1", 0.88):
        return SourceTier.TIER_1_AUTHORITATIVE
    if score >= cutoffs.get("tier_2", 0.72):
        return SourceTier.TIER_2_REPUTABLE_RESEARCH
    if score >= cutoffs.get("tier_3", 0.50):
        return SourceTier.TIER_3_SECONDARY_TRADE
    if score >= cutoffs.get("tier_4", 0.25):
        return SourceTier.TIER_4_LOW_RIGOR
    return SourceTier.TIER_5_UNRELIABLE


_TIER_RANK: dict[SourceTier, int] = {
    SourceTier.TIER_1_AUTHORITATIVE: 1,
    SourceTier.TIER_2_REPUTABLE_RESEARCH: 2,
    SourceTier.TIER_3_SECONDARY_TRADE: 3,
    SourceTier.TIER_4_LOW_RIGOR: 4,
    SourceTier.TIER_5_UNRELIABLE: 5,
}


class SourceReliabilityEvaluator(BaseEvaluator[SourceReliabilityDataset]):
    """Evaluates source credibility and epistemic status across science, economics, business, and tech."""

    module_name = "source_reliability"
    display_name = "Cross-Domain & Source Reliability Framework"
    description = (
        "Configurable multi-tier source credibility rubric across science, economics, business, "
        "and technology distinguishing verified evidence from inference and unverified claims."
    )

    @classmethod
    def input_schema(cls) -> type[SourceReliabilityDataset]:
        return SourceReliabilityDataset

    @classmethod
    def available_checks(cls) -> list[CheckDefinition]:
        return [
            CheckDefinition(
                check_id="SR-CREDIBILITY",
                name="Multi-Tier Source Credibility Audit",
                description="Scores source rigor, peer review, primary evidence, recency, identifiers, retraction, and conflicts of interest.",
                category="source_credibility",
                failure_codes=[
                    "RETRACTED_SOURCE",
                    "CONFLICT_OF_INTEREST",
                    "STALE_SOURCE",
                    "MISSING_IDENTIFIER",
                    "LOW_TIER_SOURCE_ONLY",
                    "NO_SOURCES_PROVIDED",
                    "WEAK_EXCERPT_ALIGNMENT",
                ],
            ),
            CheckDefinition(
                check_id="SR-EPISTEMIC",
                name="Epistemic Status & Overclaiming Audit",
                description="Distinguishes verified evidence, corroborated inference, single-source inference, unverified claims, and contradicted claims.",
                category="epistemic_calibration",
                failure_codes=[
                    "UNVERIFIED_CLAIM",
                    "CONTRADICTED_CLAIM",
                    "SINGLE_SOURCE_DEPENDENCY",
                    "OVERCLAIMING_CERTAINTY",
                    "EPISTEMIC_CALIBRATION_MISMATCH",
                ],
            ),
        ]

    def score_source(
        self,
        source: SourceRecord,
        claim_text: str,
        domain: KnowledgeDomain,
        rubric: CredibilityRubricConfig,
    ) -> SourceScoreDetail:
        """Compute domain-adjusted credibility score and tier for a single source."""
        profile = rubric.domain_profiles[domain]
        base = rubric.base_type_scores.get(source.source_type, 0.30)
        adjustments: dict[str, float] = {}
        flags: list[str] = []

        if source.is_retracted:
            flags.append("RETRACTED_SOURCE")
            return SourceScoreDetail(
                source_id=source.source_id,
                publisher=source.publisher,
                source_type=source.source_type,
                tier=SourceTier.TIER_5_UNRELIABLE,
                stance=source.stance,
                base_score=round(base, 4),
                adjustments={"retraction_override": round(0.05 - base, 4)},
                final_credibility=0.05,
                excerpt_overlap=round(lexical_overlap_recall(source.excerpt, claim_text), 4),
                is_stale=False,
                is_retracted=True,
                flags=flags,
            )

        if source.peer_reviewed:
            adjustments["peer_review_bonus"] = round(profile.peer_review_bonus, 4)

        if not source.is_primary:
            adjustments["secondary_source_penalty"] = round(-profile.secondary_source_penalty, 4)

        if not source.has_transparent_methodology:
            adjustments["opaque_methodology_penalty"] = -0.08

        if source.has_conflict_of_interest:
            adjustments["conflict_of_interest_penalty"] = round(
                -profile.conflict_of_interest_penalty, 4
            )
            flags.append("CONFLICT_OF_INTEREST")

        if not source.has_verifiable_identifier:
            adjustments["missing_identifier_penalty"] = -0.10
            flags.append("MISSING_IDENTIFIER")

        age = max(0, rubric.reference_year - source.publication_year)
        is_stale = age > profile.max_fresh_age_years
        if is_stale:
            excess = age - profile.max_fresh_age_years
            pen = min(profile.max_staleness_penalty, excess * profile.staleness_penalty_per_year)
            adjustments["staleness_penalty"] = round(-pen, 4)
            flags.append("STALE_SOURCE")

        overlap = round(lexical_overlap_recall(source.excerpt, claim_text), 4)
        if source.stance == SourceStance.DIRECT_SUPPORT and overlap < rubric.min_excerpt_overlap_for_direct:
            adjustments["weak_excerpt_alignment_penalty"] = -0.08
            flags.append("WEAK_EXCERPT_ALIGNMENT")

        final_score = round(max(0.0, min(1.0, base + sum(adjustments.values()))), 4)
        tier = assign_source_tier(final_score, rubric.tier_cutoffs)

        return SourceScoreDetail(
            source_id=source.source_id,
            publisher=source.publisher,
            source_type=source.source_type,
            tier=tier,
            stance=source.stance,
            base_score=round(base, 4),
            adjustments=adjustments,
            final_credibility=final_score,
            excerpt_overlap=overlap,
            is_stale=is_stale,
            is_retracted=False,
            flags=sorted(set(flags)),
        )

    def assess_claim(
        self, claim: DomainClaim, rubric: CredibilityRubricConfig
    ) -> ClaimAssessment:
        """Assess a single DomainClaim across its sources and classify epistemic status."""
        certainty = claim.stated_certainty or infer_stated_certainty(claim.claim_text)
        failure_codes: list[str] = []

        if not claim.sources:
            failure_codes.extend(["NO_SOURCES_PROVIDED", "UNVERIFIED_CLAIM"])
            overclaiming = certainty == StatedCertainty.DEFINITIVE
            if overclaiming:
                failure_codes.append("OVERCLAIMING_CERTAINTY")
            ep_status = EpistemicStatus.UNVERIFIED_CLAIM
            matches = (
                ep_status == claim.expected_epistemic_status
                if claim.expected_epistemic_status is not None
                else None
            )
            if matches is False:
                failure_codes.append("EPISTEMIC_CALIBRATION_MISMATCH")
            return ClaimAssessment(
                claim_id=claim.claim_id,
                domain=claim.domain,
                epistemic_status=ep_status,
                expected_epistemic_status=claim.expected_epistemic_status,
                matches_expected=matches,
                inferred_certainty=certainty,
                overclaiming_detected=overclaiming,
                reliability_score=0.0,
                primary_source_ratio=0.0,
                highest_supporting_tier=None,
                independent_credible_supporters=0,
                contradicting_credible_sources=0,
                source_scores=[],
                failure_codes=sorted(set(failure_codes)),
                rationale="Unverified claim: zero sources attached.",
            )

        scored = [
            self.score_source(src, claim.claim_text, claim.domain, rubric)
            for src in claim.sources
        ]
        for sd in scored:
            failure_codes.extend(sd.flags)

        primary_count = sum(1 for s in claim.sources if s.is_primary)
        primary_ratio = round(primary_count / len(claim.sources), 4)

        supporters = [
            sd
            for sd in scored
            if sd.stance in {SourceStance.DIRECT_SUPPORT, SourceStance.INDIRECT_SUPPORT}
            and not sd.is_retracted
        ]
        direct_high = [
            sd
            for sd in supporters
            if sd.stance == SourceStance.DIRECT_SUPPORT
            and sd.final_credibility >= rubric.verified_credibility_threshold
            and sd.excerpt_overlap >= rubric.min_excerpt_overlap_for_direct
        ]
        credible_supporters = [
            sd for sd in supporters if sd.final_credibility >= rubric.credible_source_threshold
        ]
        distinct_credible_publishers = {
            sd.publisher.strip().lower() for sd in credible_supporters
        }
        distinct_direct_high_publishers = {
            sd.publisher.strip().lower() for sd in direct_high
        }
        has_tier1_direct = any(
            sd.tier == SourceTier.TIER_1_AUTHORITATIVE for sd in direct_high
        )

        contradictors = [
            sd
            for sd in scored
            if sd.stance == SourceStance.CONTRADICTS
            and not sd.is_retracted
            and sd.final_credibility >= rubric.credible_source_threshold
        ]
        all_supporting_retracted = (
            any(
                sd.stance in {SourceStance.DIRECT_SUPPORT, SourceStance.INDIRECT_SUPPORT}
                and sd.is_retracted
                for sd in scored
            )
            and len(credible_supporters) == 0
        )

        max_support_cred = max((sd.final_credibility for sd in supporters), default=0.0)
        max_contra_cred = max((sd.final_credibility for sd in contradictors), default=0.0)

        highest_tier: SourceTier | None = None
        if supporters:
            highest_tier = min((sd.tier for sd in supporters), key=lambda t: _TIER_RANK[t])

        # Epistemic classification logic
        if (contradictors and max_contra_cred >= max_support_cred) or all_supporting_retracted:
            ep_status = EpistemicStatus.CONTRADICTED_CLAIM
            failure_codes.append("CONTRADICTED_CLAIM")
            reliability = round(max(0.0, 0.20 * (1.0 - max_contra_cred)), 4)
            reason = (
                "All supporting evidence has been retracted."
                if all_supporting_retracted
                else f"Contradicted by {len(contradictors)} credible source(s) (max credibility={max_contra_cred:.2f} vs support={max_support_cred:.2f})."
            )
        elif has_tier1_direct or len(distinct_direct_high_publishers) >= 2:
            ep_status = EpistemicStatus.VERIFIED_EVIDENCE
            corroboration_bonus = 0.06 if len(distinct_credible_publishers) >= 2 else 0.0
            contra_pen = 0.15 if contradictors else 0.0
            mean_top = sum(sd.final_credibility for sd in direct_high) / len(direct_high)
            reliability = round(max(0.0, min(1.0, mean_top + corroboration_bonus - contra_pen)), 4)
            reason = (
                f"Verified evidence: directly supported by {len(direct_high)} high-tier source(s) "
                f"across {len(distinct_direct_high_publishers)} publisher(s) (highest={highest_tier.value if highest_tier else 'none'})."
            )
        elif len(distinct_credible_publishers) >= 2:
            ep_status = EpistemicStatus.CORROBORATED_INFERENCE
            mean_cred = sum(sd.final_credibility for sd in credible_supporters) / len(
                credible_supporters
            )
            reliability = round(max(0.0, min(0.84, mean_cred * 0.92)), 4)
            reason = (
                f"Corroborated inference: supported across {len(distinct_credible_publishers)} "
                "independent credible publishers, but without Tier-1 or multi-source Tier-2 direct proof."
            )
        elif len(credible_supporters) == 1 or len(distinct_credible_publishers) == 1:
            ep_status = EpistemicStatus.SINGLE_SOURCE_INFERENCE
            failure_codes.append("SINGLE_SOURCE_DEPENDENCY")
            reliability = round(max(0.0, min(0.68, max_support_cred * 0.78)), 4)
            reason = (
                "Single-source inference: relies on only 1 independent credible publisher "
                f"(max credibility={max_support_cred:.2f}); seek independent corroboration."
            )
        else:
            ep_status = EpistemicStatus.UNVERIFIED_CLAIM
            failure_codes.extend(["LOW_TIER_SOURCE_ONLY", "UNVERIFIED_CLAIM"])
            reliability = round(max(0.0, min(0.35, max_support_cred * 0.65)), 4)
            reason = (
                "Unverified claim: no supporting source reached the credible threshold "
                f"({rubric.credible_source_threshold:.2f}); highest={max_support_cred:.2f}."
            )

        # Overclaiming / epistemic drift check
        overclaiming = (
            certainty == StatedCertainty.DEFINITIVE
            and ep_status
            in {
                EpistemicStatus.SINGLE_SOURCE_INFERENCE,
                EpistemicStatus.UNVERIFIED_CLAIM,
                EpistemicStatus.CONTRADICTED_CLAIM,
            }
        )
        if overclaiming:
            failure_codes.append("OVERCLAIMING_CERTAINTY")
            reliability = round(max(0.0, reliability - 0.10), 4)
            reason += " Overclaiming detected: definitive language exceeds evidence strength."

        matches_expected: bool | None = None
        if claim.expected_epistemic_status is not None:
            matches_expected = ep_status == claim.expected_epistemic_status
            if not matches_expected:
                failure_codes.append("EPISTEMIC_CALIBRATION_MISMATCH")

        return ClaimAssessment(
            claim_id=claim.claim_id,
            domain=claim.domain,
            epistemic_status=ep_status,
            expected_epistemic_status=claim.expected_epistemic_status,
            matches_expected=matches_expected,
            inferred_certainty=certainty,
            overclaiming_detected=overclaiming,
            reliability_score=reliability,
            primary_source_ratio=primary_ratio,
            highest_supporting_tier=highest_tier,
            independent_credible_supporters=len(distinct_credible_publishers),
            contradicting_credible_sources=len(contradictors),
            source_scores=scored,
            failure_codes=sorted(set(failure_codes)),
            rationale=reason,
        )

    def evaluate(
        self,
        dataset: SourceReliabilityDataset,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        assessments = [self.assess_claim(c, dataset.rubric) for c in dataset.claims]
        checks: list[CheckResult] = []

        for a in assessments:
            cred_codes = [
                c
                for c in a.failure_codes
                if c
                in {
                    "RETRACTED_SOURCE",
                    "CONFLICT_OF_INTEREST",
                    "STALE_SOURCE",
                    "MISSING_IDENTIFIER",
                    "LOW_TIER_SOURCE_ONLY",
                    "NO_SOURCES_PROVIDED",
                    "WEAK_EXCERPT_ALIGNMENT",
                }
            ]
            mean_src_cred = (
                round(
                    sum(s.final_credibility for s in a.source_scores) / len(a.source_scores), 4
                )
                if a.source_scores
                else 0.0
            )
            if any(
                c in {"RETRACTED_SOURCE", "NO_SOURCES_PROVIDED", "LOW_TIER_SOURCE_ONLY"}
                for c in cred_codes
            ):
                c_status, c_sev = CheckStatus.FAIL, Severity.HIGH
            elif cred_codes:
                c_status, c_sev = CheckStatus.WARN, Severity.MEDIUM
            else:
                c_status, c_sev = CheckStatus.PASS, Severity.INFO
            checks.append(
                CheckResult(
                    check_id="SR-CREDIBILITY",
                    item_id=a.claim_id,
                    status=c_status,
                    score=mean_src_cred,
                    severity=c_sev,
                    failure_codes=cred_codes,
                    message=(
                        f"[{a.domain.value}] {len(a.source_scores)} source(s), "
                        f"mean_cred={mean_src_cred:.3f}, "
                        f"highest_tier={a.highest_supporting_tier.value if a.highest_supporting_tier else 'none'}, "
                        f"primary_ratio={a.primary_source_ratio:.0%}."
                    ),
                )
            )

            ep_codes = [
                c
                for c in a.failure_codes
                if c
                in {
                    "UNVERIFIED_CLAIM",
                    "CONTRADICTED_CLAIM",
                    "SINGLE_SOURCE_DEPENDENCY",
                    "OVERCLAIMING_CERTAINTY",
                    "EPISTEMIC_CALIBRATION_MISMATCH",
                }
            ]
            if a.epistemic_status in {
                EpistemicStatus.UNVERIFIED_CLAIM,
                EpistemicStatus.CONTRADICTED_CLAIM,
            } or a.matches_expected is False:
                e_status = CheckStatus.FAIL
                e_sev = (
                    Severity.CRITICAL
                    if a.epistemic_status == EpistemicStatus.CONTRADICTED_CLAIM
                    else Severity.HIGH
                )
            elif a.epistemic_status == EpistemicStatus.SINGLE_SOURCE_INFERENCE or a.overclaiming_detected:
                e_status, e_sev = CheckStatus.WARN, Severity.MEDIUM
            else:
                e_status, e_sev = CheckStatus.PASS, Severity.INFO

            checks.append(
                CheckResult(
                    check_id="SR-EPISTEMIC",
                    item_id=a.claim_id,
                    status=e_status,
                    score=a.reliability_score,
                    severity=e_sev,
                    failure_codes=ep_codes,
                    message=f"[{a.domain.value}] {a.epistemic_status.value}: {a.rationale}",
                )
            )

        ep_counts = dict(sorted(Counter(a.epistemic_status.value for a in assessments).items()))
        tier_counts = dict(
            sorted(
                Counter(
                    sd.tier.value for a in assessments for sd in a.source_scores
                ).items()
            )
        )

        per_domain: dict[str, dict[str, object]] = {}
        for dom in KnowledgeDomain:
            dom_items = [a for a in assessments if a.domain == dom]
            if not dom_items:
                continue
            per_domain[dom.value] = {
                "claims": len(dom_items),
                "mean_reliability": round(
                    sum(a.reliability_score for a in dom_items) / len(dom_items), 4
                ),
                "verified_evidence_count": sum(
                    1 for a in dom_items if a.epistemic_status == EpistemicStatus.VERIFIED_EVIDENCE
                ),
                "overclaiming_count": sum(1 for a in dom_items if a.overclaiming_detected),
                "epistemic_breakdown": dict(
                    sorted(Counter(a.epistemic_status.value for a in dom_items).items())
                ),
            }

        labeled = [a for a in assessments if a.matches_expected is not None]
        cal_acc = (
            round(sum(1 for a in labeled if a.matches_expected) / len(labeled), 4)
            if labeled
            else None
        )

        passed, warned, failed, total = summarize_check_counts(checks)
        overall_score = round(
            sum(a.reliability_score for a in assessments) / len(assessments), 4
        )
        status = derive_status(overall_score, failed, warned, pass_threshold=0.78, warn_threshold=0.50)

        notes = [
            f"Evaluated {len(assessments)} claim(s) across {len(per_domain)} domain(s) "
            f"using deterministic reference_year={dataset.rubric.reference_year}.",
            f"Epistemic distribution: {ep_counts}.",
        ]
        if cal_acc is not None:
            notes.append(
                f"Epistemic classification matched {sum(1 for a in labeled if a.matches_expected)}/"
                f"{len(labeled)} gold labels ({cal_acc:.1%})."
            )

        summary_metrics = {
            "total_claims": len(assessments),
            "domains_covered": len(per_domain),
            "total_sources_audited": sum(len(a.source_scores) for a in assessments),
            "verified_evidence_count": ep_counts.get("verified_evidence", 0),
            "corroborated_inference_count": ep_counts.get("corroborated_inference", 0),
            "single_source_inference_count": ep_counts.get("single_source_inference", 0),
            "unverified_claim_count": ep_counts.get("unverified_claim", 0),
            "contradicted_claim_count": ep_counts.get("contradicted_claim", 0),
            "overclaiming_count": sum(1 for a in assessments if a.overclaiming_detected),
            "mean_reliability_score": overall_score,
            "calibration_accuracy": cal_acc,
        }

        return ModuleReport(
            module=self.module_name,
            display_name=self.display_name,
            generated_at=utc_now_iso(timestamp),
            execution_mode=ExecutionMode.OFFLINE_DETERMINISTIC,
            status=status,
            score=overall_score,
            passed_checks=passed,
            warned_checks=warned,
            failed_checks=failed,
            total_checks=total,
            fixture_source=fixture_source,
            synthetic_data_used=dataset.metadata.synthetic_fixture,
            fixture_notice=dataset.metadata.fixture_notice,
            summary_metrics=summary_metrics,
            failure_taxonomy_counts=count_failure_codes(checks),
            notes=notes,
            checks=checks,
            details={
                "reference_year": dataset.rubric.reference_year,
                "epistemic_distribution": ep_counts,
                "source_tier_distribution": tier_counts,
                "per_domain_summary": per_domain,
                "assessments": [a.model_dump(mode="json") for a in assessments],
            },
        )
