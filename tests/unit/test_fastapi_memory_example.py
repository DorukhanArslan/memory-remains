from fastapi import FastAPI
from fastapi.testclient import TestClient

from examples.fastapi_memory import app, memory_router
from memory_remains import Memory


def test_local_memory_routes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with TestClient(app) as client:
        note = {"text": "Use metric units."}
        assert client.post("/memory/preferences", json=note).json() == {
            "action": "added",
            "indexed": True,
        }
        assert client.post("/memory/preferences", json=note).json()["action"] == "unchanged"
        assert client.post("/memory/preferences", json={"text": "a\nb"}).status_code == 422
        assert client.post("/memory/search", json={"query": " "}).status_code == 422
        (hit,) = client.post("/memory/search", json={"query": "metric"}).json()
        assert "Use metric units." in hit["snippet"]
        assert hit["citation"].startswith("USER.md#L")


def test_restarted_app_uses_authenticated_subject(tmp_path):
    def restart(account):
        host = FastAPI()
        host.include_router(memory_router(tmp_path, lambda: account))
        return TestClient(host)

    with restart("alice") as client:
        response = client.post("/memory/preferences", json={"text": "Use metric units."})
        assert response.status_code == 200

    query = {"query": "metric", "user_id": "alice"}
    with restart("bob") as client:
        assert client.post("/memory/search?user_id=alice", json=query).json() == []
    with restart("alice") as client:
        (hit,) = client.post("/memory/search", json=query).json()
        assert "Use metric units." in hit["snippet"]


def test_index_error_does_not_discard_the_saved_note(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def fail_refresh(self, **kwargs):
        raise OSError("index unavailable")

    with TestClient(app) as client:
        with monkeypatch.context() as patch:
            patch.setattr(Memory, "_refresh_index", fail_refresh)
            saved = client.post("/memory/preferences", json={"text": "Use metric units."})
            assert saved.json() == {"action": "added", "indexed": False}

        (hit,) = client.post("/memory/search", json={"query": "metric"}).json()
        assert "Use metric units." in hit["snippet"]
