"""An embedding endpoint owns its query string and the vectors returned from that route."""

import json

import httpx
import pytest

from memory_remains import MemoryConfig, OpenAICompatibleEmbeddingProvider
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


ORIGIN = "https://embeddings.invalid"
BASE = ORIGIN + "/tenant/v1"
MODEL = "text-embedding-3-small"


def provider(base_url):
    return OpenAICompatibleEmbeddingProvider(
        api_key="fixture", model=MODEL, base_url=base_url, output_dimensions=2,
    )


@pytest.mark.parametrize(("configured", "expected"), [
    (BASE, "/tenant/v1/embeddings"),
    (BASE + "/", "/tenant/v1/embeddings"),
    ("  " + BASE + "/  ", "/tenant/v1/embeddings"),
    (ORIGIN + "?key=alpha", "/embeddings?key=alpha"),
    (BASE + "?tenant=beta", "/tenant/v1/embeddings?tenant=beta"),
    (BASE + "/?tenant=beta#local", "/tenant/v1/embeddings?tenant=beta"),
    (BASE + "///?tenant=beta/", "/tenant/v1/embeddings?tenant=beta/"),
    (BASE + "#fragment?ignored", "/tenant/v1/embeddings"),
    (BASE + "?", "/tenant/v1/embeddings?"),
    (ORIGIN + "/a%2Fb//v1?x=%23&x=&x=a+b&flag&next=/a?b#end",
     "/a%2Fb//v1/embeddings?x=%23&x=&x=a+b&flag&next=/a?b"),
])
def test_embedding_route_preserves_raw_query(monkeypatch, configured, expected):
    requests = []

    def reply(request):
        requests.append(request)
        texts = json.loads(request.content)["input"]
        rows = [{"index": i, "embedding": [len(text), i]} for i, text in enumerate(texts)]
        return httpx.Response(200, json={"data": rows[::-1]})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        monkeypatch.setattr(httpx, "post", client.post)
        endpoint = provider(configured)
        assert endpoint.embed_query("abc") == [3, 0]
        assert endpoint.embed_documents(["d", "ef"]) == [[1, 0], [2, 1]]

    assert len(requests) == 2
    for request, texts in zip(requests, [["abc"], ["d", "ef"]], strict=True):
        assert request.method == "POST"
        assert request.url.host == "embeddings.invalid"
        assert request.url.raw_path == expected.encode()
        assert not request.url.fragment
        assert json.loads(request.content) == {"model": MODEL, "dimensions": 2, "input": texts}


def previous_identity(base_url):
    return {
        "provider": "openai-compatible", "baseUrl": base_url, "model": MODEL,
        "responseOrderVersion": 1, "outputDimensionality": 2,
    }


def test_route_identity_keeps_plain_endpoints_and_separates_query_values():
    assert provider(BASE + "/").cache_key_data() == previous_identity(BASE)
    assert provider(BASE + "#ignored").cache_key_data() == previous_identity(BASE)
    tenant = provider(BASE + "?tenant=a").cache_key_data()
    assert tenant == provider(BASE + "/?tenant=a#local").cache_key_data()
    assert tenant != provider(BASE + "?tenant=a/").cache_key_data()
    assert tenant != provider(BASE + "?tenant=b").cache_key_data()
    assert tenant != previous_identity(BASE + "?tenant=a")


def test_old_query_vectors_cannot_return_after_repair_or_reopen(tmp_path, monkeypatch):
    note = "- amber compass\n- cobalt sail\n"
    (tmp_path / "MEMORY.md").write_text(note)
    config = MemoryConfig(tmp_path)
    workspace = MemoryWorkspace(tmp_path)
    base = BASE + "?tenant=alpha"
    old = provider(base)
    # The previous client sent the body to /tenant/v1?tenant=alpha/embeddings.
    old.cache_key_data = lambda: previous_identity(base)
    old.embed_documents = lambda texts: [[0, 1], [1, 0]]
    old.embed_query = lambda text: [1, 0]
    legacy = SQLiteMemoryStore(config, old)
    legacy.reindex(workspace)
    assert legacy.search("signal", max_results=1)[0].start_line == 2

    batches = []

    def reply(request):
        assert request.url.raw_path == b"/tenant/v1/embeddings?tenant=alpha"
        texts = json.loads(request.content)["input"]
        if texts != ["signal"]:
            batches.append(texts)
        vectors = {"- amber compass": [1, 0], "- cobalt sail": [0, 1], "signal": [1, 0]}
        rows = [{"embedding": vectors[text.strip()]} for text in texts]
        return httpx.Response(200, json={"data": rows})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        monkeypatch.setattr(httpx, "post", client.post)
        current = SQLiteMemoryStore(config, provider(base))
        assert current.index_identity().get("code") == "provider_settings"
        assert current.search("signal") == []
        current.reindex(workspace)
        assert current.search("signal", max_results=1)[0].start_line == 1
        reopened = SQLiteMemoryStore(config, provider(base))
        assert reopened.index_identity() == {"status": "valid"}
        reopened.reindex(workspace, force=True)
        assert reopened.search("signal", max_results=1)[0].start_line == 1
    assert len(batches) == 1
    assert [line.strip() for line in batches[0]] == note.splitlines()
    assert (tmp_path / "MEMORY.md").read_text() == note


def test_plain_route_can_reopen_its_existing_index(tmp_path):
    (tmp_path / "MEMORY.md").write_text("- unchanged route\n")
    config = MemoryConfig(tmp_path)
    old = provider(BASE)
    old.cache_key_data = lambda: previous_identity(BASE)
    old.embed_documents = lambda texts: [[1, 0]]
    SQLiteMemoryStore(config, old).reindex(MemoryWorkspace(tmp_path))
    current = SQLiteMemoryStore(config, provider(BASE + "/"))
    assert current.index_identity() == {"status": "valid"}
