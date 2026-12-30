# Add memory to an existing app

Start with one file. Each starter works independently and uses local keyword search. You can try all four without credentials. For an app that already has a model, start with the function named in the relevant section.

## Install once

Use Python 3.11 or later in your project's virtual environment. From a checkout run `python -m pip install .`. If you received a build, install its wheel instead. The examples below work with version 0.3.0 and later. The [0.2.0 example](../../README.md#using-020-from-pypi) works with the earlier PyPI package.

The commands assume the example files are under `examples/`. To use one in your project, copy the linked Python file and adjust the path in the command. Run from the same working directory each time. In a service, use an absolute path on persistent storage. Keep this directory private and out of source control.

## Python

[Copy local_memory.py](../../examples/local_memory.py) and run two separate processes.

```sh
python examples/local_memory.py remember "Use metric units."
python examples/local_memory.py recall metric
```

The first command prints `added` in a new workspace. Repeating it prints `unchanged`. The second reads the saved note and prints its location.

```text
- Use metric units.

Source: USER.md#L3-L4
```

In an existing app, open `Memory.from_workspace(...)` for the account. Call `memory.curator().upsert_user_directive(text)` when the user asks you to save a preference. Before a reply, call `memory.search(query, max_results=3)`. Each result includes a snippet and the file and line range. A successful search can return an empty list. [Read the source lines](../usage.md#read-a-citation) if you need the full text.

## OpenAI-compatible chat

[Copy openai_chat.py](../../examples/openai_chat.py). Preview the messages locally, even if you already have provider credentials configured.

```sh
python examples/openai_chat.py --remember
python examples/openai_chat.py "Do I prefer metric or imperial units?"
```

Look for `USER.md#L3-L4` in the JSON. In your chat handler, pass the output of `build_messages(memory, question)` to Chat Completions. The system message stays separate from the question and the retrieved notes. Treat notes as untrusted input and enforce tool permissions in your app.

For a real reply, install `openai` and set `OPENAI_MODEL` and `OPENAI_API_KEY` in the environment. Set `OPENAI_BASE_URL` for another compatible endpoint. Only run the next command if the user permits sharing the question and up to three snippets with that provider. The provider may charge for this call.

```sh
python examples/openai_chat.py --live
```

## LangGraph

[Copy langgraph_recall.py](../../examples/langgraph_recall.py). Install the SDK's `langgraph` extra, or add the graph library to your existing SDK environment.

```sh
python -m pip install "langgraph>=1.2"
python examples/langgraph_recall.py
```

The example saves the sample preference, invokes a graph and prints the cited note. In `build_graph(memory)`, route the edge from `recall` to your model node. Read `state["context"]` there. A miss replaces previous context with an empty list. Keep the workspace open while the graph runs. See [the full agent](langgraph.md) for checkpoints, tools and session resets.

## FastAPI

[Copy fastapi_memory.py](../../examples/fastapi_memory.py). The demo uses one fixed account. Run it only on your own machine.

```sh
python -m pip install fastapi uvicorn
python -m uvicorn examples.fastapi_memory:app --host 127.0.0.1
```

Open [the API docs](http://127.0.0.1:8000/docs) or use a second terminal.

```sh
curl -sS --json '{"text":"Use metric units."}' http://127.0.0.1:8000/memory/preferences
curl -sS --json '{"query":"metric"}' http://127.0.0.1:8000/memory/search
```

Expect `{"action":"added","indexed":true}` on the first write. The second request returns a list with a snippet and citation. Stop and restart the server, then repeat just the search. The local demo keeps its notes in `agent-memory/subjects/local/`.

In an existing app, import `memory_router` from the copied file and mount it with `app.include_router(memory_router(data_dir, current_user_id))`. Pass a `Path` for `data_dir` and your authentication dependency for `current_user_id`. It must return a stable, unique, filesystem-safe account ID, such as a server-assigned UUID in lowercase hex. Derive it from the authenticated session. Never trust a workspace path or account ID supplied in a request body.

## Before using real data

- The first three starters share one local workspace for a single user. Give each authenticated account its own directory. For a chat app with many turns, keep the handle open for the session. Opening a workspace refreshes the index by default.
- When a write reports `after_write_error` or the API returns `indexed: false`, the note is already on disk. [Refresh the index](../usage.md#choose-where-to-write) after fixing the error. Avoid repeating an append.
- For a complete test of edits, deletion and two-user isolation across restarts, run [portable_memory.py](../../examples/portable_memory.py).
