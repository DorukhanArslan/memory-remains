"""Compare model-facing recall guidance and read tools directly with pinned OpenClaw."""

from itertools import combinations, product
import json

from memory_remains.prompt_section import build_prompt_section
from memory_remains.tools.memory_get import memory_get_tool_definition
from memory_remains.tools.memory_search import memory_search_tool_definition
from memory_remains.tools.search_factory import prepare_memory_search_arguments


def test_model_memory_tool_contract(tmp_path, run_openclaw_probe):
    names = ("memory_search", "memory_get", "sessions_search", "sessions_history")
    prompts = [
        (offered, mode)
        for size in range(len(names) + 1)
        for offered in combinations(names, size)
        for mode in ("auto", "on", "off")
    ]
    sources = list(product((False, True), ([], ["supplement"])))
    # Explicit invalid values still outrank aliases. Validation follows preparation.
    arguments = [
        {"query": "boarding"},
        {"query": "boarding", "limit": 3, "min_score": 0.25},
        {"max_results": 2, "limit": 3},
        {"maxResults": 1, "max_results": 2, "limit": 3},
        {"maxResults": None, "max_results": 2, "limit": 3},
        {"max_results": "invalid", "limit": 3},
        {"minScore": 0.4, "min_score": 0.1, "corpus": "sessions"},
        {"minScore": None, "min_score": 0.1},
        ["limit"],
        None,
    ]
    inputs = {"prompts": prompts, "sources": sources, "arguments": arguments}
    (tmp_path / "inputs.json").write_text(json.dumps(inputs))
    run_openclaw_probe(
        tmp_path,
        "extensions/memory-core/src",
        "openclaw_memory_tool_contract.probe.ts",
        MEMORY_CONTRACT_DIR=str(tmp_path),
    )
    native = json.loads((tmp_path / "native.json").read_bytes())
    for (offered, mode), expected in zip(prompts, native["prompts"], strict=True):
        assert build_prompt_section(set(offered), citations_mode=mode) == expected, (offered, mode)
    for (sessions, paths), expected in zip(sources, native["tools"], strict=True):
        assert [
            memory_search_tool_definition(index_sessions=sessions, extra_paths=paths),
            memory_get_tool_definition(extra_paths=paths),
        ] == expected, (sessions, paths)
    for args, expected in zip(arguments, native["prepared"], strict=True):
        assert prepare_memory_search_arguments(args) == expected, args
