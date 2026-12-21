"""Public search options, external file grants and actual SQLite publications."""

import httpx
import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig, OpenAICompatibleEmbeddingProvider
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.host.managed_index import ManagedSQLiteMemoryStore
from memory_remains.index.identity import resolve_configured_scope_hash
from memory_remains.tools.get_factory import create_memory_get_tool
from memory_remains.tools.search_factory import create_memory_search_tool
from memory_remains.workspace import MemoryWorkspace


@pytest.mark.parametrize(
    "name,value",
    [
        ("store", {"fts": {"tokenizer": "trigram"}}),
        ("fts_tokenizer", "trigram"),
        ("backend", "postgres"),
        ("multimodal", {"enabled": True, "modalities": ["image", "audio"], "allowPartial": True}),
        ("extraPaths", ["../notes"]),
        ("extra_paths", ["../notes"]),
        ("provider", "auto"),
        ("fallback", "local"),
    ],
)
def test_external_search_options_cannot_silently_configure_the_sdk(tmp_path, name, value):
    root = tmp_path / "unopened"
    with pytest.raises(TypeError, match=name):
        MemoryConfig(root, **{name: value})
    assert not root.exists()


@pytest.mark.parametrize("name,value", [("input_type", "query"), ("batch", {"enabled": True})])
def test_compatible_adapter_refuses_unsupported_wire_options(name, value):
    with pytest.raises(TypeError, match=name):
        OpenAICompatibleEmbeddingProvider(api_key="fixture", model="openai/demo", **{name: value})


def test_adapter_preserves_the_model_and_sends_text_without_input_types(monkeypatch):
    requests = []

    def record(url, *, headers, json, timeout):
        requests.append((url, json))
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"data": [{"embedding": [1, 0]}]}
        )

    monkeypatch.setattr(httpx, "post", record)
    provider = OpenAICompatibleEmbeddingProvider(
        api_key="fixture",
        model="openai/demo",
        base_url="https://example.test/v1",
        output_dimensions=2,
        max_inputs_per_request=1,
    )
    assert provider.embed_documents([]) == []
    assert provider.embed_documents(["note"]) == [[1, 0]]
    assert provider.embed_query("question") == [1, 0]
    assert requests == [
        (
            "https://example.test/v1/embeddings",
            {"model": "openai/demo", "input": [text], "dimensions": 2},
        )
        for text in ("note", "question")
    ]


def test_explicit_vectors_require_a_provider_even_with_environment_credentials(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    root = tmp_path / "workspace"
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=True))
    with pytest.raises(ValueError, match="no embedding provider"):
        Memory.from_workspace(root, config=config)
    with pytest.raises(ValueError, match="provider-none"):
        ManagedSQLiteMemoryStore(config, MemoryWorkspace(root), memory_publication="on-search")
    assert not root.exists()


@pytest.mark.parametrize(
    "source,policy,enabled",
    [
        ("memory", None, False),
        ("sessions", "on-search", False),
        ("memory", "on-search", True),
    ],
)
def test_watching_requires_both_the_policy_and_the_memory_source(tmp_path, source, policy, enabled):
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    workspace = MemoryWorkspace(tmp_path, index_sources=(source,))
    options = {} if policy is None else {"memory_publication": policy}
    store = ManagedSQLiteMemoryStore(config, workspace, **options)
    try:
        watcher = store.memory_watcher
        assert (watcher is not None) == enabled
        if watcher is not None:
            assert watcher.status()["alive"]
    finally:
        store.close()


def test_default_keyword_tokenizer_survives_an_external_index_location_and_reopen(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("\u672c\u5468\u4f1a\u8bae\u5b89\u6392\u660e\u5929\u516c\u5e03\n", encoding="utf-8")
    config = MemoryConfig(root, store_path=tmp_path / "host" / "archive.db")
    for build in (True, False):
        with Memory.from_workspace(root, config=config, initialize=False, reindex=build) as memory:
            assert memory.store.read_index_meta()["ftsTokenizer"] == "unicode61"
            assert memory.search("\u672c\u5468\u4f1a\u8bae\u5b89\u6392\u660e\u5929\u516c\u5e03", min_score=0)["results"]
            assert not memory.search("\u4f1a\u8bae\u5b89\u6392", min_score=0)["results"]
    assert config.store_path.read_bytes().startswith(b"SQLite format 3\x00")


def test_external_discovery_and_authorized_reads_never_extend_the_index(tmp_path):
    root = tmp_path / "workspace"
    external = tmp_path / "external"
    (root / "memory").mkdir(parents=True)
    external.mkdir()
    (root / "memory/local.md").write_text("Indigo local.", encoding="utf-8")
    (root / "memory/local.png").write_bytes(b"\xff\x00")
    (external / "allowed.md").write_text("OrchidExternal.", encoding="utf-8")
    (external / "other.md").write_text("Unlisted.", encoding="utf-8")
    (external / "image.PNG").write_bytes(b"\xff\x00")
    (external / "voice.mp3").write_bytes(b"\x00\x01")
    workspace = MemoryWorkspace(root)
    extras = [str(external)]
    names = {f.rel_path for f in workspace.discover_memory_files(extra_paths=extras)}
    assert names == {"memory/local.md", "../external/allowed.md", "../external/other.md"}
    for kind, name in (("image", "image.PNG"), ("audio", "voice.mp3")):
        settings = {"enabled": True, "modalities": [kind], "maxFileBytes": 1}
        observed = workspace.discover_memory_files(extra_paths=extras, multimodal=settings)
        assert {f.rel_path for f in observed} == names | {"../external/" + name}

    config = MemoryConfig(root, search_min_score=0)
    get = create_memory_get_tool(
        config, extra_paths=[{"path": str(external), "pattern": "allowed*"}]
    )
    request = {"path": str(external / "allowed.md")}
    assert get.execute("read", request)["details"]["text"] == "OrchidExternal."
    restricted = create_memory_get_tool(config)
    assert (
        restricted.execute("unconfigured", request)["details"]["code"] == "MEMORY_PATH_NOT_ALLOWED"
    )
    for name in ("other.md", "image.PNG", "voice.mp3"):
        tool = get if name == "other.md" else create_memory_get_tool(config, extra_paths=extras)
        denied = tool.execute("outside", {"path": str(external / name)})["details"]
        assert denied["code"] == "MEMORY_PATH_NOT_ALLOWED"

    embedded = []

    class RecordingProvider(FakeEmbeddingProvider):
        def embed_documents(self, texts):
            embedded.extend(texts)
            return super().embed_documents(texts)

    with Memory.from_workspace(
        root, config=config, initialize=False, embedding_provider=RecordingProvider()
    ) as memory:
        search = create_memory_search_tool(config, memory.store, extra_paths=extras)
        assert "configured extra paths" in search.description
        assert memory.store.read_index_meta()["scopeHash"] == resolve_configured_scope_hash()
        memory.store.reindex(memory.workspace, force=True)
        assert embedded and set(embedded) == {"Indigo local."}
        index = memory.store.read_published_index()
        for table in ("chunks", "sources", "fts", "paths"):
            assert {row["path"] for row in index[table]} == {"memory/local.md"}

    # A lexical reader avoids unrelated vector matches for an absent word.
    with Memory.from_workspace(root, config=config, initialize=False, reindex=False) as memory:
        search = create_memory_search_tool(config, memory.store, extra_paths=extras)
        hits = search.execute("local", {"query": "Indigo"})["details"]["results"]
        assert [r["path"] for r in hits] == ["memory/local.md"]
        assert not search.execute("outside", {"query": "OrchidExternal"})["details"]["results"]
        search.wait_for_recalls(timeout=5)
