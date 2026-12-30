"""Exercise the public host API without live models, databases or credential access."""

import json
from contextlib import contextmanager

import pytest

from memory_remains.live import SubjectMemory


def open_app(root, subject_id="person", **options):
    from memory_remains.application import ApplicationMemory

    return ApplicationMemory.open(workspace_dir=root, subject_id=subject_id, **options)


@pytest.mark.parametrize("n", [10, 11, 12])
@pytest.mark.parametrize("same", [True, False])
@pytest.mark.parametrize("index_filler", [True, False])
def test_original_record_survives_recent_window(tmp_path, n, same, index_filler):
    with open_app(tmp_path) as app:
        app.remember("My savings goal is Snowdrop.", reference_id="goal", session_id="old")
        if index_filler:
            for i in range(1, n):
                app.remember(f"I read chapter {i}.", reference_id=str(i), session_id="old")
    with open_app(tmp_path) as app:
        result = app.recall(
            "What was my savings goal?",
            session_id="old" if same else "new",
            recent_limit=6,
            match_limit=1,
        )
        assert result.selected_ids[0] == "goal"
        assert result.messages[0]["content"].count("Snowdrop") == 1
        assert result.messages[-1] == {"role": "user", "content": "What was my savings goal?"}
        assert all(m["role"] == "user" for m in result.messages)
        assert len(result.selected_ids) == (7 if index_filler else 1)


def test_authorize_before_prompt_and_do_not_replace_denials_with_index_text(tmp_path):
    with open_app(tmp_path) as app:
        for ref in ("verified", "unavailable", "in-history"):
            app.remember(
                "Project index terms",
                reference_id=ref,
                session_id="one",
                metadata={"internal": "never send this"},
            )
        called = []

        def resolve(ids):
            called.append(ids)
            return {"verified": "Approved text", "foreign": "Unrelated"}

        result = app.recall(
            "project",
            session_id="two",
            resolver=resolve,
            exclude_ids=["in-history"],
            recent_limit=3,
            match_limit=1,
        )
        assert called == [("unavailable", "verified")]
        assert result.selected_ids == ("verified",)
        assert "Approved text" in result.messages[0]["content"]
        for private in ("Project index terms", "never send this", "Unrelated", "verified"):
            assert private not in str(result.messages)
        assert {d.reference_id: d.reason for d in result.decisions} == {
            "in-history": "excluded",
            "unavailable": "unresolved",
            "verified": "selected",
        }
        assert "Project index terms" not in repr(result.decisions)
        assert result.evaluate({"verified"}).recall == 1
        assert result.evaluate({"verified"}).precision == 1
        assert result.evaluate({"unavailable"}).recall == 0

        def failed(ids):
            raise RuntimeError("Database unavailable")

        with pytest.raises(RuntimeError, match="Database unavailable"):
            app.recall("project", session_id="two", resolver=failed)


def test_budget_counts_whole_rendered_memory_skips_oversize_and_deduplicates(tmp_path):
    with open_app(tmp_path) as app:
        app.remember("Meeting tomorrow", reference_id="a", session_id="x")
        app.remember("Meeting tomorrow", reference_id="b", session_id="x")
        app.remember("Meeting " * 200, reference_id="c", session_id="x")
        result = app.recall("Meeting", session_id="y", token_budget=240, count_tokens=len)
        assert result.selected_ids == ("b",)
        assert result.tokens == len(result.messages[0]["content"]) <= 240
        assert {d.reason for d in result.decisions} == {"selected", "duplicate", "budget"}
        empty = app.recall("Meeting", session_id="y", token_budget=0)
        assert empty.messages == [{"role": "user", "content": "Meeting"}]
        assert empty.selected_ids == ()
        assert empty.evaluate({"a"}).recall == 0
        assert empty.evaluate({"a"}).retrieval_recall == 1
        with pytest.raises(ValueError):
            app.recall("Meeting", session_id="y", count_tokens=lambda _: -1)


def test_metrics_include_negative_queries_and_distinguish_recent_history(tmp_path):
    with open_app(tmp_path) as app:
        app.remember("Orchard records", session_id="s", reference_id="source")
        negative = app.recall("zebra", session_id="s")
        assert negative.selected_ids == ()
        assert negative.evaluate(set()).false_positives == 0
        assert negative.evaluate(set()).recall is None
        recent = app.recall("zebra", session_id="s", recent_limit=1)
        assert recent.evaluate(set()).false_positives == 1
        assert recent.evaluate({"source"}).retrieval_recall == 0
        assert recent.evaluate({"source"}).recall == 1
        assert recent.decisions[0].source == "recent"


def test_explicit_turn_policy_and_approved_preferences_survive_restart(tmp_path):
    with open_app(tmp_path) as app:
        assert (
            app.remember_turn("private", "private", session_id="s", select=lambda user, reply: None)
            is None
        )
        record = app.remember_turn(
            "My color is amber.",
            "secret assistant input",
            session_id="s",
            select=lambda user, reply: user,
        )
        assert record.reference_id
        proposals = app.preferences.extract(
            "short answers", session_id="s", extractor=lambda _: {"detail": "brief"}
        )
        assert not app.preferences.items()
        app.preferences.accept(proposals)
        app.preferences.set("detail", "extensive")
    with open_app(tmp_path) as app:
        out = app.recall("color", session_id="t")
        assert out.selected_ids == (record.reference_id,)
        text = json.dumps(out.messages)
        assert "amber" in text and "extensive" in text
        assert "brief" not in text and "secret assistant" not in text
        assert app.records.remove(record.reference_id)
        assert not app.recall("color", session_id="s").selected_ids
    with open_app(tmp_path, "other") as app:
        assert len(app.recall("color", session_id="s").messages) == 1


def test_legacy_search_is_optional_and_application_records_never_reach_core(tmp_path):
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="person") as subject:
        subject.memory.curator().add_memory_entry("Trips", "Visit the observatory.")
        original = subject.memory.search("observatory")
    with open_app(tmp_path) as app:
        app.remember("Woodpecker", reference_id="host", session_id="s")
        result = app.recall("observatory", session_id="s")
        assert "Visit the observatory" in result.messages[0]["content"]
        assert any(d.source == "note" for d in result.decisions)
        external = app.recall("observatory", session_id="s", include_notes=False)
        assert len(external.messages) == 1
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="person") as subject:
        assert not subject.memory.search("Woodpecker")["results"]
        reopened = subject.memory.search("observatory")
        # Runtime duration is diagnostic, not part of the search result.
        for response in (original, reopened):
            for key in ("searchMs", "toolMs", "outsideSearchMs"):
                response["debug"].pop(key)
        assert reopened == original


@pytest.mark.parametrize(
    "session_id", ["agent:main:dashboard:incognito-demo", "dashboard:incognito-demo"]
)
def test_private_session_skips_read_write_extraction_and_host_callbacks(tmp_path, session_id):
    def unexpected(*args):
        pytest.fail("Private turn invoked a callback")

    with open_app(tmp_path, dreaming=True, on_event=unexpected) as app:
        app.remember("Active note", session_id="s", reference_id="one")
        result = app.recall("Active", session_id=session_id, resolver=unexpected)
        assert result.messages == [{"role": "user", "content": "Active"}]
        assert not result.decisions
        with pytest.raises(ValueError):
            app.remember("Private", session_id=session_id)
        assert app.remember_turn("X", "Y", session_id=session_id, select=unexpected) is None
        assert not app.preferences.extract("X", session_id=session_id, extractor=unexpected)
        assert not app.records.search("private")


def test_provider_sees_closed_subject_on_success_and_original_failure_on_error(tmp_path):
    from memory_remains.application import ApplicationMemory

    events = []

    class Storage:
        @contextmanager
        def workspace(self, subject_id):
            assert subject_id == "person"
            try:
                yield tmp_path
            except RuntimeError:
                events.append("abort")
                raise
            else:
                events.append("save")

    with ApplicationMemory.open(
        storage=Storage(),
        subject_id="person",
        dreaming=True,
        on_event=lambda e: events.append(e["type"]),
    ) as app:
        app.subject.memory.curator().append_daily_note("Test project.")
    assert "memory.dream.completed" in events
    assert events[-1] == "save"
    with pytest.raises(RuntimeError, match="stop"):
        with ApplicationMemory.open(storage=Storage(), subject_id="person"):
            raise RuntimeError("stop")
    assert events[-1] == "abort"
    with pytest.raises(ValueError):
        with ApplicationMemory.open(workspace_dir=tmp_path, storage=Storage(), subject_id="person"):
            pass


def test_resolver_only_sees_requested_ids_and_controls_the_entire_background(tmp_path):
    with open_app(tmp_path) as app:
        app.preferences.set("preferred_name", "Rowan")
        app.subject.memory.curator().add_memory_entry("Projects", "Research at the observatory.")
        app.remember("Observatory", session_id="old", reference_id="one")
        result = app.recall("observatory", session_id="new", resolver=lambda ids: {})
        assert not result.background
        assert result.decisions[0].reason == "unresolved"


def test_importing_the_application_does_not_enable_it_for_existing_subjects(tmp_path):
    from memory_remains.application import ApplicationMemory

    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="unchanged") as subject:
        folder = subject.memory.workspace.root
        before = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        wrapped = ApplicationMemory(subject)
        assert wrapped.subject is subject
        assert not wrapped.recall("test", session_id="s", include_notes=False).background
        assert {
            p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()
        } == before
        assert not (folder / ".application").exists()


def test_closed_workspace_cannot_be_recreated_by_a_stale_handle(tmp_path):
    with open_app(tmp_path) as app:
        app.remember("Initial", session_id="s")
    with pytest.raises(RuntimeError, match="closed"):
        app.remember("Unpublished", session_id="s")
    with pytest.raises(RuntimeError, match="closed"):
        app.preferences.set("length", "short")
    with pytest.raises(RuntimeError, match="closed"):
        app.recall("Initial", session_id="s")


def test_catalog_revocation_filters_both_source_and_requester_before_callbacks(tmp_path):
    from memory_remains import Memory
    from memory_remains.application import ApplicationMemory
    from memory_remains.session_catalog import MemorySessionCatalog

    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    key = "agent:main:direct:account"
    entry = {"sessionId": "chat", "updatedAt": 1}
    catalog.upsert_session(key, entry)
    with Memory.from_workspace(tmp_path / "root", session_catalog=catalog) as memory:
        app = ApplicationMemory(SubjectMemory(subject_id="one", memory=memory))
        app.remember("Orchard", reference_id="by-key", session_id=key)
        app.remember("Orchard", reference_id="by-id", session_id="chat")
        catalog.upsert_session(key, {**entry, "incognito": True})

        def forbidden(*args):
            pytest.fail("Private data reached the host")

        assert not app.recall(
            "Orchard", session_id="other", resolver=forbidden, recent_limit=3
        ).decisions
        with pytest.raises(ValueError):
            app.remember("Private", session_id="chat")
        assert not app.preferences.extract("text", session_id="chat", extractor=forbidden)


def test_default_workspace_template_is_not_a_user_fact(tmp_path):
    with open_app(tmp_path) as app:
        assert not app.recall("preferences", session_id="s").background
        assert app.subject.memory.search("preferences")["results"]


def test_recent_selection_can_fill_its_own_slots_when_match_quota_is_full(tmp_path):
    with open_app(tmp_path) as app:
        for i in range(6):
            app.remember(f"Orchard {i}", reference_id=str(i), session_id="s")
        result = app.recall("Orchard", session_id="s", match_limit=1, recent_limit=3)
        assert result.selected_ids == ("5", "4", "3")
        assert result.evaluate({"3", "4", "5"}).retrieval_recall == 1
