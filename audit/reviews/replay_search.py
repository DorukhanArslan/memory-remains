"""Compare production search on isolated indexes and replay embedding failures offline."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from audit.sources import CACHE, PIN, ROOT, git, verify
from equivalence.harness import _same_json, _validate_reference
from memory_remains import HostKit, Memory, MemoryConfig, OpenAICompatibleEmbeddingProvider
from memory_remains.host import SessionState
from memory_remains.index.embedding_cache import upsert_memory_embedding_cache
from memory_remains.index.embedding_policy import run_memory_embedding_batch_retry_with_split
from memory_remains.index.publication import CHUNK_DETAILS_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.index.vector import sqlite_vec_scorer
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.tools.memory_search import MemorySearchToolContext, _resolved_source_policy
from memory_remains.tools.search_factory import prepare_memory_search_arguments

# The direct manager needs a background owner. Use its own test snapshot.
ORACLE = r"""
import fs from "node:fs/promises";
import path from "node:path";
import {setRuntimeConfigSnapshot} from "./src/config/config.ts";
import {getMemorySearchManager, closeAllMemorySearchManagers} from "./extensions/memory-core/src/memory/index.ts";
import {runInMemoryTestBackgroundContext} from "./extensions/memory-core/src/memory/background-context.test-support.ts";
import {createMemorySearchTool} from "./extensions/memory-core/src/tools.ts";
import {resolveMemorySearchIndexConfig} from "./src/agents/memory-search.ts";
import {readEmbeddingVectors} from "./packages/memory-host-sdk/src/host/embedding-vectors.ts";
import {createEmbeddingScorer} from "./extensions/memory-core/src/memory/manager-search-scorer.ts";
import {encodeMemoryEmbedding,ensureMemoryIndexSchema,requireNodeSqlite} from "./src/plugin-sdk/memory-core-host-engine-storage.ts";
import {upsertMemoryEmbeddingCache} from "./extensions/memory-core/src/memory/manager-embedding-cache.ts";
import {runMemoryEmbeddingBatchRetryWithSplit} from "./extensions/memory-core/src/memory/manager-embedding-policy.ts";
const [workspace] = process.argv.slice(1);
const fixture = JSON.parse(await fs.readFile(path.join(workspace,"fixture.json"),"utf8"));
const cfg = {
  plugins:{enabled:false},
  agents:{defaults:{workspace},entries:{main:{workspace}}},
  memory:{search:{provider:"none",sync:{watch:false}}}
};
setRuntimeConfigSnapshot(cfg);
const context={cfg,agentId:"main",runInBackgroundContext:runInMemoryTestBackgroundContext};
const open=async () => {
  const {manager,error}=await getMemorySearchManager({...context,purpose:"default"});
  if (!manager) throw Error(error || "No search manager");
  return manager;
};
const result = {sources:resolveMemorySearchIndexConfig(cfg,"main").searchSources};
const tool=createMemorySearchTool({...context,config:cfg,agentSessionKey:"agent:main:dm:fixture"});
const read=async () => {
  const observations={};
  for(const [name,args] of Object.entries(fixture.queries)){
    const prepared=tool.prepareArguments(args);
    const {details}=await tool.execute(name,prepared);
    if (!Array.isArray(details.results) || details.disabled || details.unavailable)
      throw Error(JSON.stringify(details));
    const {results,stale,warning,action}=details;
    observations[name]={prepared,results,stale,warning,action};
  }
  return observations;
};
try {
  const manager=await open();
  await manager.sync({force:true,reason:"audit-retrieval"});
  result.first=await read();
  await closeAllMemorySearchManagers();
  await open();
  result.reopened=await read();
} finally {
  await closeAllMemorySearchManagers();
}
result.batches=[];
for (const message of fixture.batches) {
  const requests=[];
  const values=await runMemoryEmbeddingBatchRetryWithSplit({
    items:[..."abcde"], waitForRetry:async()=>{},
    run:async items=>{
      requests.push(items.length);
      if(items.length>2) throw Error(message);
      return items;
    },
  });
  result.batches.push({requests,result:values});
}
try {
  result.reply={vectors:readEmbeddingVectors(fixture.reply,2,"fixture")};
} catch (error) {
  if(error.code!=="INVALID_EMBEDDING_RESPONSE") throw error;
  result.reply={error:error.message};
}
const wire=Buffer.alloc(16);
wire.writeDoubleLE(2,0);
wire.writeDoubleLE(1,8);
result.cpuFallback=createEmbeddingScorer([1,2])(wire);
// Replay the pinned manager-embedding-cache.test.ts insertion-capacity case.
const {DatabaseSync}=requireNodeSqlite();
const db=new DatabaseSync(":memory:");
try {
  ensureMemoryIndexSchema({db,cacheEnabled:true,ftsEnabled:false,ftsTokenizer:"unicode61"});
  const vector=encodeMemoryEmbedding([0.1,0.2]);
  for(const [hash,time] of fixture.cache) {
    db.prepare("INSERT INTO memory_embedding_cache (provider,model,provider_key,hash,embedding,dims,updated_at) VALUES ('openai','m','k',?,?,2,?)").run(hash,vector,time);
  }
  db.prepare("INSERT INTO memory_index_chunks (id,path,source,start_line,end_line,hash,model,text,embedding,updated_at) VALUES ('one','a.md','memory',1,1,'live','m','t',?,10)").run(vector);
  upsertMemoryEmbeddingCache({
    db,cacheSize:{size:3,exact:true},provider:{id:"openai",model:"m"},providerKey:"k",
    entries:()=>[{hash:"new",embedding:[0.3,0.4]}],maxEntries:3,now:20,
    unreferencedFirst:{identities:[{provider:"openai",model:"m",providerKey:"k"}]},
  });
  result.cache=db.prepare("SELECT hash FROM memory_embedding_cache ORDER BY hash").all().map(row=>row.hash);
} finally {
  db.close();
}
process.stdout.write(JSON.stringify(result), () => process.exit(0));
"""


def inputs() -> dict:
    return {
        "cache": [["live", 1], ["orphan", 5], ["pending", 10]],
        "notes": {
            "a.md": "API",
            "b.md": "\u5c71\u6c34",
            "c.md": "cedar",
            "d.md": "cedar",
            "\u0131ris.md": "iris",
            "other.md": "iris",
            "long.md": "x " * 420 + "tailmarker",
        },
        "queries": {
            "mixed": {"query": "\u5c71API\u6c34", "minScore": 0},
            "alias": {"query": "cedar", "limit": 1},
            "canonical": {"query": "cedar", "maxResults": 1},
            "dotless": {"query": "iris", "minScore": 0},
            "snippet": {"query": "tailmarker", "minScore": 0},
        },
        "batches": [
            "input array max 2",
            "too many tokens overall, split into more batches",
            "memory embeddings batch timed out",
        ],
        "reply": [
            {"index": 0, "embedding": [1, 0]},
            {"index": 0, "embedding": [0, 1]},
        ],
    }


def batch(message: str) -> dict:
    attempts = []

    def dispatch(items):
        attempts.append(len(items))
        if len(items) > 2:
            raise ValueError(message)
        return items

    # No external service and no time-based comparison. Keep attempt counts.
    with patch("memory_remains.index.embedding_policy._wait", lambda *_: None):
        try:
            result = run_memory_embedding_batch_retry_with_split(
                list("abcde"),
                dispatch,
                on_success=lambda *_: None,
            )
        except ValueError as error:
            return {"requests": attempts, "error": str(error)}
    return {"requests": attempts, "result": result}


def duplicate_index(root: Path, reply: list) -> dict:
    """Retain the publication and cache effects of a malformed two-row reply."""
    root.mkdir()
    (root / "MEMORY.md").write_text("alpha " * 240 + "\n" + "beta " * 200, encoding="utf-8")
    provider = OpenAICompatibleEmbeddingProvider(
        api_key="fixture",
        model="text-embedding-3-small",
        base_url="https://memory.example/v1",
    )
    requests = []

    def post(url, *, headers, json, timeout):
        requests.append(list(map(len, json["input"])))
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": reply})

    with patch("httpx.post", post):
        try:
            memory = Memory.from_workspace(root, embedding_provider=provider)
        except ValueError as error:
            return {"requests": requests, "error": str(error)}
        with closing(memory.store.connect()) as db:
            rows = db.execute(
                "SELECT start_line, end_line, embedding FROM chunks ORDER BY start_line, end_line"
            ).fetchall()
            cache = db.execute("SELECT count(*) FROM memory_embedding_cache").fetchone()[0]
    return {"requests": requests, "rows": rows, "cache": cache}


def cache_hashes(root: Path, cache: list) -> list[str]:
    store = SQLiteMemoryStore(MemoryConfig(root), None)
    provider = {"id": "openai", "model": "m"}
    with closing(store.connect()) as db, db:
        for key, time in cache:
            upsert_memory_embedding_cache(
                db,
                enabled=True,
                provider=provider,
                provider_key="k",
                entries=[{"hash": key, "embedding": [0.1, 0.2]}],
                now=time,
            )
        db.execute("INSERT INTO chunks VALUES ('one','a.md',1,1,'memory','t','[0.1,0.2]')")
        db.execute(f"INSERT INTO {CHUNK_DETAILS_TABLE} VALUES ('one','live','m',10)")
        upsert_memory_embedding_cache(
            db,
            enabled=True,
            provider=provider,
            provider_key="k",
            max_entries=3,
            entries=[{"hash": "new", "embedding": [0.3, 0.4]}],
            now=20,
        )
        return [
            row[0] for row in db.execute("SELECT hash FROM memory_embedding_cache ORDER BY hash")
        ]


def observe_sdk(root: Path, case: dict) -> dict:
    session = SessionState.new(session_key="agent:main:dm:fixture", session_id="fixture")

    def read(kit):
        rows = {}
        for name, args in case["queries"].items():
            details = kit.dispatch("memory_search", args, session=session)
            if details.get("disabled") or details.get("unavailable"):
                raise RuntimeError(f"Search unavailable for {name}")
            rows[name] = {
                "prepared": prepare_memory_search_arguments(args),
                "results": details["results"],
                **{k: details[k] for k in ("stale", "warning", "action") if k in details},
            }
        return rows

    with HostKit.open(root) as kit:
        first = read(kit)
    with HostKit.open(root) as kit:
        reopened = read(kit)
    catalog = MemorySessionCatalog(root.parent / "catalog.sqlite", clock_ms=lambda: 1794182400000)
    catalog.upsert_session(session.session_key, {"sessionId": session.session_id})
    catalog.append_message(
        session.session_id,
        {"role": "user", "content": "planetary probe"},
        session_key=session.session_key,
        event_id="event",
        now_ms=1794182400000,
    )
    scope = HostKit.open(root.parent / "catalog-workspace", session_catalog=catalog)
    visible = scope.dispatch(
        "memory_search", {"query": "planetary", "minScore": 0}, session=session
    )
    sources = _resolved_source_policy(scope.memory.config, MemorySearchToolContext())[
        "searchSources"
    ]
    scope.close()
    return {
        "first": first,
        "reopened": reopened,
        "sources": sources,
        "cache": cache_hashes(root.parent / "cache", case["cache"]),
        "cpuFallback": sqlite_vec_scorer([1, 2])(struct.pack("<2d", 2, 1)),
        "catalogExample": [row["path"] for row in visible["results"]],
        "batches": [batch(message) for message in case["batches"]],
        "reply": duplicate_index(root.parent / "embeddings", case["reply"]),
    }


def replay(upstream: Path, node: Path) -> dict:
    ref = _validate_reference(upstream, node, PIN)
    verify(upstream, PIN)
    if ref["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Select the release Node version")
    if git(ROOT, "status", "--porcelain", "--", "memory_remains", "equivalence"):
        raise ValueError("The SDK or release fixtures have local changes")
    case = inputs()
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        base = Path(folder)
        for root in (base / "oracle", base / "sdk"):
            (root / "memory").mkdir(parents=True)
            for name, text in case["notes"].items():
                file = root / "memory" / name
                file.write_text(text, encoding="utf-8")
                os.utime(file, (1794182400, 1794182400))
        (base / "oracle" / "fixture.json").write_text(json.dumps(case), encoding="utf-8")
        env = {
            "HOME": folder,
            "OPENCLAW_STATE_DIR": str(base / "state"),
            "PATH": str(node.parent) + os.pathsep + os.defpath,
            "TZ": "UTC",
            "LANG": "C.UTF-8",
        }
        native = json.loads(
            subprocess.check_output(
                [node, "--import=tsx", "--input-type=module", "-e", ORACLE, base / "oracle"],
                cwd=upstream,
                env=env,
                timeout=600,
            )
        )
        sdk = observe_sdk(base / "sdk", case)
    results = {}
    for phase in ("first", "reopened"):
        if set(native[phase]) != set(case["queries"]) or set(sdk[phase]) != set(case["queries"]):
            raise ValueError("Missing search observation")
        for name in case["queries"]:
            same = _same_json(native[phase][name], sdk[phase][name])
            results[f"{phase}/{name}"] = "MATCH" if same else "MISMATCH"
    for i in range(len(case["batches"])):
        same = _same_json(native["batches"][i], sdk["batches"][i])
        results[f"batch/{i}"] = "MATCH" if same else "MISMATCH"
    for field in ("sources", "cpuFallback", "cache"):
        results[field] = "MATCH" if _same_json(native[field], sdk[field]) else "MISMATCH"
    # Compare only the decision at the vector boundary. The SDK then exercises
    # both SQLite writes. The upstream reader is invoked before any publication.
    results["duplicate"] = (
        "MATCH" if ("error" in native["reply"]) == ("error" in sdk["reply"]) else "MISMATCH"
    )
    return {
        "reference": ref,
        "sdkCommit": git(ROOT, "rev-parse", "HEAD"),
        "sdkTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "input": case,
        "upstream": native,
        "sdk": sdk,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--node", type=Path, default=Path(shutil.which("node") or "node"))
    args = parser.parse_args()
    try:
        evidence = replay(args.upstream.resolve(), args.node.resolve())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, RuntimeError) as error:
        print(f"Search replay failed. {error}", file=sys.stderr)
        return 2
    print(json.dumps(evidence, indent=2, allow_nan=False))
    return int("MISMATCH" in evidence["results"].values())


if __name__ == "__main__":
    raise SystemExit(main())
