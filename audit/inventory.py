"""Read tracked source as data and emit source units, fingerprints and import edges."""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

_TS = re.compile(r"\.[cm]?[tj]sx?$")
_DIRECT = ("extensions/memory-core/", "src/memory/")
_SDK = ("src/memory-host-sdk/", "packages/memory-host-sdk/")
_PLUGINS = ("extensions/memory-", "extensions/active-memory/")
# Discover cross-cutting callers even where the path says nothing about memory.
_CONTRACT = re.compile(
    rb"memory(?:_search|_get|Search|Flush|Get|Recall|Core|Host)|MEMORY\.md|"
    rb"standingIntents|shortTermPromotion|[Dd]reaming|memory-core|memory-host-sdk"
)
_HOST = re.compile(
    r"src/agents/(?:session-tool-result-guard-wrapper|timeout)\.ts$|src/logging/(?:redact|secret-redaction-registry)\.ts$|"
    r"memory|embedding|standing-intent|compaction|bootstrap-files|system-prompt|"
    r"src/agents/(?:embedded-agent-helpers/)?(?:bootstrap|workspace-)|"
    r"src/cron/(?:service/timer-execution|session-run)|"
    r"session-(?:reset|transcript|archive|visibility)|workspace(?:-files)?\.|"
    r"heartbeat-(?:runner|schedule|task|jobs)|sqlite-runtime|memory-flush"
)
# Retain memory pressure and in-process registries as platform context.
_PLATFORM = re.compile(
    r"/browser/|^(?:ui|scripts)/|(?:worker|host|diagnostic|child|pool)-memory"
    r"|session-(?:actor|parent-fork|delivery-generation)-memory"
    r"|subagent-registry-memory|session-meta-memory|session-manager-memory"
    r"|runtime-store-memory|session-cost-usage-memory|memory-pressure|in-memory"
)
_TEST = re.compile(
    r"(^|/)(?:tests?|__tests__|fixtures?|test-support)/|(?:^|/)(?:test_|conftest\.)|"
    r"[.-](?:test|spec|fixture|test-support|test-helpers|test-mocks)(?:[.-]|$)|/test-"
)
_DOMAINS = {
    "forget": "forget|tombstone|deletion",
    "recall": "recall|short-term-promotion-(?:store|record|stats)",
    "dreaming": "dream|consolidat|rem-|promotion",
    "flush": "flush|compact|overflow|replay",
    "automation": "intent|automation|heartbeat|cron",
    "privacy": "visibility|redact|trust|secret|provenance|audience|isolation|private",
    "embeddings": "embed|batch-|multimodal|provider",
    "bootstrap": "bootstrap|prompt|reset",
    "tools": "tool|memory-get|memory-read",
    "curation": "curat|budget|entry-origin|memory-write|daily",
    "sessions": "session|transcript|archive|history|backfill",
    "retrieval": "query|hybrid|search|retriev|tokeniz|rank|mmr|decay|knn|keyword|vector",
    "workspace": "workspace|file-mode|file-lock|path|glob|file-access",
    "storage": "sqlite|index|publish|publication|manager|database|chunk|watch|postgres|storage",
}
_FEATURES = {
    "sql": r"(?i)\b(?:SELECT\s+.+?\s+FROM|INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|PRAGMA\s+\w+)",
    "schema": r"(?i)\b(?:CREATE|ALTER|DROP)\s+(?:VIRTUAL\s+)?(?:TABLE|INDEX)|schema|migration",
    "prompt": r"(?i)prompt|instructions|MEMORY\.md|USER\.md",
    "configuration": r"(?i)config|default|threshold|enabled|feature[_-]?flag",
    "tool": r"memory_(?:search|get)|[Tt]ool(?:Schema|Definition|Call)",
    "lifecycle": r"(?i)startup|shutdown|on[A-Z]\w*Event|on_[a-z_]+|restart|initialize|dispose",
    "state": r"(?i)state|transition|checkpoint|tombstone|transaction",
}
_PATTERNS = {key: re.compile(pattern, re.ASCII) for key, pattern in _FEATURES.items()}


def _hash(data: bytes | str) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def _paths(root: Path) -> list[str]:
    if (root / ".git").exists():
        listing = subprocess.check_output(["git", "ls-files", "-z", "--cached"], cwd=root)
        names = listing.decode().split("\0")[:-1]
    else:
        names = [p.relative_to(root).as_posix() for p in root.rglob("*")]
    return sorted(
        path
        for path in names
        if not path.startswith("audit/")
        and not {"node_modules", ".venv", ".git", "__pycache__"}.intersection(path.split("/"))
        and (root / path).is_file()
        and not (root / path).is_symlink()
    )


def _domain(file: str) -> str:
    path = file.lower().replace("_", "-")
    return next((name for name, regex in _DOMAINS.items() if re.search(regex, path)), "other")


def _scope(file: str, python: bool) -> str:
    if python:
        if file.startswith(("memory_remains/host/", "memory_remains/adapters/")):
            return "host"
        return "core"
    if _PLATFORM.search(file):
        return "platform"
    if "postgres" in file or "lancedb" in file:
        return "backend"
    if file.startswith(_DIRECT):
        return "core"
    if file.startswith(_PLUGINS) or file.startswith("extensions/"):
        return "plugin"
    return "host"


def _role(file: str, header: bytes) -> str:
    if _TEST.search(file):
        return "test"
    if file.startswith(("examples/", "demo/")):
        return "example"
    if file.startswith(("equivalence/", ".github/", "scripts/")):
        return "verification"
    if re.search(r"(^|/)(vendor|third_party)/", file):
        return "vendor"
    if ".generated" in file or re.search(
        rb"(?im)@generated|auto-generated|^.{0,10}generated ", header
    ):
        return "generated"
    return "production"


def _ts_seeds(root: Path, names: list[str]) -> list[str]:
    upstream = any(p.startswith(_DIRECT + _SDK) for p in names)
    seeds = []
    for file in names:
        if not _TS.search(file):
            continue
        if (
            not upstream
            or file.startswith(_DIRECT + _SDK + _PLUGINS)
            or (
                file.startswith(("src/", "test/", "packages/", "extensions/"))
                and _HOST.search(file)
            )
            or (
                file.startswith(("src/", "test/", "packages/", "extensions/"))
                and _CONTRACT.search((root / file).read_bytes())
            )
        ):
            seeds.append(file)
    return seeds


def _resource(file: str, python: bool) -> bool:
    """Non-code inputs to include in the conservative invalidation graph."""
    if file.startswith(".github/workflows/audit-"):
        return False
    if python:
        return file in {"pyproject.toml", "uv.lock"} or file.startswith(
            (".github/workflows/", "tests/fixtures/", "equivalence/")
        )
    return (
        file in {"package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "tsconfig.json"}
        or file.startswith("src/state/postgres-schema.generated/sqlite-memory")
        or (file.startswith("qa/scenarios/") and "memory" in file)
        or (
            file.startswith(_DIRECT + _SDK + _PLUGINS)
            and "/browser/" not in file
            and file.endswith((".json", ".yaml", ".sql", ".jsonl", ".txt"))
        )
    )


def _typescript(root: Path, names: list[str], seeds: list[str]) -> Iterable[dict[str, Any]]:
    if not seeds:
        return
    scanner = Path(__file__).with_name("typescript.cjs").resolve()
    with tempfile.TemporaryFile() as rows:
        subprocess.run(
            ["node", str(scanner)],
            cwd=root,
            input=json.dumps({"sources": names, "seeds": seeds}).encode(),
            stdout=rows,
            check=True,
        )
        rows.seek(0)
        for line in rows:
            yield json.loads(line)


def _imports(tree: ast.Module, file: str, tracked: set[str]) -> tuple[list[str], list[str], bool]:
    package = file.split("/")[:-1]
    imports: set[str] = set()
    dependencies: set[str] = set()
    dynamic = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parent = package[: len(package) - node.level + 1] if node.level else []
            parts = [*parent, *([node.module] if node.module else [])]
            if parts:
                imports.add(".".join(parts))
            imports.update(".".join([*parts, alias.name]) for alias in node.names)
            dynamic |= any(alias.name == "*" for alias in node.names)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in {"exec", "eval", "__import__", "import_module", "getattr"}:
                dynamic = True
                if name in {"__import__", "import_module"} and node.args:
                    literal = node.args[0]
                    if isinstance(literal, ast.Constant) and isinstance(literal.value, str):
                        imports.add(literal.value)
    for name in imports:
        path = name.replace(".", "/")
        if path + ".py" in tracked:
            dependencies.add(path + ".py")
        while path:
            package_file = path + "/__init__.py"
            if package_file in tracked:
                dependencies.add(package_file)
            path = path.rpartition("/")[0]
    return sorted(imports), sorted(dependencies - {file}), dynamic


_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_BINDING = (ast.AnnAssign, ast.Assign)


def _declaration(node: ast.AST, parent: ast.AST) -> tuple[str, str, str] | None:
    if isinstance(node, _FUNCTION):
        kind = "method" if isinstance(parent, ast.ClassDef) else "function"
        signature = node.name + "(" + ast.unparse(node.args) + ")"
        if node.returns:
            signature += " -> " + ast.unparse(node.returns)
        return node.name, ("constructor" if node.name == "__init__" else kind), signature
    if isinstance(node, ast.ClassDef):
        return node.name, "class", node.name + "(" + ", ".join(map(ast.unparse, node.bases)) + ")"
    if isinstance(node, ast.Lambda):
        return "<lambda>", "lambda", ast.unparse(node.args)
    if isinstance(node, _BINDING) and isinstance(parent, (ast.Module, ast.ClassDef)):
        target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
        if isinstance(target, ast.Name):
            sig = target.id
            if isinstance(node, ast.AnnAssign):
                sig += ": " + ast.unparse(node.annotation)
            return target.id, ("field" if isinstance(parent, ast.ClassDef) else "binding"), sig
    return None


def _python(root: Path, file: str, tracked: set[str]) -> dict[str, Any]:
    raw = (root / file).read_bytes()
    tree = ast.parse(raw, filename=file)
    imports, dependencies, dynamic = _imports(tree, file, tracked)
    # CPython locations count UTF-8 bytes, including inside non-ASCII identifiers.
    offsets = [0]
    for line in raw.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    symbols: list[dict[str, Any]] = []

    def visit(node: ast.AST, parent: ast.AST, owner: dict[str, Any] | None) -> None:
        declaration = _declaration(node, parent)
        if declaration:
            name, kind, signature = declaration
            start = node
            decorators = getattr(node, "decorator_list", [])
            if decorators:
                start = decorators[0]
            line = start.lineno
            end = node.end_lineno
            span = raw[
                offsets[line - 1] + start.col_offset : offsets[end - 1] + node.end_col_offset
            ]
            rename = copy.copy(node)
            if isinstance(rename, (*_FUNCTION, ast.ClassDef)):
                rename.name = ""
            elif isinstance(rename, _BINDING):
                rename = rename.value
            features = [ast.unparse(d).split("(")[0] for d in decorators]
            if isinstance(node, ast.AsyncFunctionDef):
                features.append("async")
            test = (
                name.startswith("test")
                and isinstance(node, _FUNCTION)
                and (
                    owner is None or (owner["kind"] == "class" and owner["name"].startswith("Test"))
                )
            )
            unit = isinstance(node, (*_FUNCTION, ast.Lambda))
            if isinstance(node, _FUNCTION):
                unit = any(
                    not isinstance(line, ast.Pass)
                    and not (isinstance(line, ast.Expr) and isinstance(line.value, ast.Constant))
                    for line in node.body
                )
            owner = {
                "name": name,
                "qualified": (owner["qualified"] + "." if owner else "") + name,
                "kind": kind,
                "line": line,
                "end": end,
                "signature": signature,
                "hash": _hash(span),
                "ast": _hash(ast.dump(node)),
                "body": _hash(ast.dump(rename)) if rename else _hash(""),
                "public": not name.startswith(("_", "<"))
                and (owner is None or owner["kind"] == "class" and owner["public"]),
                "calls": [],
                "features": features,
                "branches": 0,
                "unit": unit,
                "test": test,
            }
            symbols.append(owner)
        elif owner:
            if isinstance(node, ast.Call):
                if isinstance(node.func, (ast.Name, ast.Attribute)):
                    owner["calls"].append(ast.unparse(node.func)[:120])
            elif isinstance(node, (ast.If, ast.IfExp, ast.Match, ast.For, ast.While)):
                owner["branches"] += 1
            elif isinstance(node, (ast.Raise, ast.ExceptHandler)):
                owner["features"].append("error")
            elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                owner["features"].append("fallback")
        for child in ast.iter_child_nodes(node):
            visit(child, node, owner)

    visit(tree, tree, None)
    return {
        "file": file,
        "hash": _hash(raw),
        "ast": _hash(ast.dump(tree)),
        "imports": imports,
        "dependencies": dependencies,
        "dynamic": dynamic,
        "analysis": "ast",
        "symbols": symbols,
    }


def _record(root: Path, row: dict[str, Any], result: dict[str, Any]) -> None:
    file = row.pop("file")
    symbols = row.pop("symbols")
    analysis = row["analysis"]
    raw = (root / file).read_bytes() if analysis == "ast" else b""
    role = _role(file, raw[:256])
    python = result["language"] == "python"
    scope = "platform" if analysis == "dependency" else _scope(file, python)
    # A memory mention in a general router should not add all its unrelated handlers.
    mixed = (
        not python
        and file.startswith(("src/", "extensions/", "packages/"))
        and not file.startswith(_DIRECT + _SDK + _PLUGINS)
        and not _HOST.search(file)
    )
    row.update(role=role, scope=scope, domain=_domain(file), mixed=mixed)
    result["files"][file] = row
    lines = raw.decode("utf-8-sig").splitlines(keepends=True)
    counts: dict[str, int] = {}
    for symbol in symbols:
        symbol["file"] = file
        span = "".join(lines[symbol["line"] - 1 : symbol["end"]])
        relevant = not mixed or bool(_CONTRACT.search(span.encode()))
        symbol["unit"] &= role == "production" and scope != "platform" and relevant
        symbol["test"] &= role == "test" and scope != "platform" and relevant
        features = {label for label, regex in _PATTERNS.items() if regex.search(span)}
        symbol["features"] = sorted(features.union(symbol["features"]))
        symbol["calls"] = sorted(set(symbol["calls"]))
        symbol["signature_hash"] = _hash(symbol["signature"])
        key = file + "#" + symbol["qualified"]
        counts[key] = counts.get(key, 0) + 1
        if counts[key] > 1:
            key += "~" + str(counts[key])
        if key in result["symbols"]:
            raise ValueError(f"Ambiguous inventory key {key}")
        result["symbols"][key] = symbol


def inventory(root: Path, language: str) -> dict[str, Any]:
    """Produce an inventory from a Git checkout or a standalone fixture tree."""
    root = Path(root).resolve(strict=True)
    names = _paths(root)
    language = {"ts": "typescript", "py": "python"}.get(language, language)
    result: dict[str, Any] = {"language": language, "files": {}, "symbols": {}}
    if language == "python":
        tracked = set(names)
        for name in names:
            if name.endswith(".py"):
                _record(root, _python(root, name, tracked), result)
        seeds = [p for p in names if p.startswith(("equivalence/", "tests/")) and _TS.search(p)]
    elif language == "typescript":
        seeds = _ts_seeds(root, names)
    else:
        raise ValueError(f"Unsupported inventory language {language!r}")
    for row in _typescript(root, names, seeds):
        _record(root, row, result)
    for file in names:
        if file not in result["files"] and _resource(file, language == "python"):
            digest = _hash((root / file).read_bytes())
            role = "test" if file.startswith("qa/scenarios/") else _role(file, b"")
            result["files"][file] = {
                "analysis": "resource",
                "role": role,
                "scope": "platform",
                "domain": _domain(file),
                "hash": digest,
                "ast": digest,
                "imports": [],
                "dependencies": [],
                "dynamic": False,
                "mixed": False,
            }
    if not result["symbols"]:
        raise ValueError(f"No {language} symbols found")
    return result
