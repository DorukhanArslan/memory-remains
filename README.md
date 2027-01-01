<h1 align="center">
  <a href="https://github.com/DorukhanArslan/memory-remains#gh-dark-mode-only"><picture>
    <source srcset="docs/banner-dark.svg">
    <img alt="memory-remains — Local agent memory" src="https://raw.githubusercontent.com/DorukhanArslan/memory-remains/main/docs/banner-dark.svg">
  </picture></a>
  <a href="https://github.com/DorukhanArslan/memory-remains#gh-light-mode-only" aria-label="memory-remains — Local agent memory"><picture>
    <source srcset="docs/banner.svg">
    <img alt="">
  </picture></a>
</h1>

<p align="center">
  <em>Models&nbsp;come&nbsp;and&nbsp;go. <strong>The&nbsp;memory&nbsp;remains.</strong></em>
</p>

<p align="center">
  <a href="https://github.com/DorukhanArslan/memory-remains/actions/workflows/offline.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/DorukhanArslan/memory-remains/offline.yml?branch=main&amp;label=CI&amp;style=flat-square"></a>
  <a href="https://pypi.org/project/memory-remains/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/memory-remains?label=PyPI&amp;style=flat-square&amp;color=147D81"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square"></a>
  <a href="https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE"><img alt="Original SDK code, MIT license" src="https://img.shields.io/badge/SDK%20code-MIT-17834C?style=flat-square"></a>
</p>

**Give a Python app memory that survives a restart.** Save a preference in Markdown, find it with local SQLite search and see the exact lines behind the answer. Keyword search works without an API key, a model or a separate service.

[Python](#quickstart) · [OpenAI-compatible chat](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/openai_chat.py) · [LangGraph](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/langgraph_recall.py) · [FastAPI](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/fastapi_memory.py) · [Guides](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/README.md)

## Quickstart

Use Python 3.11 or later. Install the SDK with `python -m pip install memory-remains==0.4.0`. [Using 0.2.0 from PyPI?](#using-020-from-pypi)

Run this in an empty directory. The second block opens the same workspace, just as your app would on its next launch.

```python
from memory_remains import Memory

with Memory.from_workspace("agent-memory") as memory:
    write = memory.curator().upsert_user_directive("Use metric units.")
    if write.after_write_error:
        raise RuntimeError(write.after_write_error)

with Memory.from_workspace("agent-memory") as memory:
    for hit in memory.search("metric", max_results=3)["results"]:
        print(hit["snippet"])
```

```text
- Use metric units.

Source: USER.md#L3-L4
```

Open `agent-memory/USER.md` to see the original. Run the code again and the preference still appears once. For a real restart, try the [command-line example](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/local_memory.py) from the checkout.

```sh
python examples/local_memory.py remember "Use metric units."
python examples/local_memory.py recall metric
```

## Add memory to your app

With [application memory](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/application_memory.md), you can recall conversation records by ID, check access through your database, fit results into a prompt and measure what was selected. Version 0.4.0 also supports reviewed preferences and [optional PostgreSQL persistence](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/application_postgres.md).

This checkout adds [hybrid record search, private sessions and source-aware deletion](docs/application_memory.md) and [native PostgreSQL search](docs/native_postgres.md). To try these changes before release, install this checkout with `python -m pip install -e .` and run `python -m examples.sqlite_chatbot`. Read the [0.4.0 upgrade notes](docs/application_memory.md#upgrade-from-040) before sharing an existing workspace.

Copy one file into your project. Each example runs locally with the dependencies below. See the [integration guide](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/integrations/README.md) for commands and expected results.

| Your app | Copy | Where it fits |
| --- | --- | --- |
| Python | [local_memory.py](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/local_memory.py) | Save an explicit preference. Search before composing a reply. |
| OpenAI-compatible chat | [openai_chat.py](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/openai_chat.py) | Preview `build_messages(memory, question)` locally. Only `--live` needs `openai` and sends data to a provider. |
| LangGraph | [langgraph_recall.py](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/langgraph_recall.py) | Add a recall node before your model. Install the `langgraph` extra. |
| FastAPI | [fastapi_memory.py](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/fastapi_memory.py) | Mount `memory_router` with your authentication dependency. Install `fastapi` and `uvicorn`. |

**Keep users separate.** All sessions in one workspace share notes. Map each authenticated account to its own persistent directory on the server. Keep that directory out of source control. Treat retrieved text as untrusted reference material. Only send notes to a model when the user has authorized it.

### Using 0.2.0 from PyPI

Install with `python -m pip install memory-remains==0.2.0`. This version uses the original import and opens memory without a context manager.

```python
from memory_core import Memory

memory = Memory.from_workspace("agent-memory")
memory.curator().upsert_user_directive("Use metric units.")
for hit in memory.search("metric")["results"]:
    print(hit["snippet"])
```

When you upgrade, the old import still works. Keep your existing `.memory-core` directory in place. New workspaces use `.memory-remains`. [Upgrade notes](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#use-memory)

## Work with existing data

- **[Read live SQLite sessions](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/session_backfill.md#supply-live-transcripts-to-a-scheduled-sweep).** Bind your host’s `MemorySessionCatalog` to each authorized session. Scheduled Dreaming sweeps can read those transcripts directly without a JSONL export.
- **[Clean up imported history](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/session_backfill.md#maintain-historical-diary-blocks-and-grounded-evidence).** Use `maintain_session_backfill()` to preview changes across the workspace. Review the counts before applying diary cleanup or pruning claims supported only by historical evidence.
- **[Search Markdown outside the workspace](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/optional_search.md#index-a-sibling-directory).** Select files or directory patterns with `MemoryConfig.index_extra_paths`. Search can return cited snippets. Reading the full file with `memory_get` requires separate permission.

## Go further

- [Choose where to write](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#choose-where-to-write) for preferences, long-term facts and daily notes. [Read a citation](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#read-a-citation) or [preview a deletion](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#preview-a-session-deletion).
- [Combine keyword search and embeddings](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/feature_flags.md#hybrid-search) or [consolidate daily notes](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/usage.md#consolidate-notes).
- [Persist conversation history](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/host_kit.md#persist-a-conversation) with `HostSessionRunner`. If your app owns the transcript, use the [HostKit template](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/quickstart.py). See also [streaming](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/live_streaming.py) and [scheduled checks](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/heartbeat_scheduler.py).
- [Verify edits, deletion and user isolation](https://github.com/DorukhanArslan/memory-remains/blob/main/examples/portable_memory.py) across four processes. [Run the test suite](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/release.md) or [review the changes](https://github.com/DorukhanArslan/memory-remains/blob/main/CHANGELOG.md).

## Compatibility and license

This is an unofficial Python port of [OpenClaw’s memory system](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/concepts/memory.md#how-it-works). You can keep your own model and tool loop, edit your notes directly and rebuild the index from Markdown.

See [OpenClaw v2026.12.4 compatibility](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/openclaw-2026-12-4.md) for the reference version, deliberate differences and the [0.2.0 latency measurements](https://github.com/DorukhanArslan/memory-remains/blob/main/docs/openclaw-2026-12-4.md#local-search-latency).

Thanks to Peter Steinberger and the [OpenClaw contributors](https://github.com/openclaw/openclaw/graphs/contributors) for the original implementation.

Original SDK code uses the [MIT license](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE). See the notices for [OpenClaw](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE.openclaw), [Unicode](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE.unicode) and [V8 and fdlibm](https://github.com/DorukhanArslan/memory-remains/blob/main/LICENSE.v8).
