"""A request with no persistent scope must leave no retrievable archive."""

from memory_remains.application import ApplicationMemory, MemoryRecord


def test_anonymous_archive_removed_on_exit():
    with ApplicationMemory.temporary() as app:
        root = app.subject.memory.workspace.root
        rows = [MemoryRecord("a", "Fennel stew", "s")]
        assert app.recall_authorized("stew", records=rows, session_id="query") == tuple(rows)
        assert root.exists()
    assert not root.exists()
    with ApplicationMemory.temporary() as app:
        assert not app.records.recent()
