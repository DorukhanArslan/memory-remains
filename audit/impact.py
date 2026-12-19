"""Conservative change propagation. Fingerprints find review targets, never equivalence."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .sources import digest


def graph(files: dict) -> tuple[dict, dict]:
    forward = {
        f: sorted(d for d in info["dependencies"] if d in files) for f, info in files.items()
    }
    reverse = {f: [] for f in files}
    for f, deps in forward.items():
        for dep in deps:
            reverse[dep].append(f)
    return forward, reverse


def closure(edges: dict, start: set) -> set:
    seen = start.copy()
    todo = list(start)
    while todo:
        for dep in edges.get(todo.pop(), ()):
            if dep not in seen:
                seen.add(dep)
                todo.append(dep)
    return seen


def fingerprints(files: dict) -> dict[str, str]:
    """Hash strongly connected components from leaves up, including cycles and caller bytes."""
    forward, reverse = graph(files)
    visited: set[str] = set()
    order: list[str] = []
    for node in sorted(files):
        stack = [(node, False)]
        while stack:
            current, done = stack.pop()
            if done:
                order.append(current)
            elif current not in visited:
                visited.add(current)
                stack.append((current, True))
                stack.extend((k, False) for k in forward[current])
    groups: list[list[str]] = []
    group: dict[str, int] = {}
    for node in reversed(order):
        if node in group:
            continue
        index = len(groups)
        groups.append([])
        todo = [node]
        while todo:
            item = todo.pop()
            if item not in group:
                group[item] = index
                groups[index].append(item)
                todo.extend(reverse[item])
    hashes = {}
    for index in reversed(range(len(groups))):
        subset = groups[index]
        hashes[index] = digest(
            {
                "files": {
                    f: [files[f]["hash"], files[f]["dependencies"], files[f].get("dynamic")]
                    for f in subset
                },
                "imports": sorted(
                    {hashes[group[d]] for f in subset for d in forward[f] if group[d] != index}
                ),
            }
        )
    return {f: digest([hashes[group[f]], {c: files[c]["hash"] for c in reverse[f]}]) for f in files}


def changes(before: dict, after: dict) -> dict[str, Any]:
    old, new = before["symbols"], after["symbols"]
    removed, added = set(old) - new.keys(), set(new) - old.keys()
    by_body = defaultdict(list)
    for key in sorted(added):
        by_body[new[key]["body"]].append(key)
    result = []
    for key in sorted(removed):
        matches = by_body[old[key]["body"]]
        # A rename is a candidate, even a unique match might be an unrelated identical stub.
        result.append({"id": key, "change": "removed", "renameCandidates": matches})
    for key in sorted(added):
        result.append({"id": key, "change": "added"})
    for key in sorted(set(old) & new.keys()):
        a, b = old[key], new[key]
        if a["hash"] != b["hash"] or a["ast"] != b["ast"] or a["signature"] != b["signature"]:
            result.append(
                {
                    "id": key,
                    "change": "modified" if a["ast"] != b["ast"] else "raw-only",
                    "signatureChanged": a["signature"] != b["signature"],
                }
            )
    for change in result:
        key = change["id"]
        prev, next_ = old.get(key), new.get(key)
        symbol = next_ or prev
        file = symbol["file"]
        info = (after if next_ else before)["files"][file]
        change.update(
            domain=info["domain"],
            role=info["role"],
            unit=symbol["unit"],
            features=symbol["features"],
            oldLine=prev and prev["line"],
            newLine=next_ and next_["line"],
        )
    a_files, b_files = before["files"], after["files"]
    changed = {f for f in set(a_files) | b_files.keys() if a_files.get(f) != b_files.get(f)}
    changed.update((new.get(row["id"]) or old[row["id"]])["file"] for row in result)
    affected = set()
    for files in (a_files, b_files):
        forward, reverse = graph(files)
        callers = closure(reverse, changed)
        # Direct consumers and called policies both need manual review.
        affected.update(callers)
        affected.update(d for f in changed for d in forward.get(f, ()))
    dynamic = sorted(f for f in affected if (b_files.get(f) or a_files[f]).get("dynamic"))
    return {
        "symbols": result,
        "files": sorted(changed),
        "affected": sorted(affected),
        "dynamic": dynamic,
        "reviewRequired": bool(affected),
    }


def plan(
    before: dict, after: dict, contracts: dict, side: str, environment_changed: bool = False
) -> dict:
    diff = changes(before, after)
    affected = set(diff["affected"])
    rerun, reuse = {}, []
    for key, contract in contracts.items():
        direct = set(contract[side])
        if environment_changed:
            reason = "runtime, contract, fixture, tooling or external inputs changed"
        elif direct & affected:
            reason = "source, dependency or caller changed"
        elif not direct or not direct <= after["files"].keys():
            reason = "missing source binding"
        elif diff["dynamic"] or (
            affected and any(after["files"][f].get("dynamic") for f in direct)
        ):
            reason = "uncertain dynamic dependency"
        elif affected and not contract.get("closedGraph", False):
            reason = "unproven dependency closure"
        else:
            reuse.append(key)
            continue
        rerun[key] = reason
    return {**diff, "rerun": rerun, "eligible": sorted(reuse)}
