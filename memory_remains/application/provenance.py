"""Bridge externally owned identifiers to the core's session-scoped Forget selectors."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from tempfile import TemporaryDirectory

from memory_remains.consolidation.forget import (
    MemoryForgetReport,
    forget_memory_entries,
    hash_memory_content,
    has_session_context,
    scrub_memory_content,
)
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.recall import resolve_recall_origins
from memory_remains.consolidation.store import memory_workspace_lock
from memory_remains.privacy import in_private_session
from memory_remains.workspace import (
    workspace_index_lock,
    validate_daily_memory_path,
    check_writable_memory_file,
    list_memory_files,
)

from .native_core import NativeWorkspace
from .records import SearchCapabilityError, _references, _validate_string
from .retrieval import Authorization


@dataclass(frozen=True)
class ForgetResult:
    """IDs only. Preserved lists the unaffected contributors to retired mixed derivatives."""

    dry_run: bool
    deleted: tuple[str, ...]
    mixed: tuple[str, ...]
    preserved: tuple[str, ...]
    preferences: tuple[str, ...]
    host_cleanup: tuple[str, ...]
    core: MemoryForgetReport | None


def _selector(ref):
    # Host identifiers may contain quotes, path separators and Markdown.
    return "application-" + hash_memory_content(ref)


def publish_daily(app, reference_id, resolver, date):
    """Make one authorized record an independently readable core note."""
    row = app.records.get(reference_id)
    if row is None or resolver is None or not Authorization(resolver).filter([row], embedding=True):
        raise PermissionError("current authorization of the record and its sources is required")
    memory = app.subject.memory
    if not row.text.isprintable() or has_session_context(row.text, 0) or "<!--" in row.text:
        raise ValueError("daily publication requires a plain single line without session markers")
    root = memory.workspace.root
    with workspace_index_lock(root), memory_workspace_lock(root):
        if row != app.records.get(reference_id):
            raise ValueError("record changed before publication")
        curator = memory.curator()
        day = curator.today() if date is None else date
        relative = f"memory/{day}.md"
        validate_daily_memory_path(relative)
        if isinstance(memory.workspace, NativeWorkspace):
            memory.workspace.restore(relative)
        check_writable_memory_file(root, relative)
        path = root / relative
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        marker = _selector(reference_id)
        line = f"- Session ID: {marker}; {row.text}"
        prefix = before + ("\n" if before and not before.endswith("\n") else "")
        probe = scrub_memory_content(
            content=prefix + line + "\n",
            entry_keys=set(),
            session_ids={marker},
            corpus_snippets=set(),
            agent_id=memory.config.agent_id,
        )
        if line in probe.content or probe.removed_entries < 1:
            raise ValueError("Markdown context prevents a safe future cascade")
        result = curator.append_daily_note(line, date=day)
        if result.after_write_error:
            raise RuntimeError(result.after_write_error)
        return result


def _clean_core(memory, ids, dry_run):
    native = isinstance(memory.workspace, NativeWorkspace)
    if native:
        memory.workspace.restore()
    # The durable deletion fence lives with the external records. Use the configured
    # origins ledger for promoted claims. A file-only host has no independent ledger.
    with TemporaryDirectory() as temp:
        origins = resolve_recall_origins(memory.config, memory.store)
        report = forget_memory_entries(
            config=memory.config,
            agent_id=memory.config.agent_id,
            origins=origins or MemoryEntryOriginLedger(lambda _: f"{temp}/origins.sqlite"),
            session_ids=[_selector(ref) for ref in ids],
            store=None if native else memory.store,
            dry_run=dry_run,
        )
        if not dry_run:
            markers = {_selector(ref).encode() for ref in ids}
            for path in list_memory_files(memory.workspace.root):
                body = path.read_bytes()
                if any(marker in body for marker in markers):
                    raise RuntimeError(
                        "A protected Markdown block still contains tracked references"
                    )
        return report


def forget(app, reference_id, cascade, dry_run):
    if cascade is True:
        return forget_many(app, [reference_id], dry_run)
    if cascade is not False or in_private_session() or type(dry_run) is not bool:
        raise ValueError("forget requires an administrative context and boolean options")
    records = app.records
    if dry_run:
        # Administrative eviction also removes rows hidden from conversational recall.
        _validate_string(reference_id, "reference_id")
        present = records._backend.get(reference_id) is not None
    else:
        present = records.remove(reference_id)
    return ForgetResult(
        dry_run, (reference_id,) if present else (), (), (), (), (reference_id,), None
    )


def forget_many(app, reference_ids, dry_run):
    """Plan all descendants together and scrub each tracked workspace only once."""
    if in_private_session() or type(dry_run) is not bool:
        raise ValueError("forget requires an administrative context and boolean options")
    roots = _references(reference_ids)
    if not roots:
        return ForgetResult(dry_run, (), (), (), (), (), None)
    memory = app.subject.memory
    root = memory.workspace.root
    with workspace_index_lock(root), memory_workspace_lock(root):
        backend = app.records._backend
        if len(roots) == 1:
            # Preserve the original SearchBackend protocol and report on evicted descendants.
            cascade = partial(backend.cascade, roots[0])
            links = cascade(True)
            removed = tuple(
                sorted(ref for ref in links if ref != roots[0] or backend.get(ref) is not None)
            )
        elif (batch := getattr(backend, "cascade_many", None)) is not None:
            cascade = partial(batch, roots)
            links, present = cascade(True)
            removed = tuple(sorted(present))
        else:
            raise SearchCapabilityError("Backend does not support batch retirement")
        kept = tuple(sorted({p for parents in links.values() for p in parents if p not in links}))
        mixed = tuple(
            sorted(ref for ref, parents in links.items() if any(p not in links for p in parents))
        )
        preferences = app.preferences.purge_sources(tuple(links), dry_run=dry_run)
        core = _clean_core(memory, links, dry_run)
        if not dry_run:
            # Keep lineage until file cleanup and index publication both succeed. A failure
            # can be retried from the same root even after some files have been cleaned.
            memory.store.reindex(memory.workspace)
            cascade(False)
        return ForgetResult(dry_run, removed, mixed, kept, preferences, tuple(roots), core)
