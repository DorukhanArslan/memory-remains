"""Recall metadata must not displace visible concepts in promotion candidates."""

import json

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation import (
    derive_concept_tags,
    rank_short_term_promotion_candidates,
    record_short_term_recalls,
)
from memory_remains.consolidation.store import recall_store_path


NOTE = "memory/2026-04-04.md"


def test_german_stopword_and_astral_glossary_boundaries():
    assert derive_concept_tags(NOTE, "kv\U00010400 \U00010400kv s3\U00010400 \U00010400s3 Ich der die und mit the and") == [
        "kv\U00010428", "\U00010428kv", "s3\U00010428", "\U00010428s3",
    ]


@pytest.mark.parametrize("word", ["Ich", "ich", "ICH", "\uff29\uff23\uff28", "\U0001d408\U0001d41c\U0001d421"])
def test_only_the_standalone_normalized_pronoun_is_ignored(word):
    text = f"{word} Ichthyologie Teppich Zeichen"
    assert derive_concept_tags(NOTE, text) == ["ichthyologie", "teppich", "zeichen"]


def test_hidden_tags_never_spend_the_visible_budget():
    body = "achat ahorn atlas birke cedar delta fichte sonne"
    annotated = "<!-- backup qmd router --> Ich " + body
    assert derive_concept_tags(NOTE, annotated) == body.split()
    assert derive_concept_tags(NOTE, annotated, limit=1) == ["achat"]
    assert derive_concept_tags(NOTE, annotated, limit=0) == []


@pytest.mark.parametrize(
    ("text", "visible"),
    [
        ("<!-- project: violetlab -->", ""),
        ("harbor<!-- trigger: private -->garden", "harbor garden"),
        ("harbor<!--\nproject: violetlab\r\n-->garden", "harbor garden"),
        ("<!-- glacier --><!-- S3 -->cedar<!-- qmd -->", "cedar"),
        ("<!-- disabled <!-- old -->harbor -->", "harbor -->"),
        ("<!-- OLD -->harbor <!-- incomplete", "harbor <!-- incomplete"),
        ("<!-- \u8def\u7531\u5668 -->\u7f51\u5173<!-- \ubc31\uc5c5 -->", "\u7f51\u5173"),
        ("<!-- --> <!-- -->", ""),
        ("<!--never closed", "<!--never closed"),
        ("-->harbor", "-->harbor"),
        ("&lt;!-- visible --&gt;", "&lt;!-- visible --&gt;"),
    ],
)
@pytest.mark.parametrize("path", [NOTE, "memory/gateway.md"])
def test_comment_boundaries_preserve_visible_text_and_filename(path, text, visible):
    assert derive_concept_tags(path, text) == derive_concept_tags(path, visible)


@pytest.mark.parametrize("signal", ["recall", "daily", "grounded"])
@pytest.mark.parametrize("metadata", ["project: violetlab", "trigger: mahogany", "priority: sunbird", "backup s3"])
def test_only_visible_terms_reach_stored_and_ranked_tags(tmp_path, signal, metadata):
    now = 1775304000000
    snippet = f"Meet at harbor. <!-- {metadata} -->"
    path = tmp_path / NOTE
    path.parent.mkdir()
    path.write_text(snippet, encoding="utf-8")
    hit = {
        "path": NOTE, "source": "memory", "startLine": 1, "endLine": 1, "score": 0.98,
        "snippet": snippet,
        "provenance": {"originClass": "owner", "sessionKind": "interactive", "observedAt": now},
    }
    assert record_short_term_recalls(
        config=MemoryConfig(tmp_path), query="harbor", now_ms=now, results=[hit], signal_type=signal
    ) == 1
    raw = json.loads(recall_store_path(tmp_path).read_text(encoding="utf-8"))
    (entry,) = raw["entries"].values()
    assert entry["snippet"] == snippet
    assert entry["conceptTags"] == ["meet", "harbor"]
    (ranked,) = rank_short_term_promotion_candidates(
        config=MemoryConfig(tmp_path), now_ms=now, min_score=0, min_recall_count=0, min_unique_queries=0, limit=10
    )
    assert ranked.concept_tags == ("meet", "harbor")
    assert path.read_bytes() == snippet.encode()
