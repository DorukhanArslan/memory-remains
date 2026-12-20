"""Stable source contracts. Fixtures are separate from the observation adapters."""

from __future__ import annotations

from typing import Any

CORE = "extensions/memory-core/src/"
TOOLS = CORE + "memory-tool-contract.ts"
SHORT = CORE + "short-term-promotion-utils.ts"
HOST = "packages/memory-host-sdk/src/host/"
CITATIONS = CORE + "tools.citations.ts"
PROJECTION = HOST + "session-entry-projection.ts"
HYBRID = CORE + "memory/hybrid.ts"
DREAMING = "src/memory-host-sdk/dreaming.ts"
INTENTS = CORE + "standing-intents-model.ts"
SEARCH = "MEMORY_SEARCH_TOOL_CONTRACT"

# Each row names the primary production entry on both sides. Additional direct
# collaborators that are invoked by the adapter are recorded below.
_SPECS = {
    "search-arguments": (
        "tools",
        "Search aliases and precedence",
        TOOLS,
        SEARCH,
        "tools/search_factory",
        "prepare_memory_search_arguments",
    ),
    "search-definition": (
        "tools",
        "Published search description and schema",
        TOOLS,
        SEARCH,
        "tools/memory_search",
        "memory_search_tool_definition",
    ),
    "get-definition": (
        "tools",
        "Published excerpt description and schema",
        TOOLS,
        "MEMORY_GET_TOOL_CONTRACT",
        "tools/memory_get",
        "memory_get_tool_definition",
    ),
    "recall-prompt": (
        "bootstrap",
        "Ordered recall instructions by available tool set",
        TOOLS,
        "buildMemoryPromptSection",
        "prompt_section",
        "build_prompt_section",
    ),
    "search-unavailable": (
        "tools",
        "Complete unavailable result and diagnostics",
        CORE + "tools.shared.ts",
        "buildMemorySearchUnavailableResult",
        "tools/memory_search",
        "build_memory_search_unavailable_result",
    ),
    "corpus-outcomes": (
        "tools",
        "Corpus warning, deadline and error propagation",
        CORE + "memory-corpus.ts",
        "composeMemoryCorpusMetadata",
        "tools/corpus",
        "compose_memory_corpus_metadata",
    ),
    "citations": (
        "privacy",
        "Citation visibility for direct and group sessions",
        CITATIONS,
        "shouldIncludeCitations",
        "tools/citations",
        "should_include_citations",
    ),
    "presentation": (
        "tools",
        "Citation and annotation presentation in result order",
        CITATIONS,
        "buildMemorySearchPresentation",
        "tools/citations",
        "build_memory_search_presentation",
    ),
    "keywords": (
        "retrieval",
        "Ordered default keyword expansion",
        HOST + "query-expansion.ts",
        "extractKeywords",
        "index/keywords",
        "extract_keywords",
    ),
    "fts-tokens": (
        "retrieval",
        "Default FTS query token boundaries",
        CORE + "memory/keyword-query.ts",
        "tokenizeFtsQuery",
        "index/fts",
        "unicode_word_tokens",
    ),
    "bm25": (
        "retrieval",
        "Finite BM25 rank to score",
        CORE + "memory/keyword-query.ts",
        "bm25RankToScore",
        "index/fts",
        "bm25_rank_to_score",
    ),
    "hybrid": (
        "retrieval",
        "Hybrid merge and selection including MMR, decay and eligibility",
        HYBRID,
        "mergeHybridResults",
        "index/hybrid",
        "merge_hybrid_results",
    ),
    "chunks": (
        "storage",
        "Chunk text and source and entry line boundaries",
        HOST + "markdown-chunks.ts",
        "chunkMarkdown",
        "index/chunking",
        "chunk_markdown",
    ),
    "embedding-bytes": (
        "embeddings",
        "Text slices under a UTF-8 byte ceiling",
        HOST + "embedding-input-limits.ts",
        "splitTextToUtf8ByteLimit",
        "index/embedding_limits",
        "split_text_to_utf8_byte_limit",
    ),
    "embedding-order": (
        "embeddings",
        "Provider response validation and request order",
        HOST + "embedding-vectors.ts",
        "readEmbeddingVectors",
        "embeddings/openai_compatible",
        "OpenAICompatibleEmbeddingProvider._embed",
    ),
    "reset": (
        "sessions",
        "Session reset ownership and retained lines",
        HOST + "session-reset-recall.ts",
        "resolveSessionResetRecallCutoff",
        "session_entry",
        "resolve_session_reset_recall_cutoff",
    ),
    "session-text": (
        "sessions",
        "Raw transcript block selection",
        PROJECTION,
        "collectRawSessionText",
        "session_entry",
        "_collect_raw_session_text",
    ),
    "timestamp": (
        "sessions",
        "Message versus record time and date parsing",
        PROJECTION,
        "parseSessionTimestampMs",
        "session_entry",
        "parse_session_timestamp_ms",
    ),
    "origin": (
        "privacy",
        "Turn taint and owner attribution",
        HOST + "session-provenance.ts",
        "classifySessionMessageOrigin",
        "session_memory",
        "classify_session_message_origin",
    ),
    "artifact-path": (
        "workspace",
        "Relative paths tracked for write provenance",
        "src/memory/memory-artifact-provenance.ts",
        "normalizeMemoryArtifactRelativePath",
        "consolidation/artifact_provenance",
        "normalize_memory_artifact_relative_path",
    ),
    "recall-path": (
        "recall",
        "Short-term eligibility by path",
        SHORT,
        "isShortTermMemoryPath",
        "consolidation/recall",
        "is_short_term_memory_path",
    ),
    "corpus-path": (
        "recall",
        "Session corpus path classification",
        SHORT,
        "isShortTermSessionCorpusPath",
        "consolidation/recall",
        "is_short_term_session_corpus_path",
    ),
    "contamination": (
        "recall",
        "Reject scaffolding in dreaming snippets",
        SHORT,
        "isContaminatedDreamingSnippet",
        "consolidation/recall",
        "is_contaminated_dreaming_snippet",
    ),
    "claim": (
        "recall",
        "Claim identity after whitespace normalization",
        SHORT,
        "buildClaimHash",
        "consolidation/recall",
        "build_claim_hash",
    ),
    "promotion-text": (
        "dreaming",
        "Promoted snippet truncation",
        SHORT,
        "formatPromotedSnippetForMemory",
        "consolidation/promotion",
        "_format_promoted_snippet_for_memory",
    ),
    "dream-dedupe": (
        "dreaming",
        "Light phase duplicate aggregation and source keys",
        CORE + "dreaming-snippet-dedupe.ts",
        "dedupeEntries",
        "consolidation/light_phase",
        "dedupe_dreaming_entries",
    ),
    "dream-policy": (
        "dreaming",
        "Deep promotion gates resolved from host configuration",
        DREAMING,
        "resolveMemoryDeepDreamingConfig",
        "consolidation/policy",
        "resolve_deep_dreaming_policy",
    ),
    "budget": (
        "curation",
        "Post-promotion Markdown and dropped section dates",
        CORE + "memory-budget-append.ts",
        "buildBudgetedMemoryAppend",
        "memory_budget",
        "build_budgeted_memory_append",
    ),
    "forget": (
        "forget",
        "Scrubbed Markdown and removal counts",
        CORE + "memory-forget-content.ts",
        "scrubMemoryContent",
        "consolidation/forget",
        "scrub_memory_content",
    ),
    "flush-plan": (
        "flush",
        "Daily flush plan, prompts and limits",
        CORE + "flush-plan.ts",
        "buildMemoryFlushPlan",
        "memory_flush",
        "build_memory_flush_plan_from_config",
    ),
    "flush-cycle": (
        "flush",
        "Duplicate prevention per compaction",
        "src/auto-reply/reply/memory-flush.ts",
        "hasAlreadyFlushedForCurrentCompaction",
        "memory_flush",
        "has_already_flushed_for_current_compaction",
    ),
    "intent-expiry": (
        "automation",
        "Standing intent expiry validation and timestamp",
        CORE + "standing-intents-tool.ts",
        "parseExpiry",
        "standing_intents",
        "StandingIntentStore.create",
    ),
    "embedding-split": (
        "embeddings",
        "Provider batch split behavior after a size error",
        CORE + "memory/manager-embedding-policy.ts",
        "runMemoryEmbeddingBatchRetryWithSplit",
        "index/embedding_policy",
        "run_memory_embedding_batch_retry_with_split",
    ),
    "intent-match": (
        "automation",
        "Standing keyword matching on normalized prompts",
        INTENTS,
        "triggerKeywordMatchesPrompt",
        "standing_intents",
        "_matches_keyword",
    ),
}

_EXTRA = {
    "search-definition": ([TOOLS + "#resolveMemorySourceContract"], []),
    "get-definition": ([TOOLS + "#resolveMemorySourceContract"], []),
    "hybrid": (
        [HYBRID + "#selectHybridSearchResults"],
        ["memory_remains/index/hybrid.py#select_hybrid_search_results"],
    ),
    "dream-policy": ([DREAMING + "#resolveMemoryDreamingPluginConfig"], []),
    "intent-match": (
        [INTENTS + "#prepareStandingIntentMatch"],
        ["memory_remains/standing_intents.py#_terms"],
    ),
    "embedding-order": (
        [],
        [
            "memory_remains/embeddings/openai_compatible.py#OpenAICompatibleEmbeddingProvider.embed_documents"
        ],
    ),
}


def contracts() -> dict[str, dict[str, Any]]:
    result = {}
    for key, (domain, title, source, symbol, module, name) in _SPECS.items():
        py_file = f"memory_remains/{module}.py"
        more_ts, more_py = _EXTRA.get(key, ([], []))
        result[key] = {
            "domain": domain,
            "title": title,
            "upstream": [source],
            "python": [py_file],
            "symbols": {
                "upstream": [f"{source}#{symbol}", *more_ts],
                "python": [f"{py_file}#{name}", *more_py],
            },
            "method": "isolated production functions",
        }
    return result
