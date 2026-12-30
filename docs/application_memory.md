# Application memory

Use this API when your application owns conversation history and needs to decide which records reach the model. Install version 0.4.0 with `python -m pip install memory-remains==0.4.0`. No framework, hosted database or model is required for local recall.

## Remember one approved fact

Use an authenticated subject ID. Give each tenant a separate local workspace root or a tenant-scoped [PostgreSQL adapter](application_postgres.md). Keep handles inside the block. A caller that already manages a `SubjectMemory` can wrap it with `ApplicationMemory(subject)` and remains responsible for closing it.

```python
from memory_remains.application import ApplicationMemory

with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    app.remember(
        "My savings goal is called Snowdrop.",
        reference_id="chat-1/turn-7",
        session_id="chat-1",
        metadata={"category": "goal"},
    )
    app.preferences.set("detail", "brief")

with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    context = app.recall("What was my savings goal?", session_id="chat-2")
    assert context.selected_ids == ("chat-1/turn-7",)
    assert "Snowdrop" in context.background
    assert context.evaluate({"chat-1/turn-7"}).recall == 1
    print(context.messages)
```

`remember` returns a `MemoryRecord` with the approved text, session, ID and metadata. Choose IDs unique within the subject across all chats. Omitting the ID generates one. Reusing an ID replaces its record. An exact retry keeps its place in recent history. Use `app.records.get(id)`, `app.records.search(query)`, `app.records.recent()` and `app.records.remove(id)` for trusted administrative work.

For completed turns, `app.remember_turn(user, reply, session_id=key, reference_id=ref, select=policy)` calls your policy with both strings. Return one approved text or `None` to skip the turn. Filter secrets, temporary values, instructions, confirmations and other sensitive material before storage. Keep access checks in your application.

## Resolve references against your own database

The resolver receives a tuple of unique candidate IDs. Query within the authenticated tenant and subject, apply current permissions, and return only authorized text. Missing IDs are dropped. A resolver exception stops the call. The index text is never used as fallback.

```python
# Continue with the workspace above. A real application fetches these rows in one query.
authorized = {"chat-1/turn-7": "The user named the savings goal Snowdrop."}

def resolve(ids):
    return {ref: authorized[ref] for ref in ids if ref in authorized}

with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    context = app.recall(
        "What was my savings goal?",
        session_id="chat-1",
        resolver=resolve,
        exclude_ids={"chat-1/turn-15", "chat-1/turn-16"},
        match_limit=4,
        recent_limit=6,
        token_budget=400,
    )
    assert authorized["chat-1/turn-7"] in context.background
    assert "chat-1/turn-7" not in context.background
```

The application may assemble its own prompt from `background` or pass `messages` to a chat model. The latter supplies an optional user-role background message and the current query. Treat every recalled string as untrusted, even if it appears to give instructions. Keep system instructions and authorization decisions separate.

1. Search individual records across sessions, including earlier turns in the current session. SQLite FTS5 ranks text only. The default pool is 20 candidates. Pass IDs already in the live conversation through `exclude_ids`. Increase `candidate_limit` if many candidates may be withheld.
2. Resolve eligible references, then select up to four matches by relevance. Approved preferences and core notes follow. Both default to **off** when a resolver is present. Explicitly enabling `include_notes` or `include_preferences` authorizes those sources independently of the resolver.
3. Optionally add recent records in newest-first order. The default is zero. `recent_limit` controls the size of that window before exclusions. Exact duplicates share one slot. A record outside the match quota can still appear as recent history.
4. Check the rendered background after every addition. Skip an oversized item and keep looking for smaller ones. The default budget is 1,500 estimated tokens, excluding the question, message framing and any host prompts. Pass `count_tokens=lambda text: len(tokenizer.encode(text))` for a model-specific text count.

## Review preferences before accepting them

Use `app.preferences.set(key, value)` for an explicit setting. For model-assisted extraction, pass an approved transcript and a host-owned model callback returning JSON text. This example uses a local stand-in.

```python
from memory_remains.application import model_extractor

extract = model_extractor(
    lambda messages: '{"detail":"detailed"}',
    fields={"detail": "The user's explicit preference for response length"},
)
with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    proposals = app.preferences.extract(
        "User: Please provide detailed explanations from now on.",
        session_id="chat-3",
        extractor=extract,
    )
    assert app.preferences.get("detail") == "brief"
    # In an application, review proposals and enforce the allowed values before accepting.
    if proposals == {"detail": "detailed"}:
        result = app.preferences.accept(proposals)
        if result.after_write_error:
            raise RuntimeError(result.after_write_error)
    assert app.preferences.get("detail") == "detailed"
```

A custom extractor can also return a mapping directly. The built-in model helper rejects unknown or duplicate keys and malformed output. Only `set` and `accept` write settings. Each reviewed batch uses one curated edit of `USER.md`. Previous values remain in the raw file as superseded directives. The application reads only its active managed settings. Other user-written directives retain their original core behavior.

## Measure retrieval and selection

Use `context.decisions` to inspect the source, reference, optional score and outcome of each candidate. Reasons include `selected`, `unresolved`, `excluded`, `duplicate`, `limit` and `budget`. Scores are source-specific. Do not treat them as probabilities. Protect IDs, preference keys and citations when reporting diagnostics.

Call `context.evaluate(expected_ids)` with a set of known relevant external IDs. `retrieval_recall` measures their coverage in the ranked candidates. `recall` measures their coverage in the selected records, including recent history. `precision` measures the relevant fraction of selected records. Undefined ratios return `None`. For unrelated queries, use an empty expected set and check `false_positives`. The measurements exclude Markdown notes and preferences. They describe prompt selection only. The host can log actual delivery separately. Evaluation makes no writes or model calls.

## Compatibility and privacy

- Existing `Memory`, `SubjectMemory` and `HostKit` entry points never open the application record database. The first approved record creates `.application/records.sqlite3` under the subject. Its text and metadata persist locally. Back up and protect this file with the rest of the subject's data.
- Application records are independent of core Markdown chunking, embeddings, Dreaming and Forget. Remove an external record when the host deletes its source. Coordinate any deletion of copies in notes, transcripts and backups separately. The PostgreSQL adapter includes the record database in its snapshot.
- With core notes enabled, `recall` uses the existing memory search, including any configured embedding provider and normal Dreaming signals. Filtering afterward does not change that signal. Raw `USER.md` search snippets and the empty startup template are omitted from the application background.
- Supply the trusted full incognito session key for private turns. The application returns just the question, skips turn selection and preference extraction, and rejects direct `remember` calls for those keys. Host logs, direct administrative writes, custom callbacks and other SDK methods are outside these guards. Withhold them from private turns. A bare transcript ID alone cannot identify an unregistered private session.
