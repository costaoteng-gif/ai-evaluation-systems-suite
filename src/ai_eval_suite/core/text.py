"""Deterministic, zero-dependency text processing utilities shared across evaluators."""

from __future__ import annotations

import re
from dataclasses import dataclass

STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "may",
        "me",
        "might",
        "more",
        "most",
        "must",
        "my",
        "myself",
        "nor",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
    }
)

NEGATION_TOKENS: frozenset[str] = frozenset(
    {
        "no",
        "not",
        "never",
        "none",
        "neither",
        "nor",
        "without",
        "cannot",
        "cant",
        "can't",
        "doesnt",
        "doesn't",
        "dont",
        "don't",
        "didnt",
        "didn't",
        "isnt",
        "isn't",
        "arent",
        "aren't",
        "wasnt",
        "wasn't",
        "werent",
        "weren't",
        "wont",
        "won't",
        "unavailable",
        "unsupported",
        "prohibited",
        "forbidden",
        "false",
        "denied",
        "eliminated",
        "lacks",
        "lack",
        "absent",
        "failed",
    }
)

_ABBREV_PATTERN = re.compile(
    r"\b(?:Dr|Mr|Mrs|Ms|Prof|Inc|Ltd|Corp|vs|etc|e\.g|i\.e|U\.S|U\.K|St|Fig|No|Sec|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|[a-zA-Z0-9]+(?:'[a-zA-Z0-9]+)*")
_NUMBER_RE = re.compile(
    r"(?<![a-zA-Z])([$€£]?\d+(?:,\d{3})*(?:\.\d+)?(?:\s*(?:%|percent|billion|million|thousand|bn|mn|m|b|k|x|days|months|years|hrs|hours|ms|gb|tb|mb|usd|eur|gbp))?)\b",
    re.IGNORECASE,
)
_NUMERIC_CORE_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")
_CITATION_RE = re.compile(r"\[([A-Za-z0-9][A-Za-z0-9_.:-]{0,40})\]")
_PROPER_NOUN_RE = re.compile(r"(?<!^)(?<![.!?]\s)\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*)\b")
BULLET_LINE_RE = re.compile(r"^\s*[-*•]\s+\S")
NUMBERED_LINE_RE = re.compile(r"^\s*\d+[.)]\s+\S")
MARKDOWN_TABLE_RE = re.compile(r"\|.+\|\s*\n\s*\|[-: |]+\|")


def normalize_whitespace(text: str) -> str:
    """Collapse repeated whitespace and strip leading/trailing spaces."""
    return re.sub(r"\s+", " ", text).strip()


def simple_stem(token: str) -> str:
    """Conservative, deterministic suffix normalizer for lexical overlap checks."""
    word = token.lower()
    if len(word) <= 4 or word.isdigit():
        return word
    for suffix in ("ation", "tions", "ments", "iness", "ingly", "edly", "ities"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    for suffix in ("ing", "ied", "ies", "ers", "est", "ion", "ity", "ment", "ness", "ous", "ive"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    if word.endswith("ed") and len(word) > 4:
        return word[:-2]
    if word.endswith("es") and len(word) > 4:
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def tokenize(text: str, *, remove_stopwords: bool = False, stem: bool = False) -> list[str]:
    """Extract normalized alphanumeric tokens deterministically."""
    raw = [m.group(0).lower().strip(".-'") for m in _TOKEN_RE.finditer(text)]
    tokens = [t for t in raw if t]
    if remove_stopwords:
        tokens = [t for t in tokens if t not in STOPWORDS]
    if stem:
        tokens = [simple_stem(t) for t in tokens]
    return tokens


def content_token_set(text: str, *, stem: bool = True) -> set[str]:
    """Return a deduplicated set of content tokens (stopwords removed)."""
    return set(tokenize(text, remove_stopwords=True, stem=stem))


def extract_ngrams(tokens: list[str], n: int = 2) -> set[tuple[str, ...]]:
    """Return the set of contiguous n-grams from ``tokens``."""
    if len(tokens) < n or n <= 0:
        return set()
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def lexical_overlap_recall(candidate_text: str, reference_text: str, *, stem: bool = True) -> float:
    """Fraction of content tokens in ``reference_text`` covered by ``candidate_text``."""
    ref_tokens = content_token_set(reference_text, stem=stem)
    if not ref_tokens:
        return 1.0
    cand_tokens = content_token_set(candidate_text, stem=stem)
    return len(ref_tokens & cand_tokens) / len(ref_tokens)


def lexical_overlap_precision(candidate_text: str, evidence_text: str, *, stem: bool = True) -> float:
    """Fraction of content tokens in ``candidate_text`` present in ``evidence_text``."""
    cand_tokens = content_token_set(candidate_text, stem=stem)
    if not cand_tokens:
        return 1.0
    ev_tokens = content_token_set(evidence_text, stem=stem)
    return len(cand_tokens & ev_tokens) / len(cand_tokens)


def f1_overlap(text_a: str, text_b: str, *, stem: bool = True) -> float:
    """Harmonic mean of token precision and recall between two strings."""
    set_a = content_token_set(text_a, stem=stem)
    set_b = content_token_set(text_b, stem=stem)
    if not set_a and not set_b:
        return 1.0
    if not set_a or not set_b:
        return 0.0
    inter = len(set_a & set_b)
    if inter == 0:
        return 0.0
    return (2.0 * inter) / (len(set_a) + len(set_b))


def split_sentences(text: str) -> list[str]:
    """Split text into clean sentences/bullet items without breaking decimals or abbreviations."""
    if not text.strip():
        return []
    placeholder = "\u0000"
    sentences: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Strip leading markdown bullet/numbering markers
        line = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line).strip()
        if not line:
            continue
        protected = _ABBREV_PATTERN.sub(lambda m: m.group(0).replace(".", placeholder), line)
        protected = re.sub(r"(\d)\.(\d)", rf"\1{placeholder}\2", protected)
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])", protected)
        for part in parts:
            restored = part.replace(placeholder, ".").strip()
            if restored:
                sentences.append(restored)
    return sentences


def strip_inline_citations(text: str) -> str:
    """Remove bracketed inline citation markers like ``[C1]`` or ``[doc-2]``."""
    return normalize_whitespace(_CITATION_RE.sub("", text))


def extract_inline_citations(text: str) -> list[str]:
    """Return unique inline citation IDs preserving order of appearance."""
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _CITATION_RE.finditer(text):
        cid = match.group(1).strip()
        # Ignore common editorial placeholders like [INSERT ...] (spaces excluded by regex)
        if cid.upper() in {"TBD", "TODO", "INSERT", "PLACEHOLDER", "REDACTED"}:
            continue
        if cid not in seen:
            seen.add(cid)
            ordered.append(cid)
    return ordered


def extract_quoted_spans(text: str, *, min_words: int = 3) -> list[str]:
    """Extract double-quoted excerpts containing at least ``min_words`` tokens."""
    quotes: list[str] = []
    for match in re.finditer(r'"([^"\n]+)"', text):
        snippet = normalize_whitespace(match.group(1))
        if len(snippet) >= 6 and len(snippet.split()) >= min_words:
            quotes.append(snippet)
    return quotes


@dataclass(frozen=True)
class ExtractedNumber:
    """Normalized numeric token extracted from prose."""

    raw: str
    value: float
    is_percent: bool
    is_currency: bool
    is_year: bool


_SCALE_MULTIPLIERS: dict[str, float] = {
    "k": 1_000.0,
    "thousand": 1_000.0,
    "m": 1_000_000.0,
    "mn": 1_000_000.0,
    "million": 1_000_000.0,
    "b": 1_000_000_000.0,
    "bn": 1_000_000_000.0,
    "billion": 1_000_000_000.0,
}


def extract_numbers(text: str) -> list[ExtractedNumber]:
    """Extract numeric quantities normalized with basic unit-scale multipliers."""
    results: list[ExtractedNumber] = []
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(1).strip()
        core_match = _NUMERIC_CORE_RE.search(raw)
        if not core_match:
            continue
        try:
            base = float(core_match.group(0).replace(",", ""))
        except ValueError:
            continue
        suffix = raw[core_match.end() :].strip().lower()
        is_percent = suffix in {"%", "percent"} or "%" in raw
        is_currency = raw.startswith(("$", "€", "£")) or suffix in {"usd", "eur", "gbp"}
        scale = _SCALE_MULTIPLIERS.get(suffix, 1.0)
        scaled = base * scale
        is_year = (
            not is_percent
            and not is_currency
            and scale == 1.0
            and "." not in core_match.group(0)
            and 1900 <= int(base) <= 2100
        )
        results.append(
            ExtractedNumber(
                raw=raw,
                value=scaled,
                is_percent=is_percent,
                is_currency=is_currency,
                is_year=is_year,
            )
        )
    return results


def has_negation(text: str) -> bool:
    """Return True if ``text`` contains an explicit negation cue token."""
    raw_words = re.findall(r"[a-zA-Z']+", text.lower())
    return any(w in NEGATION_TOKENS for w in raw_words)


def extract_proper_nouns(text: str) -> set[str]:
    """Extract likely non-sentence-initial proper nouns from text."""
    found: set[str] = set()
    for match in _PROPER_NOUN_RE.finditer(text):
        phrase = match.group(1).strip()
        if phrase.lower() not in STOPWORDS:
            found.add(phrase.lower())
    return found


@dataclass(frozen=True)
class SpanMatch:
    """Best-matching sentence span inside a source text."""

    start_char: int
    end_char: int
    excerpt: str
    overlap_score: float


def find_best_supporting_span(claim: str, source_text: str) -> SpanMatch:
    """Locate the sentence inside ``source_text`` with highest lexical overlap to ``claim``."""
    clean_claim = strip_inline_citations(claim)
    if not source_text.strip():
        return SpanMatch(start_char=0, end_char=0, excerpt="", overlap_score=0.0)

    best_score = -1.0
    best_excerpt = ""
    best_start = 0
    best_end = 0
    search_offset = 0

    for sent in split_sentences(source_text):
        idx = source_text.find(sent, search_offset)
        if idx == -1:
            idx = source_text.lower().find(sent.lower())
        if idx == -1:
            idx = 0
        else:
            search_offset = idx + len(sent)

        prec = lexical_overlap_precision(clean_claim, sent)
        f1 = f1_overlap(clean_claim, sent)
        score = 0.65 * prec + 0.35 * f1
        if score > best_score:
            best_score = score
            best_excerpt = sent
            best_start = idx
            best_end = idx + len(sent)

    if best_score < 0:
        return SpanMatch(start_char=0, end_char=len(source_text), excerpt=source_text, overlap_score=0.0)
    return SpanMatch(
        start_char=best_start,
        end_char=best_end,
        excerpt=best_excerpt,
        overlap_score=round(max(0.0, min(1.0, best_score)), 4),
    )


def estimate_syllables(word: str) -> int:
    """Deterministic English syllable count approximation."""
    cleaned = re.sub(r"[^a-z]", "", word.lower())
    if not cleaned:
        return 0
    if len(cleaned) <= 3:
        return 1
    cleaned = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", cleaned)
    cleaned = re.sub(r"^y", "", cleaned)
    groups = re.findall(r"[aeiouy]{1,2}", cleaned)
    return max(1, len(groups))


def flesch_reading_ease(text: str) -> float:
    """Compute Flesch Reading Ease score clamped to [0.0, 100.0]."""
    sentences = split_sentences(text)
    words = re.findall(r"[a-zA-Z]+", text)
    if not sentences or not words:
        return 0.0
    syllables = sum(estimate_syllables(w) for w in words)
    raw = 206.835 - 1.015 * (len(words) / len(sentences)) - 84.6 * (syllables / len(words))
    return round(max(0.0, min(100.0, raw)), 2)


def count_bullet_lines(text: str) -> int:
    """Count non-empty Markdown bullet lines in ``text``."""
    return sum(1 for ln in text.splitlines() if BULLET_LINE_RE.match(ln))


def count_numbered_lines(text: str) -> int:
    """Count non-empty Markdown numbered list lines in ``text``."""
    return sum(1 for ln in text.splitlines() if NUMBERED_LINE_RE.match(ln))


def redact_sensitive_snippet(snippet: str, visible_chars: int = 4) -> str:
    """Mask the interior of a matched credential or PII pattern for safe audit logging."""
    clean = snippet.strip()
    if visible_chars <= 0 or len(clean) <= visible_chars * 2:
        return "*" * len(clean)
    return f"{clean[:visible_chars]}...<REDACTED>...{clean[-visible_chars:]}"
