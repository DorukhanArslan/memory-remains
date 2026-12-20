"""Keyword retrieval of the memory index (OpenClaw ``memory/manager-search.ts`` and
``manager-keyword-retrieval.ts``).

Two surfaces feed one candidate list: the chunk text (FTS5 over ``chunks_fts``, BM25) and the file
path (FTS5 over ``paths_fts``, with exact-path tiers: a query that names a file, a basename or a
stem). Hits keep their raw BM25 ``text_score`` and carry a boosted ``score`` (query overlap, path
and length boosts) that ranks them. This module holds the pure parts: the path matcher, the boost
and the merge/limit/compare of hits; the SQL is in :mod:`sqlite_store`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from memory_remains._icu import lowercase, normalize_nfc, normalize_nfd, simple_case_fold, uppercase
from memory_remains.bootstrap._js import js_trim, locale_sort_key
from memory_remains.index.cjk_chars import utf16_length
from memory_remains.index.fts import unicode_word_tokens
from memory_remains.index.hybrid import HYBRID_METADATA_MISSING

EXACT_PATH_CANDIDATE_LIMIT = 200
SNIPPET_MAX_CHARS = 700
_NFC_COMPATIBLE = tuple(map(int, unicodedata.unidata_version.split(".")[:2])) <= (17, 0)


@dataclass
class KeywordHit:
    id: str
    path: str
    start_line: int
    end_line: int
    source: str
    snippet: str
    score: float
    text_score: float
    path_score: float = 0.0
    exact_path_specificity: int = 0
    has_body_match: bool = True
    importance: Any = HYBRID_METADATA_MISSING
    triggers: Any = HYBRID_METADATA_MISSING
    project_key: Any = HYBRID_METADATA_MISSING
    provenance: Any = HYBRID_METADATA_MISSING
    source_mtime: Any = HYBRID_METADATA_MISSING

    def to_payload(self) -> dict[str, Any]:
        """Serialize every native keyword field, retaining only present annotations."""
        result = {
            "id": self.id, "path": self.path, "startLine": self.start_line,
            "endLine": self.end_line, "source": self.source, "snippet": self.snippet,
            "score": self.score, "textScore": self.text_score, "pathScore": self.path_score,
            "exactPathSpecificity": self.exact_path_specificity,
            "hasBodyMatch": self.has_body_match,
        }
        for key, value in (("importance", self.importance), ("triggers", self.triggers),
                           ("projectKey", self.project_key), ("provenance", self.provenance),
                           ("sourceMtime", self.source_mtime)):
            if value is not HYBRID_METADATA_MISSING:
                result[key] = value
        return result


def _word_tokens(raw: str) -> list[str]:
    tokens: list[str] = []
    current: list[str] = []
    for char in raw:
        if char.isalnum() or char == "_":
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


def normalize_search_tokens(raw: str) -> list[str]:
    """``normalizeSearchTokens``: NFC, lower-cased word tokens."""
    return [lowercase(token) for token in unicode_word_tokens(normalize_nfc(raw))]


def _fold_literal(value: str) -> str:
    if value.isascii():
        return value.lower()
    # NFC is stable for assigned characters. Python's printable set excludes
    # unassigned code points and surrogates, which need the pinned ICU data.
    if _NFC_COMPATIBLE and value.isprintable():
        return simple_case_fold(unicodedata.normalize("NFC", value))
    return simple_case_fold(normalize_nfc(value))


def prepare_query_matchers(ranking_query: str) -> list[str]:
    """Deduplicate lowercase tokens before folding, as in manager-search.ts."""
    return [_fold_literal(token) for token in dict.fromkeys(normalize_search_tokens(ranking_query))]


def score_fallback_keyword_result(
    *,
    query_matchers: list[str],
    path: str,
    text: str,
    fts_score: float,
) -> float:
    """``scoreFallbackKeywordResult``: the BM25 score plus lexical overlap, path and length boosts."""
    if not query_matchers:
        return fts_score
    # Distinct lowercase spellings still count separately for density.
    token_set = set(normalize_search_tokens(text))
    # Simple folding preserves length. Skip words that cannot match any query term.
    lengths = {len(term) for term in query_matchers}
    words = {simple_case_fold(token) for token in token_set if len(token) in lengths}
    overlap = sum(literal in words for literal in query_matchers)
    unique_query_overlap = overlap / len(query_matchers)
    density = overlap / max(len(token_set), 1)
    normalized_path = _fold_literal(path)
    path_boost = 0.0
    for literal in query_matchers:
        if literal in normalized_path:
            path_boost += 0.18
    text_length_boost = min(utf16_length(text) / 160, 0.18)
    lexical_boost = unique_query_overlap * 0.45 + density * 0.2 + path_boost + text_length_boost
    return (fts_score + lexical_boost) / (1 + lexical_boost)


def _normalize_path_identifier(value: str) -> str:
    text = js_trim(value).replace("\\", "/")
    if text.startswith("./"):
        text = text[2:]
    # Exact path tiers use toLowerCase(), separately from the /iu lexical boost.
    return lowercase(normalize_nfc(text))


def prepare_exact_path_matcher(query: str) -> Callable[[str], int]:
    """``prepareExactPathMatcher``: 3 full path, 2 basename, 1 stem, else 0."""
    normalized_query = _normalize_path_identifier(query)
    if not normalized_query or normalized_query == ".":
        return lambda _path: 0
    has_directory = "/" in normalized_query

    def match(candidate_path: str) -> int:
        normalized_path = _normalize_path_identifier(candidate_path)
        if normalized_query == normalized_path:
            return 3
        if has_directory:
            return 0
        basename = normalized_path.split("/")[-1]
        if normalized_query == basename:
            return 2
        extension_index = basename.rfind(".")
        stem = basename[:extension_index] if extension_index > 0 else basename
        return 1 if normalized_query == stem else 0

    return match


def build_exact_path_candidate_patterns(query: str) -> list[str]:
    """Bound SQLite candidates before applying the original-query path matcher."""
    normalized = js_trim(query).replace("\\", "/")
    if normalized.startswith("./"):
        normalized = normalized[2:]
    if not normalized or normalized == ".":
        return []
    canonical = list(dict.fromkeys((normalize_nfc(normalized), normalize_nfd(normalized))))
    forms = dict.fromkeys(canonical)
    if not normalized.isascii():
        for form in canonical:
            forms[lowercase(form)] = None
            forms[uppercase(form)] = None

    def escape_like(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    patterns: dict[str, None] = {}
    for form in forms:
        escaped = escape_like(form)
        patterns[escaped] = None
        if "/" not in normalized:
            for value in (f"{escaped}.%", f"%/{escaped}", f"%/{escaped}.%"):
                patterns[value] = None
    if not normalized.isascii():
        anchors = re.findall(r"[a-z0-9_]+", lowercase(normalize_nfd(normalized)))
        if anchors:
            patterns[f"%{escape_like(max(anchors, key=len))}%"] = None
        if lowercase(normalized) != uppercase(normalized):
            first = next(character for character in normalized if not character.isascii())
            for anchor in dict.fromkeys((first, lowercase(first), uppercase(first))):
                patterns[f"%{escape_like(anchor)}%"] = None
    return list(patterns)


def normalized_literal_contains(value: object, term: object) -> int:
    """NFC literal substring admission with Unicode simple case folding."""
    if not isinstance(value, str) or not isinstance(term, str):
        return 0
    return int(_fold_literal(term) in _fold_literal(value))


def prepare_literal_contains(terms: list[str]) -> Callable[[object, object], int]:
    """Fold the bound literals once per SQL search, without caching file paths."""
    prepared = {term: _fold_literal(term) for term in dict.fromkeys(terms)}

    def contains(value: object, term: object) -> int:
        if not isinstance(term, str) or term not in prepared:
            # A failed MATCH can retry with additional fallback terms.
            return normalized_literal_contains(value, term)
        return int(isinstance(value, str) and prepared[term] in _fold_literal(value))

    return contains


def _body_score(hit: KeywordHit) -> float:
    return hit.score if hit.has_body_match else 0.0


def keyword_hit_sort_key(hit: KeywordHit, *, prefer_exact_body: bool = True):
    """``compareKeywordSearchHits`` as a sort key."""
    body_presence = (
        -int(hit.has_body_match) if prefer_exact_body and hit.exact_path_specificity > 0 else 0
    )
    return (
        -hit.exact_path_specificity,
        body_presence,
        -hit.score,
        -hit.text_score,
        -hit.path_score if hit.exact_path_specificity == 0 else 0,
        locale_sort_key(hit.path),
        hit.start_line,
        locale_sort_key(hit.id),
    )


def merge_keyword_search_hits(
    result_sets: list[list[KeywordHit]], exact_path_query: str
) -> list[KeywordHit]:
    """``mergeKeywordSearchHits``: by chunk id; only the original query claims exact path tiers."""
    match_exact_path = prepare_exact_path_matcher(exact_path_query)
    seen: dict[str, KeywordHit] = {}
    for results in result_sets:
        for result in results:
            existing = seen.get(result.id)
            if existing is None:
                result.exact_path_specificity = match_exact_path(result.path)
                seen[result.id] = result
                continue
            existing_has_body = existing.has_body_match
            result_has_body = result.has_body_match
            existing_body = existing.score if existing_has_body else 0.0
            result_body = result.score if result_has_body else 0.0
            existing.text_score = max(existing.text_score, result.text_score)
            existing.path_score = max(existing.path_score, result.path_score)
            existing.has_body_match = existing.has_body_match or result.has_body_match
            body_score = max(existing_body, result_body)
            existing.score = body_score if body_score > 0 else existing.path_score
            # Path hits project the first chunk; a real body-match snippet stays authoritative.
            if (result_has_body and not existing_has_body) or (
                result_has_body == existing_has_body
                and utf16_length(result.snippet) > utf16_length(existing.snippet)
            ):
                existing.snippet = result.snippet
    merged = list(seen.values())
    for result in merged:
        if not result.has_body_match:
            # A uniform exact-only baseline lets temporal decay order otherwise equivalent
            # filename hits without reusing incomparable path BM25.
            result.score = 1.0 if result.exact_path_specificity > 0 else result.path_score
    return sorted(merged, key=keyword_hit_sort_key)


def limit_keyword_search_hits(results: list[KeywordHit], non_exact_limit: int) -> list[KeywordHit]:
    """``limitKeywordSearchHits``: bounded exact-path tier, then the non-exact window."""
    ranked = sorted(results, key=keyword_hit_sort_key)
    exact_body = [h for h in ranked if h.exact_path_specificity > 0 and h.has_body_match][
        :non_exact_limit
    ]
    exact_path_only = [h for h in ranked if h.exact_path_specificity > 0 and not h.has_body_match]
    bounded_exact = sorted(exact_body + exact_path_only, key=keyword_hit_sort_key)
    selected_path_keys: set[str] = set()
    for entry in bounded_exact:
        selected_path_keys.add(f"{entry.source}:{entry.path}")
        if len(selected_path_keys) == EXACT_PATH_CANDIDATE_LIMIT:
            break
    exact = [h for h in bounded_exact if f"{h.source}:{h.path}" in selected_path_keys]
    non_exact = [h for h in ranked if h.exact_path_specificity == 0][:non_exact_limit]
    return exact + non_exact
