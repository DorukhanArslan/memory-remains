"""Observation adapters for production Python code with synthetic inputs only."""

from __future__ import annotations

from dataclasses import asdict
from importlib import import_module
from pathlib import Path
import re
import tempfile
from typing import Any
from unittest.mock import patch


def _snake(data: dict) -> dict:
    return {
        re.sub(r"[A-Z]", lambda m: "_" + m[0].lower(), key): value for key, value in data.items()
    }


def _camel(data: dict) -> dict:
    return {re.sub(r"_([a-z])", lambda m: m[1].upper(), key): value for key, value in data.items()}


def _embedding_order(data: list) -> dict:
    import httpx
    from memory_remains.embeddings.openai_compatible import OpenAICompatibleEmbeddingProvider

    url = "https://memory.example/v1"
    provider = OpenAICompatibleEmbeddingProvider(
        api_key="fixture", model="text-embedding-3-small", base_url=url
    )
    response = httpx.Response(200, json={"data": data}, request=httpx.Request("POST", url))
    with patch(
        "memory_remains.embeddings.openai_compatible.httpx.post", return_value=response
    ) as request:
        try:
            value = {"vectors": provider.embed_documents(["alpha", "beta"])}
        except (KeyError, ValueError, TypeError) as exc:
            # Compare the provider's machine-readable error code and the full
            # diagnostic, just as the TypeScript adapter does.
            value = {"error": getattr(exc, "code", type(exc).__name__), "message": str(exc)}
        if request.call_count != 1 or request.call_args.kwargs["json"]["input"] != [
            "alpha",
            "beta",
        ]:
            raise ValueError("The embedding transport fixture was not exercised as configured")
        return value


def _split(fn, data: dict) -> dict:
    calls: list[int] = []
    successes: list[int] = []

    def request(items):
        calls.append(len(items))
        if len(items) > data["cap"]:
            raise ValueError(data["message"])
        return items

    try:
        output = fn(
            data["items"], request, on_success=lambda items, result: successes.append(len(items))
        )
        return {"result": output, "calls": calls, "successes": successes}
    except ValueError as exc:
        if str(exc) != data["message"]:
            raise
        return {"error": str(exc), "calls": calls, "successes": successes}


def _hybrid(mod, x: dict) -> dict:
    vector = [mod.HybridVectorResult(**_snake(r)) for r in x["vector"]]
    keyword = [mod.HybridKeywordResult(**_snake(r)) for r in x["keyword"]]
    merged = mod.merge_hybrid_results(
        vector=vector,
        keyword=keyword,
        vector_weight=x["vectorWeight"],
        text_weight=x["textWeight"],
        temporal_decay=mod.TemporalDecayConfig(**_snake(x["temporalDecay"])),
        mmr_enabled=x["mmr"]["enabled"],
        mmr_lambda=x["mmr"]["lambda"],
        now_ms=x["nowMs"],
        active_project_keys=x["activeProjectKeys"],
    )
    selected = mod.select_hybrid_search_results(
        merged=merged,
        keyword=keyword,
        vector_candidates=vector,
        min_score=x["minScore"],
        max_results=x["maxResults"],
    )
    return {
        "merged": [row.to_payload() for row in merged],
        "selected": [row.to_payload() for row in selected],
    }


def _expiry(mod, x: dict, **options) -> dict:
    with tempfile.TemporaryDirectory(prefix="audit-intent-") as tmp:
        store = mod.StandingIntentStore(Path(tmp) / "intent.sqlite", "audit", **options)
        audience = mod.IntentAudience("test", "user")
        try:
            result = store.create(
                {
                    "description": "Review task",
                    "triggerKeywords": ["task"],
                    "expiresAt": x["expiresAt"],
                },
                audience,
                "session",
                x["nowMs"],
            )
        except ValueError as exc:
            if not str(exc).startswith("expiresAt must be"):
                raise
            return {"error": str(exc)}
        return {"expiresAt": result["expiresAt"]}


def observe(contract: str, target: str, x: Any, *, runtime_identity=None) -> Any:
    path, name = target.split("#")
    mod = import_module(path.removesuffix(".py").replace("/", "."))
    if contract == "embedding-order":
        return _embedding_order(x)
    options = {} if runtime_identity is None else {"runtime_identity": runtime_identity}
    if contract == "intent-expiry":
        return _expiry(mod, x, **options)
    fn = getattr(mod, name)
    match contract:
        case "search-definition":
            return fn(index_sessions="sessions" in x["searchSources"], extra_paths=x["extraPaths"])
        case "get-definition":
            return fn(extra_paths=x["extraPaths"])
        case "recall-prompt":
            return fn(set(x["availableTools"]), citations_mode=x["citationsMode"])
        case "search-unavailable":
            return fn(x["error"], **_snake(x.get("options", {})), **options)
        case "corpus-outcomes":
            return fn([mod.CorpusAttempt(**row) for row in x])
        case "citations":
            return fn(x["mode"], x["sessionKey"])
        case "presentation":
            return fn(x["results"], x["include"])
        case "embedding-bytes":
            return fn(x["text"], x["limit"])
        case "embedding-split":
            return _split(fn, x)
        case "hybrid":
            return _hybrid(mod, x)
        case "chunks":
            options = x["options"]
            return [
                _camel(asdict(row))
                for row in fn(
                    "MEMORY.md",
                    x["text"],
                    target_tokens=options["tokens"],
                    overlap_tokens=options["overlap"],
                    per_entry=options["perEntry"],
                )
            ]
        case "timestamp":
            return fn(x["record"], x["message"])
        case "origin":
            return fn(x["message"], x["turnOrigin"])
        case "promotion-text":
            return fn(x["text"], x["maxTokens"])
        case "contamination":
            return fn(x["snippet"], allow_transcript_turn_snippet=x["allowTranscriptTurnSnippet"])
        case "dream-dedupe":
            return fn(x["entries"], x["threshold"])
        case "dream-policy":
            return _camel(asdict(fn(x)))
        case "budget":
            content, dropped = fn(**_snake(x))
            return {"content": content, "droppedDates": list(dropped)}
        case "forget":
            return _camel(
                asdict(
                    fn(
                        content=x["content"],
                        agent_id=x["agentId"],
                        entry_keys=set(x["entryKeys"]),
                        corpus_snippets=set(x["corpusSnippets"]),
                        session_ids=set(x["sessionIds"]),
                    )
                )
            )
        case "flush-plan":
            plan = fn(workspace_dir=None, time_format="24", **_snake(x))
            return _camel(asdict(plan)) if plan is not None else None
        case "intent-match":
            prompt = mod.normalize_nfc(mod.lowercase(x["prompt"]))
            return fn(x["keyword"], prompt, set(mod._terms(prompt)))
        case _:
            return fn(x)
