"""Index literal Python exports, static re-exports and documented SDK entry points."""

from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
LIFECYCLE = {"__init__", "__call__", "__enter__", "__exit__", "__aenter__", "__aexit__"}
# The guides also refer to named imports and objects obtained from factories.
# These additions are kept separate from literal module exports.
GUIDE = {
    "memory_remains.session_catalog.MemorySessionCatalog": "docs/host_kit.md#L17",
    "memory_remains.host.managed_session.ManagedHostSession": "docs/host_kit.md#L28",
    "memory_remains.standing_intents.IntentAudience": "docs/host_kit.md#L57",
    "memory_remains.automation_reply.resolve_automation_reply": "docs/host_kit.md#L63",
    "memory_remains.curation.MemoryCurator": "docs/usage.md#L9-L21",
    "memory_remains.index.sqlite_store.SQLiteMemoryStore.reindex": "docs/usage.md#L19",
}


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def source(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("File outside supplied source root")
    return path.read_bytes()


def module(path):
    return path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")


def declarations(root, inventory):
    paths = {}
    imports = {}
    routes = {}
    issues = []
    if inventory["language"] != "python":
        raise ValueError("Expected a Python inventory")
    for path, info in inventory["files"].items():
        if not path.startswith("memory_remains/") or not path.endswith(".py"):
            continue
        data = source(root, path)
        if sha256(data).hexdigest() != info["hash"]:
            raise ValueError("Source and inventory disagree on " + path)
        owner = module(path)
        package = owner if path.endswith("/__init__.py") else owner.rpartition(".")[0]
        paths[owner] = path
        for node in ast.parse(data, path).body:
            if isinstance(node, ast.ImportFrom):
                target = importlib.util.resolve_name(
                    "." * node.level + (node.module or ""), package
                )
                for alias in node.names:
                    imports[owner, alias.asname or alias.name] = (target, alias.name)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                method = node.value.func
                if (
                    isinstance(method, ast.Attribute)
                    and getattr(method.value, "id", None) == "__all__"
                ):
                    issues.append(f"Dynamic exports in {path} at line {node.lineno}")
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
                    continue
                if not isinstance(node.value, (ast.Tuple, ast.List)) or isinstance(
                    node, ast.AugAssign
                ):
                    issues.append(f"{path} requires manual export resolution")
                    continue
                for element in node.value.elts:
                    if not isinstance(element, ast.Constant) or not isinstance(element.value, str):
                        issues.append(f"{path} has a dynamic export at line {element.lineno}")
                        continue
                    name = element.value
                    kind = (
                        "root"
                        if owner == "memory_remains"
                        else "package"
                        if owner == package
                        else "module"
                    )
                    route = f"{owner}.{name}"
                    if route in routes:
                        issues.append("Repeated export " + route)
                    routes[route] = (owner, name, kind, f"{path}#L{element.lineno}")
    if "memory_remains" not in paths:
        raise ValueError("No memory_remains package in inventory")
    for route, doc in GUIDE.items():
        owner = max((key for key in paths if route.startswith(key + ".")), key=len)
        routes.setdefault(route, (owner, route[len(owner) + 1 :], "guide", doc))
    return paths, imports, routes, issues


def scan(root, inventory):
    paths, imports, routes, issues = declarations(root, inventory)
    symbols = inventory["symbols"]
    members = defaultdict(list)
    for ident, symbol in symbols.items():
        name, dot, leaf = symbol["qualified"].rpartition(".")
        if dot and (not leaf.startswith("_") or leaf in LIFECYCLE):
            members[symbol["file"] + "#" + name].append(ident)
    found = defaultdict(list)
    fields = defaultdict(list)
    for route, (owner, name, kind, anchor) in sorted(routes.items()):
        seen = set()
        while (owner, name) in imports:
            if (owner, name) in seen:
                break
            seen.add((owner, name))
            owner, name = imports[owner, name]
        key = paths.get(owner, "") + "#" + name
        if key not in symbols:
            issues.append(f"Unresolved {kind} route {route}")
            continue
        found[key].append({"name": route, "source": anchor, "kind": kind})
        if symbols[key]["kind"] == "class":
            for child in members[key]:
                member = symbols[child]
                if member["kind"] == "field":
                    fields[key].append(member["qualified"].split(".")[-1])
                elif member["kind"] in ("method", "constructor", "property"):
                    found[child].append(
                        {"name": route + "." + member["name"], "kind": "member", "via": route}
                    )
    rows = {}
    for key in sorted(found):
        info = symbols[key]
        record = {
            "routes": found[key],
            "kind": info["kind"],
            "unit": info["unit"],
            "line": info["line"],
            "end": info["end"],
            "signature": info["signature"],
            "role": "unresolved",
        }
        if fields[key]:
            record["fields"] = sorted(set(fields[key]))
        rows[key] = record
    return rows, issues


def classify(root, rows, reviews):
    stale = {
        name
        for name, digest in reviews["fingerprints"].items()
        if not (root / name).is_file() or sha256(source(root, name)).hexdigest() != digest
    }
    assigned = set()
    retired = []
    for group in reviews["groups"]:
        evidence = [item.split("#", 1)[0] for item in group["evidence"]]
        if group["role"] not in {"host", "adapter", "extension", "contract"}:
            raise ValueError("Unknown family role")
        for ident in group["targets"]:
            if ident in assigned:
                raise ValueError("Overlapping role assignment for " + ident)
            assigned.add(ident)
            if ident not in rows:
                retired.append(ident)
                continue
            row = rows[ident]
            watched = set(evidence + [ident.split("#", 1)[0]])
            if watched - reviews["fingerprints"].keys():
                raise ValueError("Missing family fingerprints for " + ident)
            if watched & stale:
                row["reviewRequired"] = sorted(watched & stale)
                continue
            row.update(role=group["role"], family=group["id"])
    return {"changedFiles": sorted(stale), "absentTargets": sorted(retired)}


def build(root, inventory, reviews):
    rows, issues = scan(root, inventory)
    stale = classify(root, rows, reviews)
    routes = Counter(route["kind"] for row in rows.values() for route in row["routes"])
    roles = Counter(row["role"] for row in rows.values())
    by_role = Counter(row["role"] for row in rows.values() if row["unit"])
    units = sum(by_role.values())
    total = sum(
        v["unit"] and k.startswith("memory_remains/") for k, v in inventory["symbols"].items()
    )
    return {
        "summary": {
            "declarations": len(rows),
            "productionUnits": units,
            "packageUnits": total,
            "roles": dict(sorted(roles.items())),
            "productionByRole": dict(sorted(by_role.items())),
            "routes": dict(sorted(routes.items())),
        },
        "issues": issues,
        "staleness": stale,
        "endpoints": rows,
    }


def render(index, base, guide):
    summary = index["summary"]
    text = [
        "# SDK declaration index",
        "",
        f"See [scope and role definitions]({guide}README.md) and [reviewed families]({guide}reviews.json). "
        "The [JSON index](index.json) includes signatures, class fields and all selected import paths.",
        "",
        f"This pass resolves {summary['declarations']} distinct declarations. "
        f"{summary['productionUnits']} are production units out of {summary['packageUnits']} in the canonical package.",
        "",
        "| Role | Declarations | Production units |",
        "| --- | ---: | ---: |",
    ]
    for role, count in summary["roles"].items():
        text.append(f"| {role} | {count} | {summary['productionByRole'].get(role, 0)} |")
    text += ["", "| Path origin | Paths |", "| --- | ---: |"]
    for kind, count in summary["routes"].items():
        text.append(f"| {kind} | {count} |")
    text += [
        "",
        f"Unresolved paths and extraction warnings total {len(index['issues'])}. "
        f"Changed review files total {len(index['staleness']['changedFiles'])}. "
        f"Absent targets total {len(index['staleness']['absentTargets'])}.",
        "",
        "## Package root",
        "",
        "| Export | Source | Role |",
        "| --- | --- | --- |",
    ]
    groups = defaultdict(list)
    roots = []
    for key, row in index["endpoints"].items():
        path, name = key.split("#", 1)
        label = f"[`{name}`]({base}{path}#L{row['line']}-L{row['end']})"
        role = row["role"]
        if "family" in row:
            role += f" [{row['family']}]({guide}README.md#{row['family'].lower()})"
        for link in row["routes"]:
            if link["kind"] == "root":
                roots.append(f"| `{link['name'].split('.')[-1]}` | {label} | {role} |")
        groups[path].append(f"| {label} | {row['kind']} | {role} |")
    text += sorted(roots)
    for path, items in sorted(groups.items()):
        text += [
            "",
            "## " + path,
            "",
            "| Declaration | Kind | Role |",
            "| --- | --- | --- |",
            *items,
        ]
    return "\n".join(text) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inventory", type=Path, required=True)
    p.add_argument("--source", type=Path, default=HERE.parents[1])
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--revision", help="Use immutable source links for a supplied SDK commit")
    args = p.parse_args()
    source_root = args.source.resolve()
    report_root = args.output.resolve()
    guide = Path(os.path.relpath(HERE, report_root)).as_posix() + "/"
    base = Path(os.path.relpath(source_root, report_root)).as_posix() + "/"
    if args.revision:
        if not re.fullmatch("[0-9a-f]{40}", args.revision):
            p.error("Expected a full lowercase commit ID")
        # Only link to a commit that owns the supplied product source.
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source_root, text=True
        ).strip()
        changes = subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=all", "--", "memory_remains"],
            cwd=source_root,
        )
        if commit != args.revision or changes:
            p.error("Immutable links require the clean SDK package at the supplied revision")
        base = f"https://github.com/DorukhanArslan/memory-remains/blob/{args.revision}/"
    index = build(args.source.resolve(), read(args.inventory), read(HERE / "reviews.json"))
    index["sourceRevision"] = args.revision
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=True) + "\n")
    (args.output / "index.md").write_text(render(index, base, guide))
    print(json.dumps(index["summary"], sort_keys=True))
    return int(bool(index["issues"] or any(index["staleness"].values())))


if __name__ == "__main__":
    raise SystemExit(main())
