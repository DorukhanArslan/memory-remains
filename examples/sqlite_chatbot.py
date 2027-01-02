"""A local two-user chatbot. All model calls are deterministic and offline."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains.application import ApplicationMemory
from memory_remains.embeddings import FakeEmbeddingProvider


def reply(messages: list[dict[str, str]]) -> str:
    """Stand in for a chat model and read only the selected context."""
    if len(messages) == 1:
        return "I have no approved information."
    return json.loads(messages[0]["content"].split("\n", 1)[1])[0]["text"]


def main(root: Path) -> None:
    # In an application, derive this scope from authentication. The host owns the grants.
    grants = {
        "alex": {"turn-1": "My project is Snowdrop."},
        "sam": {"turn-1": "My project is Sunflower."},
    }
    provider = FakeEmbeddingProvider()  # Exercises the interface without a model download.

    def open_user(user: str):
        return ApplicationMemory.open(
            workspace_dir=root, subject_id=user, embedding_provider=provider, search_mode="hybrid"
        )

    for user, approved in grants.items():
        with open_user(user) as app, app.session(session_id="one") as session:
            session.remember(approved["turn-1"], reference_id="turn-1")

    def ask(user: str, *, private: bool = False) -> str:
        def resolve(ids: tuple[str, ...]):
            return {ref: grants[user][ref] for ref in ids if ref in grants[user]}

        with open_user(user) as app, app.session(session_id="two", private=private) as session:
            messages = session.recall("What was my project?", resolver=resolve).messages
        return reply(messages)

    for user in grants:
        answer = ask(user)
        assert answer == grants[user]["turn-1"]
        print(user, answer)
    print("private", ask("alex", private=True))
    grants["alex"].clear()
    print("revoked", ask("alex"))
    with open_user("alex") as app:
        assert app.forget(reference_id="turn-1").deleted == ("turn-1",)
    assert ask("sam") == grants["sam"]["turn-1"]


if __name__ == "__main__":
    with TemporaryDirectory() as demo:
        main(Path(demo))
