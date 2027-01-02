"""Private requests never publish transcripts, submit jobs or contact model providers."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from memory_remains import HostKit, Memory, SessionState
from memory_remains.application import ApplicationMemory
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.live import LiveTurnContext, SubjectMemory
from memory_remains.live.consolidation import SubjectConsolidation
from memory_remains.memory_flush import resolve_memory_flush_runtime_skip
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_memory import save_session_memory
from memory_remains.session_visibility import SessionVisibilityContext

SECRET = "privatepayloadmarker"
PRIVATE = "agent:main:dashboard:incognito-example"


class CountingProvider(FakeEmbeddingProvider):
    def __init__(self):
        super().__init__()
        self.calls = []

    def embed_documents(self, texts):
        self.calls.extend(texts)
        return super().embed_documents(texts)

    def embed_query(self, text):
        self.calls.append(text)
        return super().embed_query(text)


def forbidden(*args, **kwargs):
    pytest.fail("Private content reached a callback")


def assert_no_secret(root):
    for path in root.rglob("*"):
        if path.is_file():
            assert SECRET.encode() not in path.read_bytes(), path


@pytest.mark.parametrize(
    "session_id, flags",
    [
        (PRIVATE, {}),
        (" Subagent:Incognito-Example ", {}),
        ("ordinary", {"incognito": True}),
    ],
)
def test_summary_policy_precedes_every_callback_and_queue(tmp_path, session_id, flags):
    events, calls = [], []
    provider = CountingProvider()

    class Sink:
        def record(self, event):
            calls.append(event)

    def summarize(messages):
        calls.append(messages)
        return "- " + SECRET

    with SubjectMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        dreaming=True,
        embedding_provider=provider,
        on_event=events.append,
    ) as subject:
        provider.calls.clear()
        options = dict(
            transcript=SECRET,
            session_id=session_id,
            summary_llm=summarize,
            trace_sink=Sink(),
            redactor=lambda text: calls.append(text) or text,
            output_redactor=lambda text: calls.append(text) or text,
            **flags,
        )
        results = [
            subject.record_session_summary(**options),
            asyncio.run(subject.async_record_session_summary(**options)),
        ]
    assert not calls and not provider.calls and not events
    assert all(not r.wrote and r.skip_reason == "silent" for r in results)
    assert all(not (r.path or r.raw_text or r.text) for r in results)
    assert_no_secret(tmp_path)


def test_catalog_flag_vetoes_both_key_and_transcript_id_and_rechecks_after_await(tmp_path):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    key, entry = "agent:main:direct:reader", {"sessionId": "chat", "updatedAt": 1}
    catalog.upsert_session(key, entry)
    with Memory.from_workspace(tmp_path / "root", session_catalog=catalog) as memory:
        subject = SubjectMemory(subject_id="reader", memory=memory)

        async def revoke(messages):
            catalog.upsert_session(key, {**entry, "incognito": True})
            return "- " + SECRET

        result = asyncio.run(
            subject.async_record_session_summary(
                session_id="chat",
                transcript=SECRET,
                summary_llm=revoke,
                output_redactor=forbidden,
            )
        )
        assert not result.wrote
        for session_id in (key, "direct:reader", "chat"):
            assert not subject.record_session_summary(
                session_id=session_id,
                transcript=SECRET,
                summary_llm=forbidden,
            ).wrote
        subject.memory = replace(
            memory,
            session_visibility=SessionVisibilityContext(
                load_catalog=lambda: {"alias": {"incognito": True, "sessionId": "remote"}},
            ),
        )
        assert not subject.record_session_summary(
            session_id="remote",
            transcript=SECRET,
            summary_llm=forbidden,
        ).wrote
    assert_no_secret(tmp_path)


def test_private_live_calls_and_low_level_search_never_embed_or_stream(tmp_path):
    provider = CountingProvider()
    with SubjectMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        embedding_provider=provider,
        dreaming=True,
        on_event=forbidden,
    ) as subject:
        provider.calls.clear()
        for session_id, private in ((PRIVATE, False), ("chat", True)):
            context = LiveTurnContext("reader", session_id, SECRET)
            assert not subject.prepare_live_turn(context, incognito=private).memory_results

            async def collect():
                return [
                    event
                    async for event in subject.stream_live_turn(
                        context,
                        llm=forbidden,
                        incognito=private,
                    )
                ]

            assert not asyncio.run(collect())
        assert not subject.memory.search(SECRET, agent_session_key=PRIVATE)["results"]
    assert not provider.calls
    assert_no_secret(tmp_path)


def test_context_covers_direct_calls_pending_tasks_and_worker_handles(tmp_path):
    provider = CountingProvider()
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        embedding_provider=provider,
        dreaming=True,
        on_event=forbidden,
    ) as app:
        app.remember("Orchard", session_id="public", reference_id="one")
        app.preferences.set("tone", "brief")
        provider.calls.clear()
        options = dict(transcript=SECRET, summary_llm=forbidden)

        async def run():
            with app.session(session_id="chat", private=True) as session:
                assert not session.recall(SECRET, resolver=forbidden).background
                with pytest.raises(ValueError, match="private"):
                    session.remember(SECRET)
                assert not session.remember_turn(SECRET, SECRET, select=forbidden)
                assert not session.preferences.extract(SECRET, extractor=forbidden)
                assert not session.preferences.items()
                assert not session.preferences.set("tone", SECRET).changed
                assert not session.record_session_summary(**options).wrote
                pending = session.async_record_session_summary(**options)
                job = asyncio.create_task(
                    app.subject.async_record_session_summary(
                        session_id="other",
                        **options,
                    )
                )
                with ThreadPoolExecutor(1) as pool:
                    assert not pool.submit(session.record_session_summary, **options).result().wrote
                assert not app.preferences.extract(SECRET, session_id="other", extractor=forbidden)
                assert not app.preferences.accept({"tone": SECRET}).changed
                assert not app.subject.memory.search(SECRET)["results"]
                assert not app.subject.memory.curator().append_daily_note(SECRET).changed
                assert not SubjectConsolidation(app.subject).record_recalls(
                    SECRET,
                    [],
                    now_ms=1,
                    on_event=forbidden,
                )
                assert not app.subject.record_session_summary(session_id="other", **options).wrote
                with app.session(session_id="nested") as nested:
                    assert not nested.recall(SECRET).background
                assert (
                    save_session_memory(tmp_path, session_key="other", slug_generator=forbidden)
                    is None
                )
                assert (
                    resolve_memory_flush_runtime_skip(entry={}).reason == "runtime_skip:incognito"
                )
            assert not (await pending).wrote
            assert not (await job).wrote

        asyncio.run(run())
        assert not provider.calls
        assert app.preferences.get("tone") == "brief"
        with app.session(session_id="public") as active:
            assert active.recall("Orchard", include_notes=False).selected_ids == ("one",)
    assert_no_secret(tmp_path)


def test_private_context_does_not_leak_between_ordinary_async_tasks(tmp_path):
    async def run(app):
        started, done = asyncio.Event(), asyncio.Event()

        async def private():
            with app.session(session_id=PRIVATE) as session:
                started.set()
                await done.wait()
                assert not session.recall("Orchard").background

        async def public():
            await started.wait()
            try:
                with app.session(session_id="open") as session:
                    session.remember("Orchard", reference_id="one")
                    assert session.recall("Orchard").selected_ids == ("one",)
            finally:
                done.set()

        await asyncio.gather(private(), public())

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        asyncio.run(run(app))
        with pytest.raises(RuntimeError, match="test"):
            with app.session(session_id="chat", private=True):
                raise RuntimeError("test")
        assert app.recall("Orchard", session_id="open").selected_ids == ("one",)


def test_host_flag_blocks_memory_writes_and_vector_provider(tmp_path):
    provider = CountingProvider()
    state = SessionState(
        session_key="agent:main:chat", session_id="chat", entry={"incognito": True}
    )
    with HostKit.open(
        tmp_path, embedding_provider=provider, dreaming=True, on_event=forbidden
    ) as kit:
        provider.calls.clear()
        assert not kit.dispatch("memory_search", {"query": SECRET}, session=state)["results"]
        result = kit.dispatch("append_daily_note", {"text": SECRET}, session=state)
        assert result["status"] == "error"
    assert not provider.calls
    assert_no_secret(tmp_path)


def test_short_keys_skip_session_reset_and_flush_before_transcript_access(tmp_path):
    key = " Dashboard:Incognito-Example "
    assert save_session_memory(tmp_path, session_key=key, slug_generator=forbidden) is None
    assert (
        resolve_memory_flush_runtime_skip(entry={}, session_key=key).reason
        == "runtime_skip:incognito"
    )


def test_queued_owner_rejects_direct_submission_inside_scope(tmp_path):
    from memory_remains.tools.memory_search import MemorySearchRecallOwner, MemorySearchToolContext

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        memory = app.subject.memory
        memory.curator().append_daily_note("Known orchard marker.")
        hits = memory.search("orchard")["results"]
        assert hits
        owner = MemorySearchRecallOwner(memory.config)
        with app.session(session_id="private", private=True):
            owner.submit(
                context=MemorySearchToolContext(recall=owner),
                store=memory.store,
                config=memory.config,
                query=SECRET,
                results=hits,
                now_ms=1,
            )
        owner.wait()
        assert not (memory.workspace.root / "memory" / ".dreams").exists()
    assert_no_secret(tmp_path)


def test_direct_store_with_session_key_never_embeds_private_queries(tmp_path):
    provider = CountingProvider()
    with Memory.from_workspace(tmp_path, embedding_provider=provider) as memory:
        provider.calls.clear()
        assert not memory.store.search(SECRET, session_key=PRIVATE)
        assert not provider.calls


def test_explicit_private_scope_skips_host_metadata_and_aliases_are_order_independent(tmp_path):
    settings = SessionVisibilityContext(load_catalog=forbidden)
    with Memory.from_workspace(tmp_path, session_visibility=settings) as memory:
        subject = SubjectMemory(subject_id="reader", memory=memory)
        app = ApplicationMemory(subject)
        with app.session(session_id="ordinary", private=True) as session:
            assert not session.record_session_summary(
                transcript=SECRET, summary_llm=forbidden
            ).wrote
        for aliases in (
            {"first": {"sessionId": "id"}, "second": {"sessionId": "id", "incognito": True}},
            {"second": {"sessionId": "id", "incognito": True}, "first": {"sessionId": "id"}},
        ):
            subject.memory = replace(
                memory, session_visibility=SessionVisibilityContext(load_catalog=lambda: aliases)
            )
            assert not subject.record_session_summary(
                session_id="first", transcript=SECRET, summary_llm=forbidden
            ).wrote
    assert_no_secret(tmp_path)


@pytest.mark.parametrize("authority", ["external", "catalog", "retained", "bound-retained"])
@pytest.mark.parametrize(
    "route", ["write", "host-search", "search", "id-search", "no-key", "summary"]
)
def test_alias_and_retained_privacy_are_shared_across_core_and_host(tmp_path, authority, route):
    from memory_remains.tools.memory_search import MemorySearchToolContext

    provider = CountingProvider()
    entry = {"sessionId": "identity"}
    private = {**entry, "incognito": True}
    options = {}
    if authority == "external":
        options["session_visibility"] = SessionVisibilityContext(
            load_catalog=lambda: {"first": entry, "second": private}
        )
    else:
        catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
        catalog.upsert_session("first", entry)
        if authority == "catalog":
            catalog.upsert_session("second", private)
        else:
            catalog.retain_transcript("second", private, provenance_known=True)
        if authority == "bound-retained":
            options["session_visibility"] = SessionVisibilityContext.from_catalog(catalog)
        else:
            options["session_catalog"] = catalog

    state = SessionState(session_key="agent:main:first", session_id="identity", entry={})
    with HostKit.open(
        tmp_path / "workspace",
        embedding_provider=provider,
        dreaming=True,
        on_event=forbidden,
        **options,
    ) as kit:
        provider.calls.clear()
        if route == "write":
            result = kit.dispatch("append_daily_note", {"text": SECRET}, session=state)
            assert result["status"] == "error"
        elif route == "host-search":
            assert not kit.dispatch("memory_search", {"query": SECRET}, session=state)["results"]
        elif route == "summary":
            subject = SubjectMemory(subject_id="reader", memory=kit.memory)
            assert not subject.record_session_summary(
                session_id="identity", transcript=SECRET, summary_llm=forbidden
            ).wrote
        else:
            context = (
                MemorySearchToolContext(requester_session_id="identity")
                if route == "no-key"
                else None
            )
            key = {"search": "first", "id-search": "identity", "no-key": None}[route]
            assert not kit.memory.search(SECRET, agent_session_key=key, context=context)["results"]
    assert not provider.calls
    assert_no_secret(tmp_path)


def test_retired_window_does_not_block_rotated_public_session(tmp_path):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    catalog.upsert_session("first", {"sessionId": "new"})
    catalog.retain_transcript(
        "first", {"sessionId": "old", "incognito": True}, provenance_known=True
    )
    provider = CountingProvider()
    with HostKit.open(
        tmp_path / "workspace", embedding_provider=provider, session_catalog=catalog
    ) as kit:
        provider.calls.clear()
        active = SessionState(session_key="agent:main:first", session_id="new", entry={})
        retired = replace(active, session_id="old")
        assert not kit.dispatch("memory_search", {"query": SECRET}, session=retired)["results"]
        assert not provider.calls
        kit.dispatch("memory_search", {"query": "ordinary"}, session=active)
        assert provider.calls == ["ordinary"]


def test_scope_capture_preserves_summary_coroutine_detection():
    import inspect

    if hasattr(inspect, "markcoroutinefunction"):
        assert inspect.iscoroutinefunction(SubjectMemory.async_record_session_summary)
