"""Emit comparable callback sequences and returned and retained IDs for 144 cases.

Run this script from each SDK root with PYTHONPATH set to that root. The
same ID sets are sorted for the resolver so a set iteration order difference
does not count as an authority change.
"""

import json
from pathlib import Path
import memory_remains
from memory_remains.application import ApplicationMemory, MemoryRecord, BatchEmbeddingProvider

assert Path(memory_remains.__file__).resolve().is_relative_to(Path.cwd().resolve())


def case(provider, resolver, grant, cutoff):
    rows = [
        MemoryRecord("derived", "project cedar northern", "later", source_ids=("review",)),
        MemoryRecord("other", "project birch", "second"),
        MemoryRecord("review", "project cedar review", "prior", source_ids=("root",)),
        MemoryRecord("root", "project cedar source", "first"),
    ]
    events = []
    totals = {}
    values = {row.reference_id: row.text for row in rows}

    def hit(phase, payload=None):
        events.append([phase, payload])
        totals[phase] = totals.get(phase, 0) + 1
        return totals.get(grant, 0) >= cutoff

    def current():
        return not hit("current")

    def resolve(refs):
        veto = hit("resolve", sorted(refs))
        return {} if veto else values

    def encode(texts):
        hit("encode", texts)
        return [[1.0, 0.0] for _ in texts]

    options = (
        {}
        if not provider
        else {
            "embedding_provider": BatchEmbeddingProvider(
                encode, "local", 2, max_inputs_per_request=1
            ),
            "search_mode": "hybrid",
        }
    )

    def count(text):
        hit("count")
        return 1

    with ApplicationMemory.temporary(**options) as app:
        response = app.recall_authorized(
            "project",
            session_id="now",
            records=rows,
            resolver=resolve if resolver else None,
            is_current=current,
            count_tokens=count,
        )
        return [
            events,
            [r.reference_id for r in response],
            [r.reference_id for r in app.records.recent()],
        ]


if __name__ == "__main__":
    results = [
        case(provider, resolver, grant, cutoff)
        for provider in (False, True)
        for resolver in (False, True)
        for grant, limit in (("current", 16), ("resolve", 10), ("count", 4), ("encode", 6))
        for cutoff in range(1, limit + 1)
    ]
    print(json.dumps(results, sort_keys=True))
