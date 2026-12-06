"""Module 7 Evaluator: Structured Proposal & Executive Deliverable Rubric Evaluator."""

from __future__ import annotations

import re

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
from ai_eval_suite.core.text import (
    extract_numbers,
    flesch_reading_ease,
    lexical_overlap_recall,
    split_sentences,
    tokenize,
)
from ai_eval_suite.proposal_rubric.schemas import (
    CoverageStatus,
    DimensionScore,
    ProposalDocument,
    ProposalEvalResult,
    ProposalRubricDataset,
    ProposalRubricWeights,
    ReadinessDecision,
    RequirementCoverage,
    RequirementPriority,
    RevisionItem,
    RevisionPriority,
    RFPBrief,
)

_VAGUE_BUZZWORDS: tuple[str, ...] = (
    "synergy",
    "synergies",
    "world-class",
    "best-in-class",
    "cutting-edge",
    "next-generation",
    "game-changing",
    "paradigm shift",
    "seamlessly",
    "holistic approach",
    "thought leadership",
    "turnkey magic",
    "revolutionary",
    "disruptive innovation",
    "low-hanging fruit",
    "move the needle",
)

_PLACEHOLDER_RE = re.compile(
    r"(?:\bTBD\b|\bTODO\b|\bTBA\b|\bXXX\b|Lorem\s+ipsum|\[(?:INSERT|PLACEHOLDER|CLIENT\s+NAME|TBD|PRICE|DATE)[^\]]*\])",
    re.IGNORECASE,
)

_PRIORITY_WEIGHT: dict[RequirementPriority, float] = {
    RequirementPriority.MUST_HAVE: 3.0,
    RequirementPriority.SHOULD_HAVE: 2.0,
    RequirementPriority.NICE_TO_HAVE: 1.0,
}

_REVISION_SORT_ORDER: dict[RevisionPriority, int] = {
    RevisionPriority.P0_BLOCKER: 0,
    RevisionPriority.P1_HIGH: 1,
    RevisionPriority.P2_MEDIUM: 2,
    RevisionPriority.P3_LOW: 3,
}


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")


def _order_concordance(present_keys: list[str], canonical_order: list[str]) -> float:
    """Fraction of in-order pairs among canonical sections present in the proposal."""
    rank = {_norm_key(k): i for i, k in enumerate(canonical_order)}
    seq = [rank[k] for k in present_keys if k in rank]
    if len(seq) <= 1:
        return 1.0 if seq else 0.0
    total_pairs = 0
    concordant = 0
    for i in range(len(seq)):
        for j in range(i + 1, len(seq)):
            total_pairs += 1
            if seq[i] < seq[j]:
                concordant += 1
    return concordant / total_pairs if total_pairs else 1.0


class ProposalRubricEvaluator(BaseEvaluator[ProposalRubricDataset]):
    """Evaluates executive proposals on clarity, completeness, structure, and RFP alignment."""

    module_name = "proposal_rubric"
    display_name = "Structured Proposal & Executive Deliverable Rubric Evaluator"
    description = (
        "Rubric-based evaluation scoring clarity, completeness, structure, and client/RFP "
        "alignment with requirement traceability and prioritized gap/revision feedback."
    )

    @classmethod
    def input_schema(cls) -> type[ProposalRubricDataset]:
        return ProposalRubricDataset

    @classmethod
    def available_checks(cls) -> list[CheckDefinition]:
        return [
            CheckDefinition(
                check_id="PROP-CLARITY",
                name="Executive Clarity & Specificity",
                description="Checks readability, sentence balance, quantified metrics density, buzzword bloat, and unresolved placeholders.",
                category="clarity",
                failure_codes=["UNRESOLVED_PLACEHOLDER", "HIGH_BUZZWORD_DENSITY", "LOW_QUANTIFICATION", "LOW_CLARITY"],
            ),
            CheckDefinition(
                check_id="PROP-COMPLETENESS",
                name="Section Completeness & Depth",
                description="Verifies all required executive sections are present and meet minimum depth thresholds.",
                category="completeness",
                failure_codes=["MISSING_REQUIRED_SECTION", "THIN_SECTION"],
            ),
            CheckDefinition(
                check_id="PROP-STRUCTURE",
                name="Document Structure & Executive Formatting",
                description="Audits section order concordance, executive summary placement, structured lists/tables, and length balance.",
                category="structure",
                failure_codes=["POOR_SECTION_ORDER", "MISSING_STRUCTURED_ARTIFACTS", "UNBALANCED_SECTIONS"],
            ),
            CheckDefinition(
                check_id="PROP-ALIGNMENT",
                name="RFP Requirement Traceability & Commercial Gates",
                description="Maps must/should/nice-to-have requirements and checks budget ceiling and delivery timeline compliance.",
                category="rfp_alignment",
                failure_codes=[
                    "MISSING_MUST_HAVE_REQUIREMENT",
                    "PARTIAL_MUST_HAVE_REQUIREMENT",
                    "MISSING_REQUIREMENT_QUANTIFICATION",
                    "BUDGET_CAP_EXCEEDED",
                    "TIMELINE_EXCEEDED",
                    "READINESS_CALIBRATION_MISMATCH",
                ],
            ),
        ]

    def evaluate_proposal(
        self,
        proposal: ProposalDocument,
        rfp: RFPBrief,
        *,
        weights: ProposalRubricWeights | None = None,
    ) -> ProposalEvalResult:
        """Score a ProposalDocument against its target RFPBrief and produce revision items."""
        w = weights or ProposalRubricWeights()
        failure_codes: list[str] = []
        revisions: list[RevisionItem] = []

        sec_by_key = {_norm_key(s.section_key): s for s in proposal.sections}
        present_order = [_norm_key(s.section_key) for s in proposal.sections]
        full_text = "\n\n".join(f"{s.heading}\n{s.content}" for s in proposal.sections)
        full_low = full_text.lower()
        all_words = tokenize(full_text)
        total_words = len(all_words)
        all_sentences = split_sentences(full_text)

        # ---- 1. CLARITY ----
        placeholders = sorted({m.group(0) for m in _PLACEHOLDER_RE.finditer(full_text)})
        buzzwords = sorted({bw for bw in _VAGUE_BUZZWORDS if bw in full_low})
        buzzword_hits = sum(len(re.findall(re.escape(bw), full_low)) for bw in _VAGUE_BUZZWORDS)
        buzz_per_100 = (buzzword_hits / max(1, total_words)) * 100.0

        num_count = len(extract_numbers(full_text))
        nums_per_100 = (num_count / max(1, total_words)) * 100.0

        avg_sent_words = total_words / max(1, len(all_sentences))
        if 11.0 <= avg_sent_words <= 24.0:
            sent_bal = 1.0
        elif avg_sent_words < 11.0:
            sent_bal = max(0.45, avg_sent_words / 11.0)
        else:
            sent_bal = max(0.25, 1.0 - (avg_sent_words - 24.0) / 30.0)

        fre = flesch_reading_ease(full_text)
        # Business/technical proposals typically sit cleanly around 30-70 FRE
        read_sig = 1.0 if 30.0 <= fre <= 72.0 else (0.78 if 18.0 <= fre <= 85.0 else 0.55)
        quant_sig = min(1.0, nums_per_100 / 2.2)
        buzz_sig = max(0.0, 1.0 - max(0.0, buzz_per_100 - 0.5) / 2.5)
        placeholder_pen = min(0.45, 0.18 * len(placeholders))

        clarity_norm = round(
            max(
                0.0,
                min(
                    1.0,
                    0.30 * sent_bal
                    + 0.20 * read_sig
                    + 0.25 * quant_sig
                    + 0.25 * buzz_sig
                    - placeholder_pen,
                ),
            ),
            4,
        )
        clarity_strengths: list[str] = []
        clarity_gaps: list[str] = []
        if sent_bal >= 0.85:
            clarity_strengths.append(f"Well-paced sentences (avg {avg_sent_words:.1f} words).")
        if nums_per_100 >= 2.0:
            clarity_strengths.append(
                f"Strong quantitative specificity ({num_count} numeric figures; {nums_per_100:.1f}/100 words)."
            )
        else:
            clarity_gaps.append("Low density of quantified KPIs, metrics, or concrete figures.")
            failure_codes.append("LOW_QUANTIFICATION")
            revisions.append(
                RevisionItem(
                    priority=RevisionPriority.P2_MEDIUM,
                    dimension="clarity",
                    target_section="executive_summary",
                    issue=f"Only {num_count} numeric figure(s) found ({nums_per_100:.1f} per 100 words).",
                    recommended_action="Add concrete target KPIs, SLA percentages, staffing counts, and milestone dates.",
                )
            )
        if buzz_per_100 > 1.2:
            clarity_gaps.append(
                f"High vague buzzword density ({buzzword_hits} hit(s): {', '.join(buzzwords[:5])})."
            )
            failure_codes.append("HIGH_BUZZWORD_DENSITY")
            revisions.append(
                RevisionItem(
                    priority=RevisionPriority.P2_MEDIUM,
                    dimension="clarity",
                    target_section="document_wide",
                    issue=f"Contains vague buzzwords ({', '.join(buzzwords[:5])}) reducing executive credibility.",
                    recommended_action="Replace generic adjectives with verifiable evidence, tools, owners, and expected deltas.",
                )
            )
        if placeholders:
            clarity_gaps.append(f"Unresolved placeholder text detected: {placeholders}.")
            failure_codes.append("UNRESOLVED_PLACEHOLDER")
            for sec in proposal.sections:
                sec_ph = sorted({m.group(0) for m in _PLACEHOLDER_RE.finditer(sec.content)})
                if sec_ph:
                    revisions.append(
                        RevisionItem(
                            priority=RevisionPriority.P0_BLOCKER,
                            dimension="clarity",
                            target_section=sec.section_key,
                            issue=f"Unresolved placeholder(s) remain: {', '.join(sec_ph)}.",
                            recommended_action="Replace every placeholder with finalized client-specific figures or remove before submission.",
                        )
                    )
        if clarity_norm < 0.60:
            failure_codes.append("LOW_CLARITY")

        clarity_dim = DimensionScore(
            dimension="clarity",
            weight=w.clarity,
            score_out_of_5=round(clarity_norm * 5.0, 2),
            normalized_score=clarity_norm,
            signals={
                "avg_sentence_words": round(avg_sent_words, 2),
                "flesch_reading_ease": fre,
                "numeric_mentions": num_count,
                "numbers_per_100_words": round(nums_per_100, 2),
                "buzzword_hits": buzzword_hits,
                "placeholder_count": len(placeholders),
            },
            strengths=clarity_strengths,
            gaps=clarity_gaps,
        )

        # ---- 2. COMPLETENESS ----
        req_secs = [_norm_key(s) for s in rfp.required_sections]
        missing_sections: list[str] = []
        thin_sections: list[str] = []
        depth_scores: list[float] = []

        for rsec in req_secs:
            sec_obj = sec_by_key.get(rsec)
            if sec_obj is None:
                missing_sections.append(rsec)
                depth_scores.append(0.0)
                failure_codes.append("MISSING_REQUIRED_SECTION")
                prio = (
                    RevisionPriority.P0_BLOCKER
                    if rsec in {"executive_summary", "pricing_budget", "methodology", "timeline"}
                    else RevisionPriority.P1_HIGH
                )
                revisions.append(
                    RevisionItem(
                        priority=prio,
                        dimension="completeness",
                        target_section=rsec,
                        issue=f"Required RFP section '{rsec}' is completely missing.",
                        recommended_action=(
                            f"Add a dedicated '{rsec.replace('_', ' ').title()}' section with at least "
                            f"{rfp.min_section_words} substantive words addressing client expectations."
                        ),
                    )
                )
            else:
                wc = len(tokenize(sec_obj.content))
                if wc < rfp.min_section_words:
                    thin_sections.append(rsec)
                    depth_scores.append(max(0.25, wc / rfp.min_section_words))
                    failure_codes.append("THIN_SECTION")
                    revisions.append(
                        RevisionItem(
                            priority=RevisionPriority.P2_MEDIUM,
                            dimension="completeness",
                            target_section=rsec,
                            issue=f"Section '{rsec}' is thin ({wc} words vs recommended >= {rfp.min_section_words}).",
                            recommended_action=(
                                f"Expand '{rsec.replace('_', ' ').title()}' with concrete deliverables, owners, "
                                "assumptions, and measurable outcomes."
                            ),
                        )
                    )
                else:
                    depth_scores.append(1.0)

        completeness_norm = round(
            sum(depth_scores) / max(1, len(depth_scores)), 4
        )
        comp_strengths = []
        comp_gaps = []
        if not missing_sections:
            comp_strengths.append(f"All {len(req_secs)} required executive sections are present.")
        else:
            comp_gaps.append(f"Missing {len(missing_sections)} required section(s): {', '.join(missing_sections)}.")
        if not thin_sections and not missing_sections:
            comp_strengths.append(
                f"Every required section meets the >= {rfp.min_section_words}-word substance floor."
            )
        elif thin_sections:
            comp_gaps.append(f"Thin section(s) below {rfp.min_section_words} words: {', '.join(thin_sections)}.")

        completeness_dim = DimensionScore(
            dimension="completeness",
            weight=w.completeness,
            score_out_of_5=round(completeness_norm * 5.0, 2),
            normalized_score=completeness_norm,
            signals={
                "required_sections": len(req_secs),
                "present_required_sections": len(req_secs) - len(missing_sections),
                "missing_sections": len(missing_sections),
                "thin_sections": len(thin_sections),
                "total_word_count": total_words,
            },
            strengths=comp_strengths,
            gaps=comp_gaps,
        )

        # ---- 3. STRUCTURE ----
        order_score = _order_concordance(present_order, req_secs)
        starts_with_exec = bool(present_order and present_order[0] == "executive_summary")
        has_bullets = bool(re.search(r"(?:^|\n)\s*[-*•]\s+\S", full_text))
        has_numbered = bool(re.search(r"(?:^|\n)\s*\d+[.)]\s+\S", full_text))
        has_table = bool(re.search(r"\|.+\|\s*\n\s*\|[-: |]+\|", full_text))
        artifact_score = min(
            1.0,
            (0.45 if has_bullets else 0.0)
            + (0.35 if has_numbered else 0.0)
            + (0.35 if has_table else 0.0),
        )

        # Section length balance (penalize extreme concentration where 1 section holds > 55% of words)
        sec_word_counts = [len(tokenize(s.content)) for s in proposal.sections]
        max_share = max(sec_word_counts) / max(1, sum(sec_word_counts))
        if len(proposal.sections) == 1:
            balance_score = 0.25
        elif max_share <= 0.38:
            balance_score = 1.0
        elif max_share <= 0.55:
            balance_score = 0.72
        else:
            balance_score = 0.40

        exec_sec = sec_by_key.get("executive_summary")
        exec_concise = (
            exec_sec is not None and 25 <= len(tokenize(exec_sec.content)) <= 260
        )

        structure_norm = round(
            max(
                0.0,
                min(
                    1.0,
                    0.35 * order_score
                    + 0.25 * artifact_score
                    + 0.20 * balance_score
                    + (0.12 if starts_with_exec else 0.0)
                    + (0.08 if exec_concise else 0.0),
                ),
            ),
            4,
        )
        struct_strengths: list[str] = []
        struct_gaps: list[str] = []
        if starts_with_exec:
            struct_strengths.append("Opens cleanly with an Executive Summary.")
        else:
            struct_gaps.append("Does not open with the Executive Summary.")
            revisions.append(
                RevisionItem(
                    priority=RevisionPriority.P2_MEDIUM,
                    dimension="structure",
                    target_section="executive_summary",
                    issue="Proposal does not lead with an Executive Summary section.",
                    recommended_action="Move or add a concise Executive Summary as Section 1 summarizing scope, value, timeline, and investment.",
                )
            )
        if order_score < 0.75:
            struct_gaps.append(f"Section ordering diverges from logical RFP sequence (concordance={order_score:.2f}).")
            failure_codes.append("POOR_SECTION_ORDER")
            revisions.append(
                RevisionItem(
                    priority=RevisionPriority.P3_LOW,
                    dimension="structure",
                    target_section="document_wide",
                    issue=f"Logical section order concordance is {order_score:.2f}.",
                    recommended_action=f"Reorder sections to follow canonical flow: {', '.join(req_secs)}.",
                )
            )
        if artifact_score < 0.40:
            struct_gaps.append("Lacks scannable formatting artifacts (bulleted lists, numbered phases, or summary tables).")
            failure_codes.append("MISSING_STRUCTURED_ARTIFACTS")
            revisions.append(
                RevisionItem(
                    priority=RevisionPriority.P2_MEDIUM,
                    dimension="structure",
                    target_section="timeline",
                    issue="Dense narrative lacks bullets, numbered phases, or tables.",
                    recommended_action="Add milestone/pricing Markdown tables and bulleted deliverable checklists for executive scannability.",
                )
            )
        else:
            used_arts = [
                lbl
                for lbl, ok in (
                    ("bullets", has_bullets),
                    ("numbered phases", has_numbered),
                    ("tables", has_table),
                )
                if ok
            ]
            struct_strengths.append(f"Uses scannable formatting ({', '.join(used_arts)}).")
        if balance_score < 0.60:
            struct_gaps.append(f"Unbalanced section distribution (largest section holds {max_share:.0%} of words).")
            failure_codes.append("UNBALANCED_SECTIONS")

        structure_dim = DimensionScore(
            dimension="structure",
            weight=w.structure,
            score_out_of_5=round(structure_norm * 5.0, 2),
            normalized_score=structure_norm,
            signals={
                "order_concordance": round(order_score, 4),
                "starts_with_executive_summary": starts_with_exec,
                "has_bullets": has_bullets,
                "has_numbered_lists": has_numbered,
                "has_tables": has_table,
                "max_section_word_share": round(max_share, 4),
            },
            strengths=struct_strengths,
            gaps=struct_gaps,
        )

        # ---- 4. RFP ALIGNMENT & COMMERCIAL GATES ----
        trace_rows: list[RequirementCoverage] = []
        weighted_cov_num = 0.0
        weighted_cov_den = 0.0
        missing_must_haves = 0
        partial_must_haves = 0

        for req in rfp.requirements:
            req_weight = _PRIORITY_WEIGHT[req.priority]
            weighted_cov_den += req_weight

            matched_kw: list[str] = []
            missing_kw: list[str] = []
            for kw in req.required_keywords:
                if kw.lower() in full_low or lexical_overlap_recall(full_text, kw) >= 0.85:
                    matched_kw.append(kw)
                else:
                    missing_kw.append(kw)

            kw_ratio = (
                len(matched_kw) / len(req.required_keywords)
                if req.required_keywords
                else lexical_overlap_recall(full_text, req.description)
            )
            desc_recall = lexical_overlap_recall(full_text, f"{req.title} {req.description}")

            # Identify sections best matching this requirement
            matched_secs: list[str] = []
            quant_in_matched = False
            for sec in proposal.sections:
                sec_low = sec.content.lower()
                sec_kw_hits = sum(
                    1
                    for kw in req.required_keywords
                    if kw.lower() in sec_low or lexical_overlap_recall(sec.content, kw) >= 0.85
                )
                sec_rec = lexical_overlap_recall(sec.content, f"{req.title} {req.description}")
                if (req.required_keywords and sec_kw_hits >= max(1, len(req.required_keywords) // 2)) or sec_rec >= 0.40:
                    matched_secs.append(sec.section_key)
                    if extract_numbers(sec.content):
                        quant_in_matched = True

            # Check quantification requirement
            quant_ok = (not req.requires_quantification) or quant_in_matched

            raw_cov = (
                0.70 * kw_ratio + 0.30 * desc_recall
                if req.required_keywords
                else desc_recall
            )
            if not quant_ok:
                raw_cov = max(0.0, raw_cov - 0.18)
                failure_codes.append("MISSING_REQUIREMENT_QUANTIFICATION")
            cov_score = round(max(0.0, min(1.0, raw_cov)), 4)

            if cov_score >= 0.72 and not (req.required_keywords and kw_ratio < 0.65) and quant_ok:
                cov_status = CoverageStatus.COVERED
                note = f"Addressed in {', '.join(matched_secs) or 'proposal body'}."
            elif cov_score >= 0.35:
                cov_status = CoverageStatus.PARTIALLY_COVERED
                note = (
                    f"Partial coverage; missing keywords: {missing_kw}."
                    if missing_kw
                    else "Partial topical overlap; add explicit commitment details."
                )
                if not quant_ok:
                    note += " Missing numeric target/quantification."
            else:
                cov_status = CoverageStatus.MISSING
                note = (
                    f"Not addressed; missing keywords: {missing_kw}."
                    if missing_kw
                    else "Requirement topic not found in proposal sections."
                )

            weighted_cov_num += req_weight * cov_score
            target_sec = req.expected_section or (matched_secs[0] if matched_secs else "methodology")

            if req.priority == RequirementPriority.MUST_HAVE:
                if cov_status == CoverageStatus.MISSING:
                    missing_must_haves += 1
                    failure_codes.append("MISSING_MUST_HAVE_REQUIREMENT")
                    revisions.append(
                        RevisionItem(
                            priority=RevisionPriority.P0_BLOCKER,
                            dimension="rfp_alignment",
                            target_section=target_sec,
                            req_id=req.req_id,
                            issue=f"Must-have RFP requirement {req.req_id} ('{req.title}') is MISSING.",
                            recommended_action=(
                                f"Explicitly address '{req.description}' in '{target_sec}'"
                                + (f", covering: {', '.join(missing_kw)}." if missing_kw else ".")
                            ),
                        )
                    )
                elif cov_status == CoverageStatus.PARTIALLY_COVERED:
                    partial_must_haves += 1
                    failure_codes.append("PARTIAL_MUST_HAVE_REQUIREMENT")
                    revisions.append(
                        RevisionItem(
                            priority=RevisionPriority.P1_HIGH,
                            dimension="rfp_alignment",
                            target_section=target_sec,
                            req_id=req.req_id,
                            issue=f"Must-have requirement {req.req_id} ('{req.title}') is only partially addressed.",
                            recommended_action=(
                                f"Close coverage gap in '{target_sec}'"
                                + (f" by adding: {', '.join(missing_kw)}" if missing_kw else "")
                                + (" with quantified targets/SLAs." if not quant_ok else ".")
                            ),
                        )
                    )
            elif req.priority == RequirementPriority.SHOULD_HAVE and cov_status != CoverageStatus.COVERED:
                revisions.append(
                    RevisionItem(
                        priority=RevisionPriority.P2_MEDIUM,
                        dimension="rfp_alignment",
                        target_section=target_sec,
                        req_id=req.req_id,
                        issue=f"Should-have requirement {req.req_id} ('{req.title}') is {cov_status.value}.",
                        recommended_action=(
                            f"Strengthen '{target_sec}' to explicitly address '{req.title}'"
                            + (f" ({', '.join(missing_kw)})." if missing_kw else ".")
                        ),
                    )
                )
            elif req.priority == RequirementPriority.NICE_TO_HAVE and cov_status == CoverageStatus.MISSING:
                revisions.append(
                    RevisionItem(
                        priority=RevisionPriority.P3_LOW,
                        dimension="rfp_alignment",
                        target_section=target_sec,
                        req_id=req.req_id,
                        issue=f"Optional differentiator {req.req_id} ('{req.title}') is unaddressed.",
                        recommended_action=f"Consider adding '{req.title}' as an optional value-add in '{target_sec}'.",
                    )
                )

            trace_rows.append(
                RequirementCoverage(
                    req_id=req.req_id,
                    title=req.title,
                    priority=req.priority,
                    status=cov_status,
                    coverage_score=cov_score,
                    matched_sections=matched_secs,
                    matched_keywords=matched_kw,
                    missing_keywords=missing_kw,
                    quantification_satisfied=quant_ok,
                    notes=note,
                )
            )

        req_alignment_base = weighted_cov_num / max(1e-9, weighted_cov_den)

        # Commercial gates: budget cap & duration ceiling
        budget_ok: bool | None = None
        gate_penalty = 0.0
        if rfp.budget_cap_usd is not None and proposal.proposed_budget_usd is not None:
            budget_ok = proposal.proposed_budget_usd <= rfp.budget_cap_usd
            if not budget_ok:
                over_by = proposal.proposed_budget_usd - rfp.budget_cap_usd
                gate_penalty += 0.22
                failure_codes.append("BUDGET_CAP_EXCEEDED")
                revisions.append(
                    RevisionItem(
                        priority=RevisionPriority.P0_BLOCKER,
                        dimension="rfp_alignment",
                        target_section="pricing_budget",
                        issue=(
                            f"Proposed budget (${proposal.proposed_budget_usd:,.0f}) exceeds "
                            f"RFP cap (${rfp.budget_cap_usd:,.0f}) by ${over_by:,.0f}."
                        ),
                        recommended_action="Descoping optional items or re-phasing milestones to fit within the client budget ceiling.",
                    )
                )

        timeline_ok: bool | None = None
        if rfp.max_duration_weeks is not None and proposal.proposed_duration_weeks is not None:
            timeline_ok = proposal.proposed_duration_weeks <= rfp.max_duration_weeks
            if not timeline_ok:
                over_wks = proposal.proposed_duration_weeks - rfp.max_duration_weeks
                gate_penalty += 0.16
                failure_codes.append("TIMELINE_EXCEEDED")
                revisions.append(
                    RevisionItem(
                        priority=RevisionPriority.P1_HIGH,
                        dimension="rfp_alignment",
                        target_section="timeline",
                        issue=(
                            f"Proposed duration ({proposal.proposed_duration_weeks} weeks) exceeds "
                            f"RFP maximum ({rfp.max_duration_weeks} weeks) by {over_wks} week(s)."
                        ),
                        recommended_action="Parallelize workstreams or adjust Phase 1 MVP cutoff to meet the target deadline.",
                    )
                )

        alignment_norm = round(max(0.0, min(1.0, req_alignment_base - gate_penalty)), 4)
        covered_cnt = sum(1 for r in trace_rows if r.status == CoverageStatus.COVERED)
        align_strengths: list[str] = []
        align_gaps: list[str] = []
        if missing_must_haves == 0 and partial_must_haves == 0:
            align_strengths.append("All must-have RFP requirements are fully covered.")
        else:
            align_gaps.append(
                f"Must-have requirement gaps: {missing_must_haves} missing, {partial_must_haves} partial."
            )
        if budget_ok is True:
            align_strengths.append("Proposed budget is within the client RFP ceiling.")
        elif budget_ok is False:
            align_gaps.append("Proposed budget exceeds the client RFP ceiling.")
        if timeline_ok is True:
            align_strengths.append("Proposed delivery schedule meets the client deadline.")
        elif timeline_ok is False:
            align_gaps.append("Proposed delivery schedule exceeds the client deadline.")

        alignment_dim = DimensionScore(
            dimension="rfp_alignment",
            weight=w.rfp_alignment,
            score_out_of_5=round(alignment_norm * 5.0, 2),
            normalized_score=alignment_norm,
            signals={
                "total_requirements": len(trace_rows),
                "covered_requirements": covered_cnt,
                "missing_must_haves": missing_must_haves,
                "partial_must_haves": partial_must_haves,
                "budget_compliant": budget_ok if budget_ok is not None else "n/a",
                "timeline_compliant": timeline_ok if timeline_ok is not None else "n/a",
            },
            strengths=align_strengths,
            gaps=align_gaps,
        )

        dimensions = [clarity_dim, completeness_dim, structure_dim, alignment_dim]
        weighted_norm = round(sum(d.weight * d.normalized_score for d in dimensions), 4)
        weighted_5 = round(weighted_norm * 5.0, 2)

        has_p0 = any(rev.priority == RevisionPriority.P0_BLOCKER for rev in revisions)
        if (
            weighted_norm >= 0.82
            and alignment_norm >= 0.80
            and not has_p0
            and not missing_sections
            and not thin_sections
            and missing_must_haves == 0
            and partial_must_haves == 0
            and budget_ok is not False
            and timeline_ok is not False
        ):
            readiness = ReadinessDecision.READY_FOR_SUBMISSION
        elif (
            weighted_norm >= 0.68
            and missing_must_haves == 0
            and budget_ok is not False
            and not placeholders
        ):
            readiness = ReadinessDecision.MINOR_REVISIONS
        elif weighted_norm >= 0.45:
            readiness = ReadinessDecision.MAJOR_REVISIONS
        else:
            readiness = ReadinessDecision.DO_NOT_SUBMIT

        matches_expected: bool | None = None
        if proposal.expected_readiness is not None:
            matches_expected = readiness == proposal.expected_readiness
            if not matches_expected:
                failure_codes.append("READINESS_CALIBRATION_MISMATCH")

        revisions.sort(
            key=lambda r: (
                _REVISION_SORT_ORDER[r.priority],
                r.dimension,
                r.target_section,
                r.req_id or "",
            )
        )
        p0_cnt = sum(1 for r in revisions if r.priority == RevisionPriority.P0_BLOCKER)
        p1_cnt = sum(1 for r in revisions if r.priority == RevisionPriority.P1_HIGH)

        exec_summary = (
            f"{proposal.vendor_name} — '{proposal.title}': {weighted_5:.2f}/5.00 "
            f"({weighted_norm:.1%}), decision={readiness.value}. "
            f"Requirements covered: {covered_cnt}/{len(trace_rows)} "
            f"(missing must-haves={missing_must_haves}); "
            f"revisions={len(revisions)} (P0={p0_cnt}, P1={p1_cnt})."
        )

        return ProposalEvalResult(
            proposal_id=proposal.proposal_id,
            rfp_id=proposal.rfp_id,
            title=proposal.title,
            vendor_name=proposal.vendor_name,
            weighted_score_out_of_5=weighted_5,
            normalized_score=weighted_norm,
            readiness=readiness,
            expected_readiness=proposal.expected_readiness,
            matches_expected=matches_expected,
            budget_compliant=budget_ok,
            timeline_compliant=timeline_ok,
            total_word_count=total_words,
            missing_sections=missing_sections,
            thin_sections=thin_sections,
            placeholders_found=placeholders,
            buzzwords_found=buzzwords,
            dimensions=dimensions,
            traceability_matrix=trace_rows,
            revision_feedback=revisions,
            failure_codes=sorted(set(failure_codes)),
            executive_summary=exec_summary,
        )

    def evaluate(
        self,
        dataset: ProposalRubricDataset,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        rfp_map = {r.rfp_id: r for r in dataset.rfps}
        results = [
            self.evaluate_proposal(p, rfp_map[p.rfp_id], weights=dataset.weights)
            for p in dataset.proposals
        ]
        checks: list[CheckResult] = []
        dim_check_ids = {
            "clarity": (
                "PROP-CLARITY",
                {"UNRESOLVED_PLACEHOLDER", "HIGH_BUZZWORD_DENSITY", "LOW_QUANTIFICATION", "LOW_CLARITY"},
            ),
            "completeness": (
                "PROP-COMPLETENESS",
                {"MISSING_REQUIRED_SECTION", "THIN_SECTION"},
            ),
            "structure": (
                "PROP-STRUCTURE",
                {"POOR_SECTION_ORDER", "MISSING_STRUCTURED_ARTIFACTS", "UNBALANCED_SECTIONS"},
            ),
            "rfp_alignment": (
                "PROP-ALIGNMENT",
                {
                    "MISSING_MUST_HAVE_REQUIREMENT",
                    "PARTIAL_MUST_HAVE_REQUIREMENT",
                    "MISSING_REQUIREMENT_QUANTIFICATION",
                    "BUDGET_CAP_EXCEEDED",
                    "TIMELINE_EXCEEDED",
                    "READINESS_CALIBRATION_MISMATCH",
                },
            ),
        }

        for res in results:
            for dim in res.dimensions:
                chk_id, allowed_codes = dim_check_ids[dim.dimension]
                codes = [c for c in res.failure_codes if c in allowed_codes]
                has_blocker = any(
                    c
                    in {
                        "UNRESOLVED_PLACEHOLDER",
                        "MISSING_MUST_HAVE_REQUIREMENT",
                        "BUDGET_CAP_EXCEEDED",
                        "READINESS_CALIBRATION_MISMATCH",
                    }
                    for c in codes
                )
                if dim.normalized_score >= 0.80 and not has_blocker and not codes:
                    st, sev = CheckStatus.PASS, Severity.INFO
                elif dim.normalized_score >= 0.60 and not has_blocker:
                    st, sev = CheckStatus.WARN, Severity.MEDIUM
                else:
                    st = CheckStatus.FAIL
                    sev = Severity.CRITICAL if has_blocker else Severity.HIGH

                msg = (
                    f"{dim.dimension}: {dim.score_out_of_5:.2f}/5.00 ({dim.normalized_score:.1%})"
                    + (f" — gaps: {'; '.join(dim.gaps)}" if dim.gaps else " — meets rubric bar.")
                )
                checks.append(
                    CheckResult(
                        check_id=chk_id,
                        item_id=res.proposal_id,
                        status=st,
                        score=dim.normalized_score,
                        severity=sev,
                        failure_codes=codes,
                        message=msg,
                        metadata={
                            "vendor_name": res.vendor_name,
                            "score_out_of_5": dim.score_out_of_5,
                            "readiness": res.readiness.value,
                        },
                    )
                )

        overall_score = round(
            sum(r.normalized_score for r in results) / len(results), 4
        )
        passed, warned, failed, total = summarize_check_counts(checks)
        status = derive_status(overall_score, failed, warned, pass_threshold=0.80, warn_threshold=0.55)

        ranked = sorted(results, key=lambda r: (-r.normalized_score, r.proposal_id))
        total_revs = sum(len(r.revision_feedback) for r in results)
        p0_total = sum(
            1
            for r in results
            for rev in r.revision_feedback
            if rev.priority == RevisionPriority.P0_BLOCKER
        )
        labeled = [r for r in results if r.matches_expected is not None]
        cal_acc = (
            round(sum(1 for r in labeled if r.matches_expected) / len(labeled), 4)
            if labeled
            else None
        )

        notes = [
            f"Scored {len(results)} proposal(s) across {len(dataset.rfps)} RFP brief(s). "
            f"Top-ranked: {ranked[0].proposal_id} ({ranked[0].vendor_name}, "
            f"{ranked[0].weighted_score_out_of_5:.2f}/5.00, {ranked[0].readiness.value}).",
            f"Generated {total_revs} prioritized revision item(s) including {p0_total} P0 blocker(s).",
        ]
        if cal_acc is not None:
            notes.append(
                f"Readiness gate calibration: {sum(1 for r in labeled if r.matches_expected)}/"
                f"{len(labeled)} ({cal_acc:.1%})."
            )

        summary_metrics = {
            "total_rfps": len(dataset.rfps),
            "total_proposals": len(results),
            "ready_for_submission_count": sum(
                1 for r in results if r.readiness == ReadinessDecision.READY_FOR_SUBMISSION
            ),
            "minor_revisions_count": sum(
                1 for r in results if r.readiness == ReadinessDecision.MINOR_REVISIONS
            ),
            "major_revisions_count": sum(
                1 for r in results if r.readiness == ReadinessDecision.MAJOR_REVISIONS
            ),
            "do_not_submit_count": sum(
                1 for r in results if r.readiness == ReadinessDecision.DO_NOT_SUBMIT
            ),
            "mean_score_out_of_5": round(
                sum(r.weighted_score_out_of_5 for r in results) / len(results), 2
            ),
            "mean_normalized_score": overall_score,
            "total_revision_items": total_revs,
            "p0_blocker_items": p0_total,
            "top_proposal_id": ranked[0].proposal_id,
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
                "ranking": [
                    {
                        "proposal_id": r.proposal_id,
                        "vendor_name": r.vendor_name,
                        "score_out_of_5": r.weighted_score_out_of_5,
                        "readiness": r.readiness.value,
                    }
                    for r in ranked
                ],
                "proposal_results": [r.model_dump(mode="json") for r in results],
            },
        )
