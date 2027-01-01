# Private sessions

Choose privacy in the authenticated host, before handing any turn to memory. A model
must never choose the privacy flag, subject or session ID.

```python
with app.session(session_id="chat-3", private=True) as session:
    context = session.recall("What do you remember?")
    assert context.background == ""
    assert session.preferences.extract("Call me Alex", extractor=extract) == {}
    result = session.record_session_summary(transcript=transcript, summary_llm=summarize)
    assert not result.wrote
```

The bound methods supply the session ID. A private recall preserves the current
question for the caller. It omits stored context, token counting, resolution,
embedding and Dreaming. Explicit `remember` raises `ValueError`, as it did for
incognito keys in 0.4.0. `remember_turn` skips selection and returns `None`.
Preference reads are empty and edits are skipped. Neither summary variant runs
redactors, a trace sink or the model. Both return the existing `silent` skip
reason with empty path and text fields. The host still owns the decision to
send a question to its own chat model.

An OpenClaw incognito key (including a short key such as
`dashboard:incognito-example`), a known private catalog entry or a trusted
private flag vetoes admission. Passing `private=False` cannot override that
veto. The session context protects calls on the enclosing application in the
same execution context. A nested ordinary session cannot downgrade it.
Independent asynchronous tasks keep separate context. Newly created asyncio
tasks inherit the veto. When using a thread pool, use the bound handle and
finish work before closing the session. Bare calls submitted to a new host
thread or process need the host to propagate the flag explicitly.

## Lower-level calls and upgrade from 0.4.0

- Direct `SubjectMemory.record_session_summary`,
  `async_record_session_summary`, `prepare_live_turn` and `stream_live_turn`
  accept `incognito=True`. Preference extraction also accepts that flag.
  Private live streams stop before delivering events to a model or trace sink.
  Summary admission is checked again after a model response so a revocation
  during an await can stop publication.
- For compatibility, legacy direct core searches, `HostKit` and live preparation
  with an incognito key can still read local keyword results without recording
  recall evidence. Searches with an embedding provider or supplements return
  no results. Use the application session when all recall must be disabled.
- The SDK checks privacy before queue submission. This does not erase work
  submitted by ordinary sessions or data written by older SDK versions.
  Review existing daily summaries when upgrading.
- Sessionless administration, raw workspace files, host-owned databases,
  backups, provider retention and host logging stay under the caller's
  control. A scope is a control for SDK calls, not a sandbox for arbitrary
  file access or a permanent registration of the session ID. Reapply host
  policy on every request.
