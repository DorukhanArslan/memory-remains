"""Preserve the first committed setup and never unlink a replaced Doctor input."""
import os
from pathlib import Path
from threading import Event, Thread

import pytest

from memory_remains import atomic_publication
from memory_remains.bootstrap import lifecycle as setup

BOOTSTRAP = "BOOTSTRAP.md"
TEMPLATES = {BOOTSTRAP: "Standard ritual.\n"}
LEGACY = ("openclaw-workspace-state.json", ".openclaw/workspace-state.json")
OLD = b'{"bootstrapSeededAt":"2026-01-01T01:01:01.111Z"}'
NEW = b'{"setupCompletedAt":"2026-02-02T02:02:02.222Z"}'


def _start(root, kind):
    if kind in ("missing", "configured"):
        setup.initialize_agent_workspace(root, templates=TEMPLATES, now_ms=500)
    if kind == "missing":
        (root / BOOTSTRAP).unlink()
    if kind in ("configured", "fresh"):
        (root / "memory").mkdir()


@pytest.mark.parametrize("point", ["publish", "replace"])
@pytest.mark.parametrize("kind", ["pending", "missing", "configured", "fresh"])
def test_recursive_initializer_cannot_erase_a_completed_milestone(tmp_path, monkeypatch, point, kind):
    _start(tmp_path, kind)
    alias = tmp_path.parent / (tmp_path.name + "-alias")
    alias.symlink_to(tmp_path, target_is_directory=True)
    publish, replace = setup._write_state, os.replace
    invoked = False
    accepted = []

    def attempt():
        nonlocal invoked
        if invoked:
            return
        invoked = True
        if kind == "pending":
            (tmp_path / "memory").mkdir()
        try:
            winner = setup.initialize_agent_workspace(alias, templates=TEMPLATES, now_ms=2000)
        except setup.WorkspaceBootstrapSeedConflictError:
            return
        accepted.append(winner.state)

    def enter(*args, **kwargs):
        if point == "publish":
            attempt()
        return publish(*args, **kwargs)

    def commit(source, target, *args, **kwargs):
        if point == "replace" and Path(target).name == "workspace-state.json":
            attempt()
        return replace(source, target, *args, **kwargs)

    monkeypatch.setattr(setup, "_write_state", enter)
    monkeypatch.setattr(os, "replace", commit)
    first = setup.initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=1000)
    assert invoked
    assert setup.read_workspace_setup_state(tmp_path) == first.state
    if accepted:
        assert first.state == accepted[0]
    retry = setup.initialize_agent_workspace(alias, templates=TEMPLATES, now_ms=3000)
    assert retry.state.setup_completed
    assert retry.state.bootstrap_seeded_at == first.state.bootstrap_seeded_at
    if first.state.setup_completed:
        assert retry.state == first.state


@pytest.mark.parametrize("kind", ["missing", "configured", "fresh"])
def test_waiting_writer_reads_the_committed_setup_before_publish(tmp_path, monkeypatch, kind):
    _start(tmp_path, kind)
    alias = tmp_path.parent / (tmp_path.name + "-alias")
    alias.symlink_to(tmp_path, target_is_directory=True)
    writing, entered, completed = Event(), Event(), Event()
    publish = setup._write_state
    results, failures = [], []

    def observe(root, *args, **kwargs):
        if root == tmp_path:
            writing.set()
            assert entered.wait(5)
            assert not completed.wait(0.2), "the follower overtook the setup writer"
        return publish(root, *args, **kwargs)

    def follow():
        try:
            assert writing.wait(5)
            entered.set()
            results.append(setup.initialize_agent_workspace(alias, templates=TEMPLATES, now_ms=2000))
        except BaseException as error:
            failures.append(error)
        finally:
            completed.set()

    monkeypatch.setattr(setup, "_write_state", observe)
    follower = Thread(target=follow, daemon=True)
    follower.start()
    try:
        first = setup.initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=1000)
    finally:
        follower.join(10)
    assert completed.is_set() and not failures
    assert first.state.setup_completed_at == "1970-01-01T00:00:01.000Z"
    assert results[0].state == setup.read_workspace_setup_state(tmp_path) == first.state


def _legacy(root, name):
    source = root / name
    source.parent.mkdir(exist_ok=True)
    source.write_bytes(OLD)
    return source


@pytest.mark.parametrize("name", LEGACY)
@pytest.mark.parametrize("change", ["edit", "replace", "identical", "new-winner", "competing-claim"])
def test_migration_preserves_both_sides_of_a_last_moment_change(tmp_path, monkeypatch, name, change):
    source = _legacy(tmp_path, name)
    claim = Path(str(source) + ".doctor-importing")
    unlink = os.unlink
    move = atomic_publication._rename_no_replace
    injected = False

    def intervene():
        nonlocal injected
        injected = True
        if change == "edit":
            source.write_bytes(NEW)
        elif change in ("replace", "identical"):
            replacement = tmp_path / "replacement"
            replacement.write_bytes(NEW if change == "replace" else OLD)
            replacement.replace(source)
        elif change == "competing-claim":
            claim.write_bytes(NEW)

    def detach(fd, original, target, *args, **kwargs):
        if original != source.name or target != claim.name:
            return move(fd, original, target, *args, **kwargs)
        intervene()
        move(fd, original, target, *args, **kwargs)
        if change == "new-winner":
            source.write_bytes(NEW)

    def late_unlink(path, *args, **kwargs):
        if Path(path) == source:
            intervene()
            if change == "new-winner":
                source.write_bytes(NEW)
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", late_unlink)
    monkeypatch.setattr(atomic_publication, "_rename_no_replace", detach)
    with pytest.raises(setup.WorkspaceStateMigrationError):
        setup.migrate_legacy_workspace_state(tmp_path)
    assert injected
    assert source.read_bytes() == (OLD if change in ("identical", "competing-claim") else NEW)
    if change == "new-winner":
        assert claim.read_bytes() == OLD
    elif change == "competing-claim":
        assert claim.read_bytes() == NEW
    else:
        assert not claim.exists()
    assert not setup.read_stored_workspace_setup_state(tmp_path).has_marker


@pytest.mark.parametrize("name", LEGACY)
def test_migration_retains_a_new_source_during_final_archive_publication(tmp_path, monkeypatch, name):
    source = _legacy(tmp_path, name)
    move = atomic_publication._rename_no_replace
    injected = False

    def publish(fd, old, new, *args, **kwargs):
        nonlocal injected
        if old == source.name + ".doctor-importing" and ".migrated." in new:
            injected = True
            source.write_bytes(NEW)
        return move(fd, old, new, *args, **kwargs)

    monkeypatch.setattr(atomic_publication, "_rename_no_replace", publish)
    result = setup.migrate_legacy_workspace_state(tmp_path)
    assert injected and source.read_bytes() == NEW
    (archive,) = map(Path, result.archives)
    assert archive.read_bytes() == OLD and archive.stat().st_mode & 0o777 == 0o600
    with pytest.raises(setup.WorkspaceStateMigrationRequiredError):
        setup.read_workspace_setup_state(tmp_path)
    retry = setup.migrate_legacy_workspace_state(tmp_path)
    assert retry.imported is None
    assert Path(retry.archives[0]).read_bytes() == NEW


@pytest.mark.parametrize("existing", [False, True])
def test_migration_archives_all_inputs_and_respects_existing_setup(tmp_path, existing):
    if existing:
        expected = setup.initialize_agent_workspace(tmp_path, seed_bootstrap=False, now_ms=500).state
    else:
        expected = setup.parse_legacy_workspace_setup(OLD.decode())
    first, second = (_legacy(tmp_path, name) for name in LEGACY)
    second.write_bytes(NEW)
    result = setup.migrate_legacy_workspace_state(tmp_path)
    assert [Path(item).read_bytes() for item in result.archives] == [OLD, NEW]
    assert all(Path(item).stat().st_mode & 0o777 == 0o600 for item in result.archives)
    assert not first.exists() and not second.exists()
    assert result.state == setup.read_workspace_setup_state(tmp_path) == expected
    assert result.imported == (None if existing else str(first))
    assert setup.migrate_legacy_workspace_state(tmp_path).archives == ()


@pytest.mark.parametrize("failure", ["publish", "parse", "claim"])
def test_migration_failure_leaves_both_inputs_available(tmp_path, monkeypatch, failure):
    first, second = (_legacy(tmp_path, name) for name in LEGACY)
    if failure == "publish":
        def deny(*args, **kwargs):
            raise PermissionError("state denied")
        monkeypatch.setattr(setup, "_write_state", deny)
    if failure == "parse":
        second.write_bytes(b"\xff")
    if failure == "claim":
        Path(str(second) + ".doctor-importing").write_bytes(NEW)
    with pytest.raises((PermissionError, setup.WorkspaceStateMigrationError)):
        setup.migrate_legacy_workspace_state(tmp_path)
    assert first.read_bytes() == OLD
    assert second.read_bytes() == (b"\xff" if failure == "parse" else OLD)
    assert not setup.read_stored_workspace_setup_state(tmp_path).has_marker


@pytest.mark.parametrize("name", LEGACY)
@pytest.mark.parametrize("occupied", [False, True])
@pytest.mark.parametrize("stage", ["resolve", "lock", "read"])
def test_migration_alias_cannot_send_claimed_state_to_another_workspace(
    tmp_path, monkeypatch, name, occupied, stage
):
    root, alias, other = (tmp_path / key for key in ("workspace", "alias", "other"))
    root.mkdir()
    other.mkdir()
    alias.symlink_to(root, target_is_directory=True)
    if occupied:
        setup.initialize_agent_workspace(other, seed_bootstrap=False, now_ms=1000)
    source = _legacy(root, name)
    before = setup.read_stored_workspace_setup_state(other)
    resolve = setup.legacy_workspace_state_paths
    writer = getattr(setup, "_setup_writer", None)
    read = setup._read_legacy_source
    moved = False

    def switch(phase):
        nonlocal moved
        if stage == phase and not moved:
            moved = True
            alias.unlink()
            alias.symlink_to(other, target_is_directory=True)

    def paths(*args, **kwargs):
        result = resolve(*args, **kwargs)
        switch("resolve")
        return result

    def admission(*args, **kwargs):
        switch("lock")
        return writer(*args, **kwargs)

    def first_read(*args, **kwargs):
        data = read(*args, **kwargs)
        switch("read")
        return data

    monkeypatch.setattr(setup, "legacy_workspace_state_paths", paths)
    monkeypatch.setattr(setup, "_setup_writer", admission, raising=False)
    monkeypatch.setattr(setup, "_read_legacy_source", first_read)
    result = setup.migrate_legacy_workspace_state(alias)
    assert moved and setup.read_stored_workspace_setup_state(other) == before
    assert setup.read_stored_workspace_setup_state(root) == setup.parse_legacy_workspace_setup(OLD.decode())
    assert not source.exists() and Path(result.archives[0]).read_bytes() == OLD


def test_empty_migration_and_read_only_queries_leave_no_artifacts(tmp_path):
    for root in (tmp_path, tmp_path / "unused"):
        assert setup.migrate_legacy_workspace_state(root).sources == ()
        assert not setup.read_workspace_setup_state(root).has_marker
    assert not list(tmp_path.iterdir())
