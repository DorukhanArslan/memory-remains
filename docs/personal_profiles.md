# Select a personal USER.md for one private turn

Use a separate workspace for each person by default. If authenticated users intentionally share an agent workspace, a private turn can add one person's instructions after the shared USER.md. Other workspace files remain shared. The overlay is optional and creates no profile, catalog or search index.

## Bind the authenticated identity

The host must authenticate the human, confirm a private conversation, authorize access to the agent workspace and select the profile. Keep this selection outside model inputs, display names, tool arguments and unverified session metadata. A trusted host that already prepares a live identity catalog can use the following adapter.

```python
from memory_remains.bootstrap import PersonalUserProfile, build_workspace_context


def private_prompt(agent_workspace, authenticated_session, open_catalog):
    profile = PersonalUserProfile(
        profile_id=authenticated_session.authorized_profile_id,
        open_catalog=open_catalog,
    )
    context = build_workspace_context(
        agent_workspace,
        session_kind="direct",
        personal_user=profile,
    )
    return context.prompt_text
```

Supply a zero-argument context manager factory bound to the authenticated session and workspace. Its entry prepares the catalog and its exit releases it. Two methods on the opened catalog implement the host authority.

| Method | Required behavior |
| --- | --- |
| `has_multiple_session_sharing_identities()` | Return a Boolean that reflects the current sharing configuration. Return false if the host can no longer authorize a private turn. |
| `resolve_profile_id(profile_id)` | Resolve the selected human to the current authorized canonical ID. Return `None` for an unknown, retired or unauthorized selection. Check current membership on every call. |

A stale snapshot cannot establish current authority. Use a live catalog or a host lock that prevents changes during use. Reauthorize immediately before sending if the host allows ownership changes while assembling a request. Never reuse a rendered prompt across users. Profile content and paths can appear in the returned context, so keep it out of shared logs.

## Read and fallback rules

When the selected profile reaches the final prompt, the project context explains its scope once, before the file bodies. The selected person's preferences take precedence over conflicting shared preferences. Higher-priority instructions still apply. A filename alone cannot activate this guidance. If the profile is omitted, the guidance is omitted too.

The SDK accepts an ASCII letter or digit followed by up to 127 ASCII letters, digits, underscores or hyphens. It reads only `users/<canonical-id>/USER.md` inside the given canonical workspace. The default context, noninteractive turns, group and channel conversations, jobs, subagents, lightweight contexts and suppressed injections perform no personal lookup. The host must opt in separately on each eligible main or direct turn.

The guarded reader keeps the directories and file open, refuses aliases and hard links, bounds the read at 2 MiB and verifies identity again. It omits an unavailable or changed overlay. This includes hosts without descriptor-relative filesystem support. The personal file must fit entirely within the remaining budget and the 4,000 UTF-16 unit USER limit. The shared file retains its existing budget and filtering rules.

`load_personal_user_bootstrap_file` is the low-level reader for callers that enforce their own session, project, provenance and budget policies. Prefer the context builder for a prompt. Neither interface grants permission to read a transcript, to write a profile or to activate personal search.

## Distinguish profile names from retained writes

The profile reader and `normalize_memory_artifact_relative_path` require the exact filename `USER.md`. A filename ending in a line feed names a separate file. Never trim that character to select a profile.

The SDK has historically recorded writes to `users/<id>/USER.md` followed by one line feed. Its write observer and provenance store keep tracking that exact path so the file retains its own trust record and remains visible in Forget’s list of retained writes. The pinned OpenClaw observer omits that path. This compatibility behavior grants no profile access and performs no migration or automatic cleanup.
