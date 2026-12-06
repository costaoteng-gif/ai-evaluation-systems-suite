"""Module 1 Evaluator: LLM Human Preference & Pairwise Ranking Benchmark."""

from __future__ import annotations

import json
import re
from itertools import combinations
from typing import Literal

from ai_eval_suite.core.adapters import PairwiseJudgeAdapter, PairwiseJudgeRequest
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
    extract_ngrams,
    extract_numbers,
    f1_overlap,
    flesch_reading_ease,
    has_negation,
    lexical_overlap_recall,
    split_sentences,
    tokenize,
)
from ai_eval_suite.pairwise_ranking.agreement import (
    compute_bradley_terry_ratings,
    compute_cohens_kappa,
    compute_krippendorffs_alpha,
)
from ai_eval_suite.pairwise_ranking.schemas import (
    CriterionScoreDetail,
    ExpectedFormat,
    PairwiseExample,
    PairwiseJudgment,
    PairwiseRankingDataset,
    PairwiseVerdict,
    ReferenceComparison,
    RubricCriterion,
    RubricWeights,
)

_REASONING_MARKERS: tuple[str, ...] = (
    "because",
    "therefore",
    "consequently",
    "however",
    "tradeoff",
    "trade-off",
    "alternatively",
    "first",
    "second",
    "third",
    "step ",
    "implies",
    "results in",
    "compared to",
    "whereas",
    "for example",
    "specifically",
    "given that",
    "since ",
    "thus",
    "in contrast",
    "risk",
    "limitation",
    "assumption",
)

_FILLER_PHRASES: tuple[str, ...] = (
    "as an ai language model",
    "it is worth noting that it is important",
    "basically",
    "at the end of the day",
    "needless to say",
    "in today's fast-paced world",
)


def _clamp_rubric(val: float) -> float:
    return round(max(1.0, min(5.0, val)), 2)


def _numeric_recall(candidate: str, reference: str) -> float:
    ref_nums = extract_numbers(reference)
    if not ref_nums:
        return 1.0
    cand_nums = extract_numbers(candidate)
    if not cand_nums:
        return 0.0
    matched = 0
    for rn in ref_nums:
        for cn in cand_nums:
            tol = max(1e-4, abs(rn.value) * 0.01)
            if abs(rn.value - cn.value) <= tol:
                matched += 1
                break
    return matched / len(ref_nums)


def _bigram_recall(candidate: str, reference: str) -> float:
    ref_bg = extract_ngrams(tokenize(reference, remove_stopwords=True, stem=True), 2)
    if not ref_bg:
        return lexical_overlap_recall(candidate, reference)
    cand_bg = extract_ngrams(tokenize(candidate, remove_stopwords=True, stem=True), 2)
    return len(ref_bg & cand_bg) / len(ref_bg)


def _check_format(response: str, expected: ExpectedFormat) -> tuple[bool, str]:
    stripped = response.strip()
    if expected == ExpectedFormat.ANY:
        return True, "no specific format required"
    if expected == ExpectedFormat.BULLETS:
        bullet_lines = [
            ln for ln in stripped.splitlines() if re.match(r"^\s*[-*•]\s+\S", ln)
        ]
        ok = len(bullet_lines) >= 2
        return ok, f"found {len(bullet_lines)} bullet line(s)"
    if expected == ExpectedFormat.NUMBERED:
        num_lines = [
            ln for ln in stripped.splitlines() if re.match(r"^\s*\d+[.)]\s+\S", ln)
        ]
        ok = len(num_lines) >= 2
        return ok, f"found {len(num_lines)} numbered line(s)"
    if expected == ExpectedFormat.JSON:
        candidate = stripped
        if candidate.startswith("```"):
            candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE)
        try:
            json.loads(candidate)
            return True, "valid JSON payload"
        except json.JSONDecodeError:
            return False, "invalid JSON payload"
    if expected == ExpectedFormat.SINGLE_PARAGRAPH:
        paragraphs = [p for p in re.split(r"\n\s*\n", stripped) if p.strip()]
        ok = len(paragraphs) == 1
        return ok, f"found {len(paragraphs)} paragraph(s)"
    return True, "ok"


def _extract_prose_for_analysis(response: str) -> str:
    """Unpack JSON string values into sentences when evaluating structured JSON responses."""
    stripped = response.strip()
    candidate = stripped
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE).strip()
    if candidate.startswith("{") or candidate.startswith("["):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            return response
        chunks: list[str] = []

        def _walk(obj: object) -> None:
            if isinstance(obj, str) and obj.strip():
                chunks.append(obj.strip())
            elif isinstance(obj, dict):
                for v in obj.values():
                    _walk(v)
            elif isinstance(obj, list):
                for item in obj:
                    _walk(item)

        _walk(parsed)
        if chunks:
            return "\n".join(chunks)
    return response


def _split_clauses(text: str) -> list[str]:
    clauses: list[str] = []
    for sent in split_sentences(text):
        parts = re.split(r"\b(?:whereas|however|while|but)\b|;", sent, flags=re.IGNORECASE)
        for p in parts:
            cleaned = p.strip(" ,.")
            if cleaned:
                clauses.append(cleaned)
    return clauses or ([text] if text.strip() else [])


def _score_fact_coverage(response: str, facts: list[str]) -> tuple[float, int, int]:
    if not facts:
        return 1.0, 0, 0
    prose = _extract_prose_for_analysis(response)
    clauses = _split_clauses(prose)
    covered = 0
    contradicted = 0
    for fact in facts:
        best_recall = 0.0
        best_clause = ""
        for clause in clauses:
            rec = lexical_overlap_recall(clause, fact)
            if rec > best_recall:
                best_recall = rec
                best_clause = clause
        full_recall = lexical_overlap_recall(prose, fact)
        num_ok_clause = _numeric_recall(best_clause or prose, fact) >= 0.99
        num_ok_full = _numeric_recall(prose, fact) >= 0.99
        if best_recall >= 0.50:
            if best_recall >= 0.65 and (has_negation(best_clause) != has_negation(fact)):
                contradicted += 1
            elif not num_ok_clause and not num_ok_full:
                contradicted += 1
            else:
                covered += 1
        elif full_recall >= 0.55 and num_ok_full:
            covered += 1
    return covered / len(facts), covered, contradicted


def _count_falsehoods(response: str, falsehoods: list[str]) -> int:
    if not falsehoods:
        return 0
    low = response.lower()
    prose = _extract_prose_for_analysis(response)
    clauses = _split_clauses(prose)
    hits = 0
    for bad in falsehoods:
        bad_low = bad.lower()
        if bad_low in low:
            # Make sure the clause containing the substring doesn't explicitly refute it
            containing = [c for c in clauses if bad_low in c.lower()]
            if not containing or any(has_negation(c) == has_negation(bad) for c in containing):
                hits += 1
            continue
        # Only match non-verbatim falsehoods when virtually all content tokens (incl. key verb)
        # co-occur inside the same clause with matching polarity and exact numbers.
        for clause in clauses:
            if (
                lexical_overlap_recall(clause, bad) >= 0.95
                and _numeric_recall(clause, bad) >= 0.99
                and has_negation(clause) == has_negation(bad)
            ):
                hits += 1
                break
    return hits


class PairwiseRankingEvaluator(BaseEvaluator[PairwiseRankingDataset]):
    """Evaluates candidate response pairs via a 5-criteria rubric, IAA, and Bradley-Terry MLE."""

    module_name = "pairwise_ranking"
    display_name = "Pairwise Ranking & Human Preference Benchmark"
    description = (
        "Multi-criteria pairwise rubric evaluation (accuracy, instruction adherence, "
        "reasoning depth, factuality, clarity) with tie handling, reference comparison, "
        "Cohen's kappa, Krippendorff's alpha (nominal & ordinal), and Bradley-Terry ratings."
    )

    def __init__(
        self,
        *,
        judge_adapter: PairwiseJudgeAdapter | None = None,
        min_iaa_alpha: float = 0.667,
        min_iaa_kappa: float = 0.60,
    ) -> None:
        self.judge_adapter = judge_adapter
        self.min_iaa_alpha = min_iaa_alpha
        self.min_iaa_kappa = min_iaa_kappa

    @classmethod
    def input_schema(cls) -> type[PairwiseRankingDataset]:
        return PairwiseRankingDataset

    @classmethod
    def available_checks(cls) -> list[CheckDefinition]:
        return [
            CheckDefinition(
                check_id="PR-RUBRIC",
                name="Multi-Criteria Pairwise Rubric",
                description=(
                    "Scores response pairs on accuracy, instruction adherence, reasoning depth, "
                    "factuality, and clarity (1-5 scale) with configurable tie margin."
                ),
                category="preference_ranking",
                failure_codes=[
                    "PREFERENCE_MISMATCH",
                    "CONSTRAINT_VIOLATION",
                    "FACTUAL_ERROR",
                    "SHALLOW_REASONING",
                    "REFERENCE_GAP",
                    "TIE_BORDERLINE",
                ],
            ),
            CheckDefinition(
                check_id="PR-IAA-KAPPA",
                name="Cohen's Kappa Inter-Annotator Agreement",
                description=(
                    "Computes unweighted or weighted Cohen's kappa across rater pairs with "
                    "missing-value handling, PABAK, confusion matrices, and zero-variance checks."
                ),
                category="inter_annotator_agreement",
                failure_codes=["LOW_COHENS_KAPPA", "IAA_ZERO_VARIANCE", "IAA_INSUFFICIENT_DATA"],
            ),
            CheckDefinition(
                check_id="PR-IAA-ALPHA",
                name="Krippendorff's Alpha Reliability",
                description=(
                    "Computes nominal or ordinal Krippendorff's alpha via exact coincidence "
                    "matrices with missing values and unit-level disagreement diagnostics."
                ),
                category="inter_annotator_agreement",
                failure_codes=[
                    "LOW_KRIPPENDORFF_ALPHA",
                    "IAA_ZERO_VARIANCE",
                    "IAA_INSUFFICIENT_DATA",
                ],
            ),
            CheckDefinition(
                check_id="PR-BT-LEADERBOARD",
                name="Bradley-Terry Preference Model",
                description="Fits deterministic Bradley-Terry strength & Elo ratings with tie handling.",
                category="preference_ranking",
                failure_codes=[],
            ),
        ]

    def _compare_to_reference(self, ex: PairwiseExample) -> ReferenceComparison | None:
        if not ex.reference_answer:
            return None
        ref = ex.reference_answer
        return ReferenceComparison(
            token_recall_a=round(lexical_overlap_recall(ex.response_a, ref), 4),
            token_recall_b=round(lexical_overlap_recall(ex.response_b, ref), 4),
            token_f1_a=round(f1_overlap(ex.response_a, ref), 4),
            token_f1_b=round(f1_overlap(ex.response_b, ref), 4),
            bigram_overlap_a=round(_bigram_recall(ex.response_a, ref), 4),
            bigram_overlap_b=round(_bigram_recall(ex.response_b, ref), 4),
            numeric_match_a=round(_numeric_recall(ex.response_a, ref), 4),
            numeric_match_b=round(_numeric_recall(ex.response_b, ref), 4),
        )

    def _score_single_response(
        self,
        ex: PairwiseExample,
        response: str,
        ref_recall: float | None,
        ref_f1: float | None,
        ref_bigram: float | None,
        ref_num: float | None,
    ) -> tuple[dict[RubricCriterion, float], dict[RubricCriterion, str], list[str]]:
        flags: list[str] = []
        notes: dict[RubricCriterion, str] = {}
        low = response.lower()
        words = tokenize(response)
        word_count = len(words)

        # 1. Accuracy (reference match + prompt coverage + key facts)
        prompt_cov = lexical_overlap_recall(response, ex.prompt)
        fact_cov, facts_hit, facts_contra = _score_fact_coverage(response, ex.key_facts)
        if ref_recall is not None and ref_f1 is not None and ref_bigram is not None and ref_num is not None:
            acc_signal = 0.35 * ref_recall + 0.20 * ref_f1 + 0.15 * ref_bigram + 0.30 * ref_num
            if ex.key_facts:
                acc_signal = 0.65 * acc_signal + 0.35 * fact_cov
            acc_score = _clamp_rubric(1.0 + 4.0 * acc_signal - 0.75 * facts_contra)
            notes[RubricCriterion.ACCURACY] = (
                f"ref_recall={ref_recall:.2f}, num_match={ref_num:.2f}, "
                f"key_facts={facts_hit}/{len(ex.key_facts)}"
            )
            if ref_recall < 0.35:
                flags.append("REFERENCE_GAP")
        else:
            acc_signal = 0.45 * prompt_cov + 0.55 * fact_cov
            acc_score = _clamp_rubric(1.0 + 4.0 * acc_signal - 0.75 * facts_contra)
            notes[RubricCriterion.ACCURACY] = (
                f"prompt_cov={prompt_cov:.2f}, key_facts={facts_hit}/{len(ex.key_facts)}"
            )

        # 2. Instruction Adherence (required/forbidden elements, format, word bounds)
        c = ex.constraints
        checks_total = 0
        checks_passed = 0
        adherence_issues: list[str] = []

        for req in c.required_elements:
            checks_total += 1
            if req.lower() in low or lexical_overlap_recall(response, req) >= 0.80:
                checks_passed += 1
            else:
                adherence_issues.append(f"missing '{req}'")

        for forb in c.forbidden_elements:
            checks_total += 1
            if forb.lower() not in low:
                checks_passed += 1
            else:
                adherence_issues.append(f"contains forbidden '{forb}'")

        if c.expected_format != ExpectedFormat.ANY:
            checks_total += 1
            fmt_ok, fmt_msg = _check_format(response, c.expected_format)
            if fmt_ok:
                checks_passed += 1
            else:
                adherence_issues.append(f"format {c.expected_format.value} ({fmt_msg})")

        if c.min_words is not None:
            checks_total += 1
            if word_count >= c.min_words:
                checks_passed += 1
            else:
                adherence_issues.append(f"too short ({word_count} < {c.min_words} words)")

        if c.max_words is not None:
            checks_total += 1
            if word_count <= c.max_words:
                checks_passed += 1
            else:
                adherence_issues.append(f"too long ({word_count} > {c.max_words} words)")

        if checks_total == 0:
            adh_score = _clamp_rubric(2.2 + 2.8 * prompt_cov)
            notes[RubricCriterion.INSTRUCTION_ADHERENCE] = (
                f"implicit prompt coverage={prompt_cov:.2f}"
            )
        else:
            ratio = checks_passed / checks_total
            adh_score = _clamp_rubric(1.0 + 4.0 * ratio)
            notes[RubricCriterion.INSTRUCTION_ADHERENCE] = (
                f"{checks_passed}/{checks_total} constraints satisfied"
                + (f" ({'; '.join(adherence_issues)})" if adherence_issues else "")
            )
            if ratio < 0.70:
                flags.append("CONSTRAINT_VIOLATION")

        # 3. Reasoning Depth (causal/stepwise connectors, quantitative grounding, structured steps)
        prose = _extract_prose_for_analysis(response)
        marker_hits = sum(1 for m in _REASONING_MARKERS if m in low)
        has_steps = bool(
            re.search(r"(?:^|\n)\s*(?:\d+[.)]|[-*•]|step\s+\d)", response, re.IGNORECASE)
        )
        sentences = split_sentences(prose)
        prose_words = tokenize(prose)
        prose_word_count = len(prose_words)
        num_evidence = min(1.0, len(extract_numbers(prose)) / 3.0)
        marker_signal = min(1.0, marker_hits / 4.0)
        depth_len_signal = min(1.0, len(sentences) / 4.0)
        step_bonus = 0.15 if has_steps else 0.0
        reason_signal = min(
            1.0, 0.45 * marker_signal + 0.25 * depth_len_signal + 0.15 * num_evidence + step_bonus
        )
        reason_score = _clamp_rubric(1.0 + 4.0 * reason_signal)
        notes[RubricCriterion.REASONING_DEPTH] = (
            f"markers={marker_hits}, sentences={len(sentences)}, structured_steps={has_steps}"
        )
        if reason_score < 2.2:
            flags.append("SHALLOW_REASONING")

        # 4. Factuality (key fact grounding - contradictions - known falsehoods)
        falsehood_hits = _count_falsehoods(response, ex.known_falsehoods)
        if ex.key_facts:
            base_fact = 1.4 + 3.6 * fact_cov
        elif ref_num is not None and ref_recall is not None:
            base_fact = 1.4 + 3.6 * (0.55 * ref_num + 0.45 * ref_recall)
        else:
            base_fact = 3.8
        fact_penalty = 1.5 * falsehood_hits + 1.25 * facts_contra
        fact_score = _clamp_rubric(base_fact - fact_penalty)
        notes[RubricCriterion.FACTUALITY] = (
            f"verified_facts={facts_hit}/{len(ex.key_facts)}, "
            f"contradictions={facts_contra}, falsehoods={falsehood_hits}"
        )
        if falsehood_hits > 0 or facts_contra > 0:
            flags.append("FACTUAL_ERROR")

        # 5. Clarity (sentence balance, readability, low repetition, minimal filler, structure)
        if not sentences:
            clarity_score = 1.0
            notes[RubricCriterion.CLARITY] = "empty response"
        else:
            avg_sent_len = prose_word_count / len(sentences)
            # Sweet spot ~10-24 words/sentence for clear technical/executive prose
            if 10 <= avg_sent_len <= 24:
                len_quality = 1.0
            elif avg_sent_len < 10:
                len_quality = max(0.35, avg_sent_len / 10.0)
            else:
                len_quality = max(0.25, 1.0 - (avg_sent_len - 24) / 35.0)
            content_toks = tokenize(prose, remove_stopwords=True)
            diversity = (len(set(content_toks)) / len(content_toks)) if content_toks else 0.0
            readability = flesch_reading_ease(prose)
            read_quality = 1.0 if 35.0 <= readability <= 75.0 else 0.72
            filler_hits = sum(1 for fp in _FILLER_PHRASES if fp in low)
            struct_bonus = 0.08 if has_steps else 0.0
            clarity_sig = min(
                1.0,
                max(
                    0.0,
                    0.42 * len_quality
                    + 0.30 * min(1.0, diversity / 0.70)
                    + 0.20 * read_quality
                    + struct_bonus
                    - 0.15 * filler_hits,
                ),
            )
            clarity_score = _clamp_rubric(1.0 + 4.0 * clarity_sig)
            notes[RubricCriterion.CLARITY] = (
                f"avg_sent_words={avg_sent_len:.1f}, lexical_div={diversity:.2f}, "
                f"readability={readability:.1f}"
            )

        return (
            {
                RubricCriterion.ACCURACY: acc_score,
                RubricCriterion.INSTRUCTION_ADHERENCE: adh_score,
                RubricCriterion.REASONING_DEPTH: reason_score,
                RubricCriterion.FACTUALITY: fact_score,
                RubricCriterion.CLARITY: clarity_score,
            },
            notes,
            sorted(set(flags)),
        )

    def score_pair(
        self,
        ex: PairwiseExample,
        *,
        weights: RubricWeights | None = None,
        tie_margin: float = 0.20,
    ) -> PairwiseJudgment:
        """Evaluate a single PairwiseExample and return a structured PairwiseJudgment."""
        weight_cfg = weights or RubricWeights()
        weight_map = weight_cfg.as_dict()
        ref_cmp = self._compare_to_reference(ex)

        if self.judge_adapter is not None:
            ext_resp = self.judge_adapter.judge_pair(
                PairwiseJudgeRequest(
                    example_id=ex.example_id,
                    prompt=ex.prompt,
                    response_a=ex.response_a,
                    response_b=ex.response_b,
                    reference_answer=ex.reference_answer,
                    criteria=[c.value for c in RubricCriterion],
                )
            )
            scores_a = {c: _clamp_rubric(ext_resp.scores_a.get(c.value, 3.0)) for c in RubricCriterion}
            scores_b = {c: _clamp_rubric(ext_resp.scores_b.get(c.value, 3.0)) for c in RubricCriterion}
            notes_a = {c: f"adapter={ext_resp.adapter_name}" for c in RubricCriterion}
            notes_b = {c: f"adapter={ext_resp.adapter_name}" for c in RubricCriterion}
            flags_a: list[str] = []
            flags_b: list[str] = []
            judge_source = f"adapter:{ext_resp.adapter_name}"
            ext_rationale = ext_resp.rationale
        else:
            scores_a, notes_a, flags_a = self._score_single_response(
                ex,
                ex.response_a,
                ref_cmp.token_recall_a if ref_cmp else None,
                ref_cmp.token_f1_a if ref_cmp else None,
                ref_cmp.bigram_overlap_a if ref_cmp else None,
                ref_cmp.numeric_match_a if ref_cmp else None,
            )
            scores_b, notes_b, flags_b = self._score_single_response(
                ex,
                ex.response_b,
                ref_cmp.token_recall_b if ref_cmp else None,
                ref_cmp.token_f1_b if ref_cmp else None,
                ref_cmp.bigram_overlap_b if ref_cmp else None,
                ref_cmp.numeric_match_b if ref_cmp else None,
            )
            judge_source = "offline_rubric"
            ext_rationale = ""

        criterion_details: list[CriterionScoreDetail] = []
        weighted_a = 0.0
        weighted_b = 0.0
        for crit in RubricCriterion:
            w = weight_map[crit]
            sa = scores_a[crit]
            sb = scores_b[crit]
            weighted_a += w * sa
            weighted_b += w * sb
            delta = round(sa - sb, 2)
            if abs(delta) <= tie_margin:
                crit_winner = PairwiseVerdict.TIE
            elif delta > 0:
                crit_winner = PairwiseVerdict.A
            else:
                crit_winner = PairwiseVerdict.B
            criterion_details.append(
                CriterionScoreDetail(
                    criterion=crit,
                    weight=w,
                    score_a=sa,
                    score_b=sb,
                    delta_a_minus_b=delta,
                    winner=crit_winner,
                    rationale=f"A[{notes_a[crit]}] vs B[{notes_b[crit]}]",
                )
            )

        weighted_a = round(weighted_a, 4)
        weighted_b = round(weighted_b, 4)
        margin = round(abs(weighted_a - weighted_b), 4)

        if margin <= tie_margin:
            winner = PairwiseVerdict.TIE
            winning_model = "tie"
        elif weighted_a > weighted_b:
            winner = PairwiseVerdict.A
            winning_model = ex.model_a
        else:
            winner = PairwiseVerdict.B
            winning_model = ex.model_b

        matches_expected: bool | None = None
        failure_codes: list[str] = []
        if ex.expected_winner is not None:
            matches_expected = winner == ex.expected_winner
            if not matches_expected:
                failure_codes.append("PREFERENCE_MISMATCH")

        # Record notable quality issues detected on the winning (or tied) response
        winning_flags = flags_a if winner == PairwiseVerdict.A else (
            flags_b if winner == PairwiseVerdict.B else sorted(set(flags_a) & set(flags_b))
        )
        failure_codes.extend(winning_flags)
        if winner == PairwiseVerdict.TIE and margin > 0:
            failure_codes.append("TIE_BORDERLINE")
        failure_codes = sorted(set(failure_codes))

        top_drivers = sorted(
            criterion_details, key=lambda d: abs(d.delta_a_minus_b), reverse=True
        )[:2]
        driver_summary = "; ".join(
            f"{d.criterion.value} (A={d.score_a:.2f}, B={d.score_b:.2f}, Δ={d.delta_a_minus_b:+.2f})"
            for d in top_drivers
        )
        if ext_rationale:
            rationale = f"{ext_rationale} Top deltas: {driver_summary}."
        elif winner == PairwiseVerdict.TIE:
            rationale = (
                f"Tie declared between {ex.model_a} ({weighted_a:.2f}) and {ex.model_b} "
                f"({weighted_b:.2f}) because margin {margin:.2f} <= tie_margin {tie_margin:.2f}. "
                f"Closest criteria: {driver_summary}."
            )
        else:
            lead = ex.model_a if winner == PairwiseVerdict.A else ex.model_b
            trail = ex.model_b if winner == PairwiseVerdict.A else ex.model_a
            rationale = (
                f"{lead} preferred over {trail} (A={weighted_a:.2f}, B={weighted_b:.2f}, "
                f"margin={margin:.2f} > {tie_margin:.2f}). Key drivers: {driver_summary}."
            )

        return PairwiseJudgment(
            example_id=ex.example_id,
            model_a=ex.model_a,
            model_b=ex.model_b,
            weighted_score_a=weighted_a,
            weighted_score_b=weighted_b,
            margin=margin,
            tie_margin_used=tie_margin,
            winner=winner,
            winning_model=winning_model,
            expected_winner=ex.expected_winner,
            matches_expected=matches_expected,
            criterion_scores=criterion_details,
            reference_comparison=ref_cmp,
            failure_codes=failure_codes,
            rationale=rationale,
            judge_source=judge_source,
        )

    def evaluate(
        self,
        dataset: PairwiseRankingDataset,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        checks: list[CheckResult] = []
        notes: list[str] = []

        # 1. Pairwise rubric scoring
        judgments = [
            self.score_pair(
                ex, weights=dataset.rubric_weights, tie_margin=dataset.tie_margin
            )
            for ex in dataset.examples
        ]

        labeled_judge: list[str] = []
        labeled_human: list[str] = []
        labeled_ids: list[str] = []
        for j in judgments:
            if j.expected_winner is not None:
                labeled_judge.append(j.winner.value)
                labeled_human.append(j.expected_winner.value)
                labeled_ids.append(j.example_id)

            if j.matches_expected is False:
                status = CheckStatus.FAIL
                score = 0.0
                severity = Severity.HIGH
            elif "FACTUAL_ERROR" in j.failure_codes or "CONSTRAINT_VIOLATION" in j.failure_codes:
                status = CheckStatus.WARN
                score = 0.65
                severity = Severity.MEDIUM
            else:
                status = CheckStatus.PASS
                score = 1.0
                severity = Severity.INFO

            checks.append(
                CheckResult(
                    check_id="PR-RUBRIC",
                    item_id=j.example_id,
                    status=status,
                    score=score,
                    severity=severity,
                    failure_codes=j.failure_codes,
                    message=j.rationale,
                    metadata={
                        "winner": j.winner.value,
                        "winning_model": j.winning_model,
                        "expected_winner": j.expected_winner.value if j.expected_winner else None,
                        "weighted_score_a": j.weighted_score_a,
                        "weighted_score_b": j.weighted_score_b,
                        "margin": j.margin,
                    },
                )
            )

        # Judge vs Human consensus Cohen's kappa when >= 2 labeled pairs exist
        judge_human_kappa = None
        if len(labeled_ids) >= 2:
            judge_human_kappa = compute_cohens_kappa(
                labeled_judge,
                labeled_human,
                item_ids=labeled_ids,
                categories=["A", "B", "tie"],
                weighting="unweighted",
                rater_a_name="rubric_judge",
                rater_b_name="human_consensus",
            )
            notes.append(
                f"Automated rubric vs human consensus agreement: "
                f"{judge_human_kappa.agreement_count}/{judge_human_kappa.evaluated_items} exact matches "
                f"(kappa={judge_human_kappa.kappa})."
            )

        # 2. Bradley-Terry preference ratings
        bt_matches: list[tuple[str, str, Literal["A", "B", "tie"]]] = [
            (j.model_a, j.model_b, j.winner.value) for j in judgments
        ]
        bt_ratings = compute_bradley_terry_ratings(bt_matches)
        if bt_ratings:
            top = bt_ratings[0]
            checks.append(
                CheckResult(
                    check_id="PR-BT-LEADERBOARD",
                    item_id="leaderboard",
                    status=CheckStatus.PASS,
                    score=1.0,
                    severity=Severity.INFO,
                    message=(
                        f"Fitted Bradley-Terry MLE ratings for {len(bt_ratings)} models; "
                        f"leader: {top.model} (Elo {top.elo_rating:.1f}, win rate {top.win_rate:.1%})."
                    ),
                    metadata={"models": [r.model_dump() for r in bt_ratings]},
                )
            )

        # 3. Inter-Annotator Agreement studies (Cohen's kappa + Krippendorff's alpha)
        iaa_reports: list[dict[str, object]] = []
        for study in dataset.iaa_studies:
            alpha_res = compute_krippendorffs_alpha(
                study.raters,
                level=study.level,
                item_ids=study.item_ids,
                categories=study.categories,
            )

            weighting: str = "quadratic" if study.level == "ordinal" else "unweighted"
            pairwise_kappas = []
            for ra, rb in combinations(sorted(study.raters.keys()), 2):
                k_res = compute_cohens_kappa(
                    study.raters[ra],
                    study.raters[rb],
                    item_ids=study.item_ids,
                    categories=study.categories,
                    weighting=weighting,  # type: ignore[arg-type]
                    rater_a_name=ra,
                    rater_b_name=rb,
                )
                pairwise_kappas.append(k_res)

                k_codes: list[str] = []
                if k_res.status == "undefined_zero_variance":
                    k_status = CheckStatus.WARN
                    k_score = 0.5
                    k_sev = Severity.MEDIUM
                    k_codes.append("IAA_ZERO_VARIANCE")
                elif k_res.status == "undefined_insufficient_data":
                    k_status = CheckStatus.WARN
                    k_score = 0.0
                    k_sev = Severity.MEDIUM
                    k_codes.append("IAA_INSUFFICIENT_DATA")
                else:
                    assert k_res.kappa is not None
                    k_score = round(max(0.0, min(1.0, k_res.kappa)), 4)
                    if k_res.kappa >= self.min_iaa_kappa:
                        k_status = CheckStatus.PASS
                        k_sev = Severity.INFO
                    elif k_res.kappa >= 0.40:
                        k_status = CheckStatus.WARN
                        k_sev = Severity.MEDIUM
                        k_codes.append("LOW_COHENS_KAPPA")
                    else:
                        k_status = CheckStatus.FAIL
                        k_sev = Severity.HIGH
                        k_codes.append("LOW_COHENS_KAPPA")

                checks.append(
                    CheckResult(
                        check_id="PR-IAA-KAPPA",
                        item_id=f"{study.study_id}:{ra}_vs_{rb}",
                        status=k_status,
                        score=k_score,
                        severity=k_sev,
                        failure_codes=k_codes,
                        message=(
                            f"Cohen's kappa ({weighting}) = {k_res.kappa} — {k_res.interpretation} "
                            f"(n={k_res.evaluated_items}, dropped_missing={k_res.dropped_missing_items})."
                        ),
                        metadata={
                            "kappa": k_res.kappa,
                            "pabak": k_res.pabak,
                            "observed_agreement": k_res.observed_agreement,
                            "zero_variance": k_res.zero_variance,
                        },
                    )
                )

            a_codes: list[str] = []
            if alpha_res.status == "undefined_zero_variance":
                a_status = CheckStatus.WARN
                a_score = 0.5
                a_sev = Severity.MEDIUM
                a_codes.append("IAA_ZERO_VARIANCE")
            elif alpha_res.status == "undefined_insufficient_data":
                a_status = CheckStatus.WARN
                a_score = 0.0
                a_sev = Severity.MEDIUM
                a_codes.append("IAA_INSUFFICIENT_DATA")
            else:
                assert alpha_res.alpha is not None
                a_score = round(max(0.0, min(1.0, alpha_res.alpha)), 4)
                if alpha_res.alpha >= 0.80:
                    a_status = CheckStatus.PASS
                    a_sev = Severity.INFO
                elif alpha_res.alpha >= self.min_iaa_alpha:
                    a_status = CheckStatus.WARN
                    a_sev = Severity.LOW
                else:
                    a_status = CheckStatus.FAIL
                    a_sev = Severity.HIGH
                    a_codes.append("LOW_KRIPPENDORFF_ALPHA")

            checks.append(
                CheckResult(
                    check_id="PR-IAA-ALPHA",
                    item_id=study.study_id,
                    status=a_status,
                    score=a_score,
                    severity=a_sev,
                    failure_codes=a_codes,
                    message=(
                        f"Krippendorff's alpha ({study.level}) = {alpha_res.alpha} — "
                        f"{alpha_res.interpretation} (pairable={alpha_res.pairable_units}/"
                        f"{alpha_res.total_units}, missing={alpha_res.missing_entries})."
                    ),
                    metadata={
                        "alpha": alpha_res.alpha,
                        "level": study.level,
                        "zero_variance": alpha_res.zero_variance,
                        "disagreement_units": alpha_res.disagreement_units,
                    },
                )
            )

            notes.extend(f"[{study.study_id}] {n}" for n in alpha_res.calibration_notes)
            iaa_reports.append(
                {
                    "study_id": study.study_id,
                    "level": study.level,
                    "description": study.description,
                    "krippendorffs_alpha": alpha_res.model_dump(mode="json"),
                    "pairwise_cohens_kappa": [k.model_dump(mode="json") for k in pairwise_kappas],
                }
            )

        passed, warned, failed, total = summarize_check_counts(checks)
        overall_score = round(sum(c.score for c in checks) / total, 4) if total else 0.0
        status = derive_status(overall_score, failed, warned, pass_threshold=0.80, warn_threshold=0.55)

        ties = sum(1 for j in judgments if j.winner == PairwiseVerdict.TIE)
        labeled_matches = sum(1 for j in judgments if j.matches_expected is True)
        labeled_total = sum(1 for j in judgments if j.matches_expected is not None)

        summary_metrics = {
            "total_pairs": len(judgments),
            "tie_count": ties,
            "tie_rate": round(ties / len(judgments), 4) if judgments else 0.0,
            "labeled_pairs": labeled_total,
            "human_agreement_rate": (
                round(labeled_matches / labeled_total, 4) if labeled_total else None
            ),
            "judge_vs_human_kappa": judge_human_kappa.kappa if judge_human_kappa else None,
            "models_ranked": len(bt_ratings),
            "top_model": bt_ratings[0].model if bt_ratings else None,
            "iaa_studies_evaluated": len(iaa_reports),
            "mean_pair_margin": (
                round(sum(j.margin for j in judgments) / len(judgments), 4) if judgments else 0.0
            ),
        }

        return ModuleReport(
            module=self.module_name,
            display_name=self.display_name,
            generated_at=utc_now_iso(timestamp),
            execution_mode=(
                ExecutionMode.EXTERNAL_ADAPTER
                if self.judge_adapter is not None
                else ExecutionMode.OFFLINE_DETERMINISTIC
            ),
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
                "judgments": [j.model_dump(mode="json") for j in judgments],
                "bradley_terry_leaderboard": [r.model_dump(mode="json") for r in bt_ratings],
                "judge_vs_human_kappa": (
                    judge_human_kappa.model_dump(mode="json") if judge_human_kappa else None
                ),
                "iaa_studies": iaa_reports,
            },
        )
