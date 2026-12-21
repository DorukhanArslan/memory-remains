"""A live curator must not block recovery inspecting a pending publication."""


import pytest

from memory_remains.bootstrap import lifecycle as setup
from memory_remains.curation import _curation_workspace_lock
from memory_remains.project_name import workspace_state_dir

fcntl = pytest.importorskip("fcntl")


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("operation", ["initialize", "migrate", "curate"])
def test_admission_is_independent_across_writer_roles(tmp_path, monkeypatch, legacy, alias, operation):
    root = tmp_path / "workspace"
    root.mkdir()
    if legacy:
        (root / ".memory-core").mkdir()
    selected = workspace_state_dir(root)
    path = root
    if alias:
        path = tmp_path / "alias"
        path.symlink_to(root, target_is_directory=True)
    # Fail immediately on a conflicting descriptor. An unbounded call would
    # strand the test runner waiting for its own outer lock.
    lock = fcntl.flock
    monkeypatch.setattr(fcntl, "flock", lambda fd, flags: lock(fd, flags | fcntl.LOCK_NB))
    if operation == "curate":
        with setup._setup_writer(path):
            with _curation_workspace_lock(root):
                assert root.is_dir()
    else:
        with _curation_workspace_lock(root):
            if operation == "initialize":
                setup.initialize_agent_workspace(path, now_ms=1000)
                assert setup.read_workspace_setup_state(root).has_marker
            else:
                old = root / "openclaw-workspace-state.json"
                old.write_text('{"bootstrapSeededAt":"2026-01-01T00:00:00.000Z"}')
                result = setup.migrate_legacy_workspace_state(path)
                assert len(result.archives) == 1
                assert setup.read_workspace_setup_state(root).bootstrap_seeded_at == "2026-01-01T00:00:00.000Z"
    assert workspace_state_dir(root) == selected


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("moment", ["admission", "publish"])
def test_detached_setup_lock_cannot_publish_into_replacement(tmp_path, monkeypatch, legacy, moment):
    root = tmp_path / "workspace"
    root.mkdir()
    state = root / ".memory-core" if legacy else workspace_state_dir(root)
    state.mkdir()
    first = tmp_path / "first"
    replacement = b'{"version":1,"setupCompletedAt":"winner"}\n'
    lock, write = fcntl.flock, setup._write_state

    def swap():
        state.rename(first)
        state.mkdir()
        (state / "workspace-state.json").write_bytes(replacement)

    def admitted(fd, flags):
        lock(fd, flags)
        if moment == "admission" and not first.exists():
            swap()

    def publish(*args, **kwargs):
        if moment == "publish":
            swap()
        return write(*args, **kwargs)

    monkeypatch.setattr(fcntl, "flock", admitted)
    monkeypatch.setattr(setup, "_write_state", publish)
    with pytest.raises(setup.WorkspaceBootstrapSeedConflictError):
        setup.initialize_agent_workspace(root, now_ms=2000)
    assert (state / "workspace-state.json").read_bytes() == replacement
    assert not (first / "workspace-state.json").exists()
