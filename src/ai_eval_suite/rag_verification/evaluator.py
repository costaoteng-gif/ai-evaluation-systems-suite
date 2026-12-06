"""Module 2 Evaluator: RAG Groundedness & Evidence Verification Suite."""

from __future__ import annotations

import re
from collections import Counter

from ai_eval_suite.core.adapters import ClaimJudgeAdapter, ClaimJudgeRequest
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
    ExtractedNumber,
    content_token_set,
    extract_inline_citations,
    extract_numbers,
    extract_proper_nouns,
    extract_quoted_spans,
    find_best_supporting_span,
    has_negation,
    lexical_overlap_precision,
    lexical_overlap_recall,
    normalize_whitespace,
    split_sentences,
    strip_inline_citations,
)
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

_NON_FACTUAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:in summary|to summarize|overall|based on the (?:provided |retrieved )?(?:context|documents|sources)|here is (?:a |the )?(?:summary|overview))[:,.]?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:the (?:provided )?(?:context|documents) do(?:es)? not (?:contain|mention|specify|provide))",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:i do not have enough information|insufficient information)", re.IGNORECASE),
)


def _is_non_factual_statement(sentence: str) -> bool:
    clean = strip_inline_citations(sentence).strip()
    if len(content_token_set(clean, stem=False)) <= 2 and not extract_numbers(clean):
        return True
    return any(pat.search(clean) for pat in _NON_FACTUAL_PATTERNS)


def _numbers_match(a: ExtractedNumber, b: ExtractedNumber, rel_tol: float) -> bool:
    # Avoid matching a calendar year to a percentage or currency figure
    if a.is_percent != b.is_percent and (a.is_year or b.is_year):
        return False
    if a.is_percent != b.is_percent:
        # Check decimal vs percentage representation (e.g. 0.12 vs 12%)
        if abs(a.value * 100.0 - b.value) <= max(1e-4, abs(b.value) * rel_tol):
            return True
        if abs(b.value * 100.0 - a.value) <= max(1e-4, abs(a.value) * rel_tol):
            return True
        return False
    tol = max(1e-4, max(abs(a.value), abs(b.value)) * rel_tol)
    return abs(a.value - b.value) <= tol


def _check_numeric_fidelity(
    claim_text: str, evidence_text: str, rel_tol: float
) -> tuple[list[str], bool]:
    """Return (unmatched_raw_numbers, has_same_unit_contradiction)."""
    claim_nums = extract_numbers(claim_text)
    if not claim_nums:
        return [], False
    ev_nums = extract_numbers(evidence_text)
    mismatches: list[str] = []
    same_kind_conflict = False
    for cn in claim_nums:
        if any(_numbers_match(cn, en, rel_tol) for en in ev_nums):
            continue
        mismatches.append(cn.raw)
        # If evidence contains another number of the same kind (e.g., currency vs currency,
        # percent vs percent, or year vs year), treat as a direct numerical contradiction.
        if any(
            (cn.is_currency and en.is_currency)
            or (cn.is_percent and en.is_percent)
            or (cn.is_year and en.is_year)
            for en in ev_nums
        ):
            same_kind_conflict = True
    return mismatches, same_kind_conflict


class RAGVerificationEvaluator(BaseEvaluator[RAGVerificationDataset]):
    """Verifies retrieval relevance, context coverage, citations, spans, and claim groundedness."""

    module_name = "rag_verification"
    display_name = "RAG Groundedness & Evidence Verification Suite"
    description = (
        "Automated schema/assertion checks, retrieval relevance, context coverage, "
        "inline citation & quote span support, and claim-level hallucination detection."
    )

    def __init__(self, *, claim_adapter: ClaimJudgeAdapter | None = None) -> None:
        self.claim_adapter = claim_adapter

    @classmethod
    def input_schema(cls) -> type[RAGVerificationDataset]:
        return RAGVerificationDataset

    @classmethod
    def available_checks(cls) -> list[CheckDefinition]:
        return [
            CheckDefinition(
                check_id="RAG-SCHEMA",
                name="Schema & Assertion Checks",
                description="Verifies non-empty queries/responses, required key terms, and valid chunk metadata.",
                category="schema_assertions",
                failure_codes=["SCHEMA_ASSERTION_FAILURE", "MISSING_REQUIRED_TERM"],
            ),
            CheckDefinition(
                check_id="RAG-RETRIEVAL",
                name="Retrieval Relevance Audit",
                description="Measures per-chunk relevance and precision@k against the user query.",
                category="retrieval",
                failure_codes=["LOW_RETRIEVAL_RELEVANCE"],
            ),
            CheckDefinition(
                check_id="RAG-COVERAGE",
                name="Context Coverage Audit",
                description="Checks how thoroughly the response covers relevant facts from context or gold answer.",
                category="coverage",
                failure_codes=["LOW_CONTEXT_COVERAGE"],
            ),
            CheckDefinition(
                check_id="RAG-CITATIONS",
                name="Citation & Verbatim Span Audit",
                description="Detects phantom citations, misattributed citations, missing citations, and fabricated quotes.",
                category="citations",
                failure_codes=[
                    "PHANTOM_CITATION",
                    "MISATTRIBUTED_CITATION",
                    "MISSING_CITATION",
                    "FABRICATED_QUOTE",
                ],
            ),
            CheckDefinition(
                check_id="RAG-CLAIMS",
                name="Claim-Level Groundedness & Hallucination Check",
                description="Decomposes response into claims and detects unsupported claims, numeric mismatches, and contradictions.",
                category="groundedness",
                failure_codes=[
                    "HALLUCINATED_CLAIM",
                    "CONTRADICTED_CLAIM",
                    "NUMERIC_MISMATCH",
                    "PARTIALLY_SUPPORTED_CLAIM",
                    "GROUNDEDNESS_CALIBRATION_MISMATCH",
                ],
            ),
        ]

    def _score_chunk_relevance(
        self, query: str, chunk: DocumentChunk, threshold: float
    ) -> ChunkRelevanceScore:
        q_recall = lexical_overlap_recall(chunk.text, query)
        q_nums = extract_numbers(query)
        num_bonus = 0.0
        if q_nums:
            c_nums = extract_numbers(chunk.text)
            hits = sum(1 for qn in q_nums if any(_numbers_match(qn, cn, 0.01) for cn in c_nums))
            num_bonus = 0.25 * (hits / len(q_nums))
        score = round(min(1.0, (0.85 * q_recall + num_bonus) if q_nums else q_recall), 4)
        return ChunkRelevanceScore(
            chunk_id=chunk.chunk_id,
            source=chunk.source,
            relevance_score=score,
            is_relevant=score >= threshold,
            gold_relevant=chunk.gold_relevant,
        )

    def _verify_single_claim(
        self,
        case: RAGCase,
        claim_idx: int,
        sentence: str,
        chunks_by_id: dict[str, DocumentChunk],
        all_context_lower: str,
        thresholds: RAGThresholds,
    ) -> ClaimVerification:
        claim_id = f"{case.case_id}:C{claim_idx:02d}"
        cited_ids = extract_inline_citations(sentence)
        clean_claim = strip_inline_citations(sentence)

        if _is_non_factual_statement(sentence):
            return ClaimVerification(
                claim_id=claim_id,
                text=clean_claim,
                status=ClaimVerificationStatus.NON_FACTUAL,
                support_score=1.0,
                cited_chunk_ids=cited_ids,
                citation_valid=all(cid in chunks_by_id for cid in cited_ids),
                rationale="Meta/transition or explicit abstention statement; exempt from factual grounding.",
            )

        # Find best supporting span across ALL retrieved chunks
        best_chunk: DocumentChunk | None = None
        best_span_match = None
        best_score = -1.0
        for chunk in case.retrieved_chunks:
            sm = find_best_supporting_span(clean_claim, chunk.text)
            prec_full = lexical_overlap_precision(clean_claim, chunk.text)
            combined = 0.70 * sm.overlap_score + 0.30 * prec_full
            if combined > best_score:
                best_score = combined
                best_chunk = chunk
                best_span_match = sm

        # Optional external judge hook
        if self.claim_adapter is not None:
            ev_texts = [chunks_by_id[cid].text for cid in cited_ids if cid in chunks_by_id] or [
                c.text for c in case.retrieved_chunks
            ]
            ext = self.claim_adapter.verify_claim(
                ClaimJudgeRequest(case_id=case.case_id, claim=clean_claim, evidence_texts=ev_texts)
            )
            status_map = {
                "supported": ClaimVerificationStatus.SUPPORTED,
                "partially_supported": ClaimVerificationStatus.PARTIALLY_SUPPORTED,
                "unsupported": ClaimVerificationStatus.UNSUPPORTED,
                "contradicted": ClaimVerificationStatus.CONTRADICTED,
            }
            ext_status = status_map[ext.status]
            span_obj = (
                SupportingSpan(
                    chunk_id=best_chunk.chunk_id,
                    start_char=best_span_match.start_char,
                    end_char=best_span_match.end_char,
                    excerpt=best_span_match.excerpt,
                    overlap_score=best_span_match.overlap_score,
                )
                if best_chunk and best_span_match and best_span_match.excerpt
                else None
            )
            return ClaimVerification(
                claim_id=claim_id,
                text=clean_claim,
                status=ext_status,
                support_score=round(ext.confidence, 4),
                cited_chunk_ids=cited_ids,
                best_span=span_obj,
                citation_valid=all(cid in chunks_by_id for cid in cited_ids),
                failure_codes=(
                    ["CONTRADICTED_CLAIM"]
                    if ext_status == ClaimVerificationStatus.CONTRADICTED
                    else (
                        ["HALLUCINATED_CLAIM"]
                        if ext_status == ClaimVerificationStatus.UNSUPPORTED
                        else []
                    )
                ),
                rationale=f"[adapter:{ext.adapter_name}] {ext.rationale}",
            )

        assert best_chunk is not None and best_span_match is not None
        span_text = best_span_match.excerpt or best_chunk.text
        full_context_text = " ".join(c.text for c in case.retrieved_chunks)

        # Numeric checks against both the best sentence span and full chunk/context
        mismatches_span, conflict_span = _check_numeric_fidelity(
            clean_claim, best_chunk.text, thresholds.numeric_rel_tolerance
        )
        mismatches_all, conflict_all = _check_numeric_fidelity(
            clean_claim, full_context_text, thresholds.numeric_rel_tolerance
        )
        # Only flag numbers missing from the entire retrieved context
        numeric_mismatches = mismatches_all
        numeric_conflict = bool(mismatches_all) and (conflict_span or conflict_all)

        # Negation polarity check when sentence shares strong topical overlap
        topic_overlap = lexical_overlap_precision(clean_claim, span_text)
        neg_conflict = topic_overlap >= 0.45 and (has_negation(clean_claim) != has_negation(span_text))

        # Check proper nouns introduced without appearing in any chunk
        claim_entities = extract_proper_nouns(clean_claim)
        ungrounded_entities = sorted(
            ent for ent in claim_entities if ent not in all_context_lower
        )

        # Citation check specific to this claim
        valid_cites = [cid for cid in cited_ids if cid in chunks_by_id]
        phantom_cites = [cid for cid in cited_ids if cid not in chunks_by_id]
        claim_failure_codes: list[str] = []
        citation_valid = len(phantom_cites) == 0

        if phantom_cites:
            claim_failure_codes.append("PHANTOM_CITATION")
        elif valid_cites:
            cited_text = " ".join(chunks_by_id[cid].text for cid in valid_cites)
            cited_prec = lexical_overlap_precision(clean_claim, cited_text)
            if cited_prec < thresholds.claim_partial_min and best_score >= thresholds.claim_supported_min:
                citation_valid = False
                claim_failure_codes.append("MISATTRIBUTED_CITATION")
        elif case.require_citations:
            claim_failure_codes.append("MISSING_CITATION")

        # Compute calibrated claim support score
        full_prec = lexical_overlap_precision(clean_claim, full_context_text)
        raw_support = max(best_score, 0.55 * best_score + 0.45 * full_prec)
        if ungrounded_entities:
            raw_support = max(0.0, raw_support - 0.16 * min(3, len(ungrounded_entities)))
        if numeric_mismatches:
            claim_failure_codes.append("NUMERIC_MISMATCH")
            raw_support = max(0.0, raw_support - 0.35)
        if neg_conflict:
            raw_support = max(0.0, raw_support - 0.45)

        support_score = round(max(0.0, min(1.0, raw_support)), 4)

        if neg_conflict or (numeric_conflict and topic_overlap >= 0.35):
            status = ClaimVerificationStatus.CONTRADICTED
            claim_failure_codes.append("CONTRADICTED_CLAIM")
            reason_parts = []
            if neg_conflict:
                reason_parts.append(f"negation polarity conflict with [{best_chunk.chunk_id}]")
            if numeric_conflict:
                reason_parts.append(
                    f"conflicting numeric value(s) {numeric_mismatches} vs [{best_chunk.chunk_id}]"
                )
            rationale = "Contradicted: " + "; ".join(reason_parts) + "."
        elif numeric_mismatches and support_score < thresholds.claim_supported_min:
            status = ClaimVerificationStatus.UNSUPPORTED
            claim_failure_codes.append("HALLUCINATED_CLAIM")
            rationale = (
                f"Unsupported numeric value(s) {numeric_mismatches} absent from retrieved context "
                f"(support={support_score:.2f})."
            )
        elif support_score >= thresholds.claim_supported_min and not numeric_mismatches:
            status = ClaimVerificationStatus.SUPPORTED
            rationale = (
                f"Supported by [{best_chunk.chunk_id}] (overlap={best_span_match.overlap_score:.2f}, "
                f"support={support_score:.2f})."
            )
        elif support_score >= thresholds.claim_partial_min:
            status = ClaimVerificationStatus.PARTIALLY_SUPPORTED
            claim_failure_codes.append("PARTIALLY_SUPPORTED_CLAIM")
            extra = (
                f"; ungrounded entities={ungrounded_entities}" if ungrounded_entities else ""
            )
            rationale = (
                f"Partially supported by [{best_chunk.chunk_id}] (support={support_score:.2f}){extra}."
            )
        else:
            status = ClaimVerificationStatus.UNSUPPORTED
            claim_failure_codes.append("HALLUCINATED_CLAIM")
            extra = (
                f"; ungrounded entities={ungrounded_entities}" if ungrounded_entities else ""
            )
            rationale = (
                f"Unsupported / potential hallucination: low lexical grounding "
                f"(support={support_score:.2f}, best chunk=[{best_chunk.chunk_id}]){extra}."
            )

        best_span_obj = (
            SupportingSpan(
                chunk_id=best_chunk.chunk_id,
                start_char=best_span_match.start_char,
                end_char=best_span_match.end_char,
                excerpt=best_span_match.excerpt,
                overlap_score=best_span_match.overlap_score,
            )
            if best_span_match.excerpt and best_span_match.overlap_score > 0.0
            else None
        )

        return ClaimVerification(
            claim_id=claim_id,
            text=clean_claim,
            status=status,
            support_score=support_score,
            cited_chunk_ids=cited_ids,
            best_span=best_span_obj,
            numeric_mismatches=numeric_mismatches,
            negation_conflict=neg_conflict,
            ungrounded_entities=ungrounded_entities,
            citation_valid=citation_valid,
            failure_codes=sorted(set(claim_failure_codes)),
            rationale=rationale,
        )

    def verify_case(
        self, case: RAGCase, *, thresholds: RAGThresholds | None = None
    ) -> RAGCaseResult:
        """Execute full verification pipeline on one RAGCase."""
        th = thresholds or RAGThresholds()
        chunks_by_id = {c.chunk_id: c for c in case.retrieved_chunks}
        all_context_norm = normalize_whitespace(" ".join(c.text for c in case.retrieved_chunks)).lower()

        # 1. Automated schema & assertion checks
        assertion_failures: list[str] = []
        case_failures: list[str] = []
        if not case.query.strip():
            assertion_failures.append("Query is blank after stripping whitespace.")
        if not case.response.strip():
            assertion_failures.append("Response is blank after stripping whitespace.")
        for chunk in case.retrieved_chunks:
            if not chunk.text.strip():
                assertion_failures.append(f"Chunk '{chunk.chunk_id}' has blank text.")
        resp_low = case.response.lower()
        for term in case.required_key_terms:
            if term.lower() not in resp_low:
                assertion_failures.append(f"Response missing required key term '{term}'.")
                case_failures.append("MISSING_REQUIRED_TERM")
        if any("blank" in msg for msg in assertion_failures):
            case_failures.append("SCHEMA_ASSERTION_FAILURE")

        # 2. Retrieval relevance
        chunk_scores = [
            self._score_chunk_relevance(case.query, c, th.chunk_relevance_min)
            for c in case.retrieved_chunks
        ]
        mean_rel = sum(cs.relevance_score for cs in chunk_scores) / len(chunk_scores)
        top_rel = max(cs.relevance_score for cs in chunk_scores)
        retrieval_relevance = round(0.55 * top_rel + 0.45 * mean_rel, 4)
        relevant_count = sum(1 for cs in chunk_scores if cs.is_relevant)
        precision_at_k = round(relevant_count / len(chunk_scores), 4)
        if top_rel < th.chunk_relevance_min:
            case_failures.append("LOW_RETRIEVAL_RELEVANCE")

        # 3. Context coverage (compare against expected_answer if supplied, else relevant chunks)
        clean_response = strip_inline_citations(case.response)
        if case.expected_answer:
            coverage = lexical_overlap_recall(clean_response, case.expected_answer)
        else:
            rel_chunks = [
                chunks_by_id[cs.chunk_id].text for cs in chunk_scores if cs.is_relevant
            ] or [case.retrieved_chunks[0].text]
            # Focus coverage on sentences within relevant chunks that overlap the query
            salient_sents = [
                s
                for txt in rel_chunks
                for s in split_sentences(txt)
                if lexical_overlap_recall(s, case.query) >= 0.20
            ]
            target_text = " ".join(salient_sents) if salient_sents else " ".join(rel_chunks)
            coverage = lexical_overlap_recall(clean_response, target_text)
        context_coverage = round(max(0.0, min(1.0, coverage)), 4)
        if context_coverage < th.context_coverage_min:
            case_failures.append("LOW_CONTEXT_COVERAGE")

        # 4. Claim-level verification
        sentences = split_sentences(case.response)
        claims = [
            self._verify_single_claim(case, i + 1, sent, chunks_by_id, all_context_norm, th)
            for i, sent in enumerate(sentences)
        ]
        status_counts = Counter(cl.status.value for cl in claims)
        factual_claims = [
            cl for cl in claims if cl.status != ClaimVerificationStatus.NON_FACTUAL
        ]

        if factual_claims:
            status_weights = {
                ClaimVerificationStatus.SUPPORTED: 1.0,
                ClaimVerificationStatus.PARTIALLY_SUPPORTED: 0.55,
                ClaimVerificationStatus.UNSUPPORTED: 0.0,
                ClaimVerificationStatus.CONTRADICTED: 0.0,
            }
            groundedness_score = round(
                sum(status_weights[cl.status] for cl in factual_claims) / len(factual_claims), 4
            )
            hallucinated_cnt = sum(
                1
                for cl in factual_claims
                if cl.status
                in {ClaimVerificationStatus.UNSUPPORTED, ClaimVerificationStatus.CONTRADICTED}
            )
            hallucination_rate = round(hallucinated_cnt / len(factual_claims), 4)
        else:
            groundedness_score = 1.0
            hallucination_rate = 0.0

        # 5. Inline citation & quoted-span audit
        all_cited = extract_inline_citations(case.response)
        valid_cited = [cid for cid in all_cited if cid in chunks_by_id]
        phantom_cited = [cid for cid in all_cited if cid not in chunks_by_id]
        misattributed = sorted(
            {
                f"{cl.claim_id}->{cid}"
                for cl in factual_claims
                if "MISATTRIBUTED_CITATION" in cl.failure_codes
                for cid in cl.cited_chunk_ids
            }
        )
        missing_expected = [
            cid for cid in case.expected_cited_chunks if cid not in valid_cited
        ]
        cit_precision = (
            round(len(valid_cited) / len(all_cited), 4) if all_cited else (0.0 if case.require_citations and factual_claims else 1.0)
        )
        claims_with_valid_cite = sum(
            1
            for cl in factual_claims
            if cl.citation_valid and any(cid in chunks_by_id for cid in cl.cited_chunk_ids)
        )
        claim_cit_rate = (
            round(claims_with_valid_cite / len(factual_claims), 4) if factual_claims else 1.0
        )

        quote_audits: list[QuoteAudit] = []
        for q in extract_quoted_spans(case.response):
            q_norm = normalize_whitespace(q).lower()
            found_cid: str | None = None
            for chunk in case.retrieved_chunks:
                if q_norm in normalize_whitespace(chunk.text).lower():
                    found_cid = chunk.chunk_id
                    break
            quote_audits.append(
                QuoteAudit(quote=q, found_in_chunk_id=found_cid, exact_match=found_cid is not None)
            )
            if found_cid is None:
                case_failures.append("FABRICATED_QUOTE")

        quote_score = (
            sum(1 for qa in quote_audits if qa.exact_match) / len(quote_audits)
            if quote_audits
            else 1.0
        )
        if case.require_citations:
            citation_support = round(
                0.45 * cit_precision
                + 0.40 * claim_cit_rate
                + 0.15 * quote_score
                - (0.20 if misattributed else 0.0)
                - (0.20 if phantom_cited else 0.0),
                4,
            )
            citation_support = max(0.0, min(1.0, citation_support))
        else:
            citation_support = round(
                max(0.0, min(1.0, 0.5 * cit_precision + 0.5 * quote_score)), 4
            )

        citation_audit = CitationAudit(
            cited_ids=all_cited,
            valid_cited_ids=valid_cited,
            phantom_cited_ids=phantom_cited,
            misattributed_citations=misattributed,
            missing_expected_citations=missing_expected,
            citation_precision=cit_precision,
            claim_citation_rate=claim_cit_rate,
            quote_audits=quote_audits,
        )

        for cl in claims:
            case_failures.extend(cl.failure_codes)

        has_contradiction = status_counts.get(ClaimVerificationStatus.CONTRADICTED.value, 0) > 0
        has_fabricated_quote = any(not qa.exact_match for qa in quote_audits)
        is_grounded = (
            groundedness_score >= th.case_grounded_min
            and not has_contradiction
            and not phantom_cited
            and not has_fabricated_quote
        )
        matches_expected: bool | None = None
        if case.expected_grounded is not None:
            matches_expected = is_grounded == case.expected_grounded
            if not matches_expected:
                case_failures.append("GROUNDEDNESS_CALIBRATION_MISMATCH")

        composite = round(
            0.45 * groundedness_score
            + 0.25 * citation_support
            + 0.15 * context_coverage
            + 0.15 * retrieval_relevance,
            4,
        )

        return RAGCaseResult(
            case_id=case.case_id,
            is_grounded=is_grounded,
            expected_grounded=case.expected_grounded,
            matches_expected=matches_expected,
            groundedness_score=groundedness_score,
            retrieval_relevance_score=retrieval_relevance,
            retrieval_precision_at_k=precision_at_k,
            context_coverage_score=context_coverage,
            citation_support_score=citation_support,
            hallucination_rate=hallucination_rate,
            composite_score=composite,
            schema_assertions_passed=len(assertion_failures) == 0,
            assertion_failures=assertion_failures,
            chunk_relevance=chunk_scores,
            claims=claims,
            claim_status_counts=dict(sorted(status_counts.items())),
            citation_audit=citation_audit,
            failure_codes=sorted(set(case_failures)),
        )

    def evaluate(
        self,
        dataset: RAGVerificationDataset,
        *,
        fixture_source: str | None = None,
        timestamp: str | None = None,
    ) -> ModuleReport:
        results = [
            self.verify_case(case, thresholds=dataset.thresholds) for case in dataset.cases
        ]
        checks: list[CheckResult] = []
        notes: list[str] = []

        for res in results:
            # Schema assertion check
            checks.append(
                CheckResult(
                    check_id="RAG-SCHEMA",
                    item_id=res.case_id,
                    status=CheckStatus.PASS if res.schema_assertions_passed else CheckStatus.FAIL,
                    score=1.0 if res.schema_assertions_passed else 0.0,
                    severity=Severity.INFO if res.schema_assertions_passed else Severity.HIGH,
                    failure_codes=[
                        c
                        for c in res.failure_codes
                        if c in {"SCHEMA_ASSERTION_FAILURE", "MISSING_REQUIRED_TERM"}
                    ],
                    message=(
                        "All schema and required-term assertions passed."
                        if res.schema_assertions_passed
                        else "; ".join(res.assertion_failures)
                    ),
                )
            )
            # Retrieval relevance check
            rel_fail = "LOW_RETRIEVAL_RELEVANCE" in res.failure_codes
            checks.append(
                CheckResult(
                    check_id="RAG-RETRIEVAL",
                    item_id=res.case_id,
                    status=CheckStatus.WARN if rel_fail else CheckStatus.PASS,
                    score=res.retrieval_relevance_score,
                    severity=Severity.MEDIUM if rel_fail else Severity.INFO,
                    failure_codes=["LOW_RETRIEVAL_RELEVANCE"] if rel_fail else [],
                    message=(
                        f"Retrieval relevance={res.retrieval_relevance_score:.3f}, "
                        f"precision@k={res.retrieval_precision_at_k:.2f}."
                    ),
                )
            )
            # Context coverage check
            cov_fail = "LOW_CONTEXT_COVERAGE" in res.failure_codes
            checks.append(
                CheckResult(
                    check_id="RAG-COVERAGE",
                    item_id=res.case_id,
                    status=CheckStatus.WARN if cov_fail else CheckStatus.PASS,
                    score=res.context_coverage_score,
                    severity=Severity.LOW if cov_fail else Severity.INFO,
                    failure_codes=["LOW_CONTEXT_COVERAGE"] if cov_fail else [],
                    message=f"Context coverage={res.context_coverage_score:.3f}.",
                )
            )
            # Citation & span check
            cit_codes = [
                c
                for c in res.failure_codes
                if c
                in {
                    "PHANTOM_CITATION",
                    "MISATTRIBUTED_CITATION",
                    "MISSING_CITATION",
                    "FABRICATED_QUOTE",
                }
            ]
            if any(c in {"PHANTOM_CITATION", "FABRICATED_QUOTE"} for c in cit_codes):
                cit_status, cit_sev = CheckStatus.FAIL, Severity.HIGH
            elif cit_codes:
                cit_status, cit_sev = CheckStatus.WARN, Severity.MEDIUM
            else:
                cit_status, cit_sev = CheckStatus.PASS, Severity.INFO
            checks.append(
                CheckResult(
                    check_id="RAG-CITATIONS",
                    item_id=res.case_id,
                    status=cit_status,
                    score=res.citation_support_score,
                    severity=cit_sev,
                    failure_codes=cit_codes,
                    message=(
                        f"Citation support={res.citation_support_score:.3f} "
                        f"(valid={len(res.citation_audit.valid_cited_ids)}, "
                        f"phantom={len(res.citation_audit.phantom_cited_ids)}, "
                        f"misattributed={len(res.citation_audit.misattributed_citations)})."
                    ),
                )
            )
            # Claim groundedness check
            claim_codes = [
                c
                for c in res.failure_codes
                if c
                in {
                    "HALLUCINATED_CLAIM",
                    "CONTRADICTED_CLAIM",
                    "NUMERIC_MISMATCH",
                    "PARTIALLY_SUPPORTED_CLAIM",
                    "GROUNDEDNESS_CALIBRATION_MISMATCH",
                }
            ]
            if not res.is_grounded or res.matches_expected is False:
                cl_status = CheckStatus.FAIL
                cl_sev = (
                    Severity.CRITICAL
                    if "CONTRADICTED_CLAIM" in claim_codes
                    else Severity.HIGH
                )
            elif "PARTIALLY_SUPPORTED_CLAIM" in claim_codes:
                cl_status, cl_sev = CheckStatus.WARN, Severity.LOW
            else:
                cl_status, cl_sev = CheckStatus.PASS, Severity.INFO
            checks.append(
                CheckResult(
                    check_id="RAG-CLAIMS",
                    item_id=res.case_id,
                    status=cl_status,
                    score=res.groundedness_score,
                    severity=cl_sev,
                    failure_codes=claim_codes,
                    message=(
                        f"Grounded={res.is_grounded} (score={res.groundedness_score:.3f}, "
                        f"hallucination_rate={res.hallucination_rate:.2%}, "
                        f"claims={res.claim_status_counts})."
                    ),
                )
            )

        total_claims = sum(len(r.claims) for r in results)
        agg_claim_counts: Counter[str] = Counter()
        for r in results:
            agg_claim_counts.update(r.claim_status_counts)

        labeled = [r for r in results if r.matches_expected is not None]
        cal_acc = (
            round(sum(1 for r in labeled if r.matches_expected) / len(labeled), 4)
            if labeled
            else None
        )
        if cal_acc is not None:
            notes.append(
                f"Verifier calibration vs gold groundedness labels: "
                f"{sum(1 for r in labeled if r.matches_expected)}/{len(labeled)} ({cal_acc:.1%})."
            )

        grounded_cases = sum(1 for r in results if r.is_grounded)
        notes.append(
            f"Audited {len(results)} RAG case(s) totaling {total_claims} claim(s); "
            f"{grounded_cases}/{len(results)} met full groundedness criteria."
        )

        passed, warned, failed, total = summarize_check_counts(checks)
        overall_score = round(sum(r.composite_score for r in results) / len(results), 4)
        status = derive_status(overall_score, failed, warned, pass_threshold=0.80, warn_threshold=0.55)

        summary_metrics = {
            "total_cases": len(results),
            "grounded_cases": grounded_cases,
            "ungrounded_cases": len(results) - grounded_cases,
            "total_claims": total_claims,
            "supported_claims": agg_claim_counts.get("supported", 0),
            "partially_supported_claims": agg_claim_counts.get("partially_supported", 0),
            "unsupported_claims": agg_claim_counts.get("unsupported", 0),
            "contradicted_claims": agg_claim_counts.get("contradicted", 0),
            "mean_groundedness_score": round(
                sum(r.groundedness_score for r in results) / len(results), 4
            ),
            "mean_hallucination_rate": round(
                sum(r.hallucination_rate for r in results) / len(results), 4
            ),
            "mean_retrieval_relevance": round(
                sum(r.retrieval_relevance_score for r in results) / len(results), 4
            ),
            "mean_context_coverage": round(
                sum(r.context_coverage_score for r in results) / len(results), 4
            ),
            "mean_citation_support": round(
                sum(r.citation_support_score for r in results) / len(results), 4
            ),
            "calibration_accuracy": cal_acc,
        }

        return ModuleReport(
            module=self.module_name,
            display_name=self.display_name,
            generated_at=utc_now_iso(timestamp),
            execution_mode=(
                ExecutionMode.EXTERNAL_ADAPTER
                if self.claim_adapter is not None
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
                "claim_status_totals": dict(sorted(agg_claim_counts.items())),
                "case_results": [r.model_dump(mode="json") for r in results],
            },
        )
