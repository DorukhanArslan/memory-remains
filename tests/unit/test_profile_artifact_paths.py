"""Profile names must match exactly while writes retain their existing ledger identities."""

from contextlib import nullcontext

import pytest

from memory_remains.bootstrap.personal import PersonalUserProfile, load_personal_user_bootstrap_file
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifact_provenance import (
    MemoryArtifactProvenanceStore,
    normalize_memory_artifact_relative_path,
)
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.index.preparation import classify_memory_path
from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver

PROFILE = "users/reader/USER.md"
LEGACY = PROFILE + "\n"


@pytest.mark.parametrize("suffix", ["", "\n", "\n\n", "\r", "\r\n", "\t", " ", "\u2028", "\u2029"])
@pytest.mark.parametrize("separator", ["/", "\\"])
def test_profile_artifact_requires_the_exact_leaf(separator, suffix):
    raw = PROFILE.replace("/", separator) + suffix
    assert normalize_memory_artifact_relative_path(raw) == (None if suffix else PROFILE)
    assert classify_memory_path(PROFILE + suffix)["originClass"] == ("untrusted" if suffix else "agent")


def test_profile_artifact_length_limit_applies_before_the_filename():
    longest = "users/" + "a" * 128 + "/USER.md"
    assert normalize_memory_artifact_relative_path(longest) == longest
    assert normalize_memory_artifact_relative_path(longest + "\n") is None
    assert normalize_memory_artifact_relative_path(longest.replace("users/", "users/X")) is None


class _Catalog:
    def has_multiple_session_sharing_identities(self):
        return True

    def resolve_profile_id(self, profile):
        return profile if profile == "reader" else None


def test_profile_reader_and_retained_writes_keep_distinct_addresses(tmp_path):
    root = tmp_path / "workspace"
    (root / PROFILE).parent.mkdir(parents=True)
    store = MemoryArtifactProvenanceStore(tmp_path / "trust.sqlite")
    observer = MemoryWriteProvenanceObserver(
        store=store, workspace_dir=root, mutation_root=root,
        resolve_origin_class=lambda: "untrusted", session_id="violet", now=lambda: 1000,
    )
    profile = PersonalUserProfile("reader", lambda: nullcontext(_Catalog()))

    def publish(path, text):
        observer.write(
            absolute_path=root / path, content_before="", content_after=text,
            commit=lambda: (root / path).write_text(text, encoding="utf-8"),
        )

    publish(LEGACY, "Separate file")
    assert load_personal_user_bootstrap_file(root, profile) is None
    publish(PROFILE, "Private preferences")
    assert load_personal_user_bootstrap_file(root, profile).content == "Private preferences"
    assert observer.classifies(root / LEGACY) and observer.classifies(root / PROFILE)
    assert not observer.classifies(root / (LEGACY + "\n"))

    reopened = MemoryArtifactProvenanceStore(store.path)
    saved = dict(reopened.list(root))
    assert set(saved) == {PROFILE, LEGACY}
    assert saved[LEGACY].origin_class == "untrusted"
    assert saved[LEGACY].file_hash != saved[PROFILE].file_hash
    assert reopened.read(workspace_dir=root, relative_path=LEGACY) == saved[LEGACY]
    report = forget_memory_entries(
        config=MemoryConfig(root), agent_id="main", session_ids=["violet"],
        origins=MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite"),
        artifact_provenance=reopened, now_ms=1_800_000_000_000, dry_run=True,
    )
    assert {row["relativePath"] for row in report.curated_writes} == {PROFILE, LEGACY}
    assert (root / LEGACY).read_text(encoding="utf-8") == "Separate file"
    (root / LEGACY).unlink()
    observer.clear_after_delete(root / LEGACY, "Private preferences")
    assert dict(reopened.list(root)) == saved
    observer.clear_after_delete(root / LEGACY, "Separate file")
    assert dict(reopened.list(root)) == {PROFILE: saved[PROFILE]}
    assert (root / PROFILE).read_text(encoding="utf-8") == "Private preferences"
