"""Source-level comparison for reviewed groups and individual unverified name hints."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from audit.model import normalized
from audit.sources import digest

# Use the same TypeScript compiler as the inventory. Neither parser imports measured code.
# Key by the byte-level symbol digest to distinguish arrows on the same source line.
_TYPESCRIPT = r"""
const ts = require("typescript");
const sha = text => require("node:crypto").createHash("sha256").update(text).digest("hex");
const K = ts.SyntaxKind;
function number(n) {
  if (!n) return;
  if (ts.isNumericLiteral(n)) return n.text;
  if (ts.isPrefixUnaryExpression(n) && ts.isNumericLiteral(n.operand) &&
      [K.MinusToken, K.PlusToken].includes(n.operator)) {
    return (n.operator === K.MinusToken ? "-" : "") + n.operand.text;
  }
}
function name(n) {
  return n && ts.isIdentifier(n) && /^[A-Z_][A-Z_0-9]*$/.test(n.text) ? n.text : undefined;
}
function facts(node, file) {
  const r = {parameters: [], numbers: [], constants: [], tests: [], events: [], errors: []};
  for (const p of node.parameters ?? []) {
    r.parameters.push(p.name.getText(file));
    if (p.initializer) walk(p.initializer);
  }
  function walk(n) {
    if (ts.isFunctionLike(n) || ts.isClassLike(n) || ts.isTypeNode(n)) return;
    const value = number(n);
    if (value !== undefined) {r.numbers.push(value); return;}
    if (name(n)) r.constants.push(n.text);
    if (ts.isBinaryExpression(n)) {
      const op = n.operatorToken.getText(file);
      if (["<",">","<=",">=","!=","!==","==","==="].includes(op))
        r.tests.push([number(n.left) ?? name(n.left), op, number(n.right) ?? name(n.right)]);
    }
    if (ts.isThrowStatement(n)) {
      r.events.push("throw");
      const expr = n.expression;
      if (ts.isNewExpression(expr) || ts.isCallExpression(expr)) {
        const target = expr.expression;
        if (ts.isIdentifier(target)) r.errors.push(target.text);
        if (ts.isPropertyAccessExpression(target)) r.errors.push(target.name.text);
      }
    }
    if (ts.isCatchClause(n)) r.events.push("catch");
    if (ts.isTryStatement(n) && n.finallyBlock) r.events.push("finally");
    if (ts.isAwaitExpression(n)) r.events.push("await");
    if (ts.isReturnStatement(n)) r.events.push("return");
    ts.forEachChild(n, walk);
  }
  if (node.body || node.initializer) walk(node.body ?? node.initializer);
  else ts.forEachChild(node, walk);
  return r;
}
const out = {};
for (const [path, source, wanted] of JSON.parse(require("node:fs").readFileSync(0,"utf8"))) {
  const file = ts.createSourceFile(path,source,ts.ScriptTarget.Latest,true);
  if (file.parseDiagnostics.length) throw Error("TypeScript syntax error in " + path);
  const result = {}, constants = {};
  for (const s of file.statements) {
    if (ts.isVariableStatement(s) && (s.declarationList.flags & ts.NodeFlags.Const))
      for (const d of s.declarationList.declarations)
        if (name(d.name)) constants[d.name.text] = number(d.initializer);
  }
  const ids = new Set(wanted);
  function visit(n) {
    if (ts.isFunctionLike(n) || ts.isVariableDeclaration(n) || ts.isClassLike(n) ||
        ts.isPropertyDeclaration(n) || ts.isTypeAliasDeclaration(n) || ts.isInterfaceDeclaration(n)) {
      const key = sha(n.getText(file));
      if (ids.has(key)) result[key] = facts(n, file);
    }
    ts.forEachChild(n, visit);
  }
  visit(file);
  out[path] = [result, constants];
}
process.stdout.write(JSON.stringify(out));
"""
_SCOPE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
_OPERATORS = {
    ast.Lt: "<",
    ast.Gt: ">",
    ast.LtE: "<=",
    ast.GtE: ">=",
    ast.Eq: "==",
    ast.NotEq: "!=",
}
_REVERSE = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}
_EVENTS = {
    ast.Raise: "throw",
    ast.ExceptHandler: "catch",
    ast.Await: "await",
    ast.Return: "return",
}


def _number(n: ast.AST | None) -> str | None:
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        return str(n.value).removesuffix(".0")
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
        if isinstance(n.operand, ast.Constant) and (value := _number(n.operand)) is not None:
            return ("-" if isinstance(n.op, ast.USub) else "") + value
    return None


def _constant(n: ast.AST) -> str | None:
    return n.id if isinstance(n, ast.Name) and re.fullmatch(r"[A-Z_][A-Z_0-9]*", n.id) else None


def _facts(scope: ast.AST) -> dict:
    facts = dict(parameters=[], numbers=[], constants=[], tests=[], events=[], errors=[])

    def visit(n):
        if isinstance(n, _SCOPE):
            return
        if isinstance(n, ast.AnnAssign):
            if n.value:
                visit(n.value)
            return
        if (number := _number(n)) is not None:
            facts["numbers"].append(number)
            return
        if name := _constant(n):
            facts["constants"].append(name)
        if isinstance(n, ast.Compare):
            left = n.left
            for op, right in zip(n.ops, n.comparators):
                if sign := _OPERATORS.get(type(op)):
                    facts["tests"].append(
                        (_number(left) or _constant(left), sign, _number(right) or _constant(right))
                    )
                left = right
        if event := _EVENTS.get(type(n)):
            facts["events"].append(event)
        if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call):
            func = n.exc.func
            if isinstance(func, (ast.Name, ast.Attribute)):
                facts["errors"].append(func.id if isinstance(func, ast.Name) else func.attr)
        if isinstance(n, (ast.Try, ast.TryStar)) and n.finalbody:
            facts["events"].append("finally")
        for child in ast.iter_child_nodes(n):
            visit(child)

    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        a = scope.args
        args = [*a.posonlyargs, *a.args, a.vararg, *a.kwonlyargs, a.kwarg]
        facts["parameters"] = [p.arg for p in args if p]
        for default in [*a.defaults, *a.kw_defaults]:
            if default:
                visit(default)
    body = getattr(scope, "body", [scope])
    for item in body if isinstance(body, list) else [body]:
        visit(item)
    return facts


def _python(path: str, source: str, wanted: set[str]) -> tuple[dict, dict]:
    tree = ast.parse(source.encode(), filename=path)
    constants = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            name = _constant(node.targets[0] if isinstance(node, ast.Assign) else node.target)
            if name and (value := _number(node.value)) is not None:
                constants[name] = value
    found = {}
    raw = source.encode()
    offsets = [0]
    for line in raw.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    for n in ast.walk(tree):
        if not isinstance(n, (*_SCOPE, ast.Assign, ast.AnnAssign)):
            continue
        start = (getattr(n, "decorator_list", []) or [n])[0]
        span = raw[
            offsets[start.lineno - 1] + start.col_offset : offsets[n.end_lineno - 1]
            + n.end_col_offset
        ]
        key = hashlib.sha256(span).hexdigest()
        if key in wanted:
            found[key] = _facts(n)
    return found, constants


def _sources(inventory: dict, keys: set[str], root: Path):
    groups = defaultdict(set)
    for key in sorted(keys):
        unit = inventory["symbols"][key]
        groups[unit["file"]].add(unit["hash"])
    root = root.resolve()
    for file, wanted in groups.items():
        path = (root / file).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError(f"Source outside checkout: {file}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != inventory["files"][file]["hash"]:
            raise ValueError(f"Source changed after inventory: {file}")
        yield file, raw.decode("utf-8"), sorted(wanted)


def _describe(inventory: dict, keys: set[str], root: Path) -> dict:
    if not keys:
        return {}
    sources = list(_sources(inventory, keys, root))
    if inventory["language"] == "typescript":
        result = subprocess.run(
            ["node", "-e", _TYPESCRIPT],
            cwd=Path(__file__).resolve().parent,
            input=json.dumps(sources).encode(),
            capture_output=True,
            timeout=180,
        )
        if result.returncode:
            raise ValueError("TypeScript trait extraction failed: " + result.stderr.decode()[:1024])
        parsed = json.loads(result.stdout)
    else:
        parsed = {p: _python(p, s, set(w)) for p, s, w in sources}
    descriptions = {}
    for key in sorted(keys):
        unit = inventory["symbols"][key]
        found, constants = parsed[unit["file"]]
        if unit["hash"] not in found:
            raise ValueError(f"Cannot locate declaration in supplied source: {key}")
        f = found[unit["hash"]]
        thresholds = set()
        for left, op, right in f["tests"]:
            if right is not None:
                thresholds.add(f"{op} {right}")
            elif left is not None:
                thresholds.add(f"{_REVERSE.get(op, op)} {left}")
        descriptions[key] = {
            "symbol": key,
            "line": unit["line"],
            "end": unit["end"],
            "kind": unit["kind"],
            "signature": unit["signature"],
            "parameters": f["parameters"],
            "async": "async" in unit["features"],
            "calls": unit["calls"],
            "branches": unit["branches"],
            "events": {name: f["events"].count(name) for name in sorted(set(f["events"]))},
            "errors": sorted(set(f["errors"])),
            "numbers": sorted(set(f["numbers"])),
            "thresholds": sorted(thresholds),
            "constants": sorted(
                n + "=" + constants[n] if n in constants else n for n in set(f["constants"])
            ),
        }
    return descriptions


def _contrast(left: list, right: list) -> dict:
    if not left or not right:
        return {}

    def labels(group, key):
        names = {v for item in group for v in item[key]}
        if key in ("calls", "parameters"):
            return {normalized(v.rsplit(".", 1)[-1]) for v in names}
        return names

    result = {}
    for name in ("parameters", "calls", "numbers", "constants", "thresholds", "events", "errors"):
        a, b = labels(left, name), labels(right, name)
        if a or b:
            result[name] = {
                "shared": sorted(a & b),
                "upstreamOnly": sorted(a - b),
                "pythonOnly": sorted(b - a),
            }
    result["async"] = {
        k: sorted({i["async"] for i in group})
        for k, group in (("upstream", left), ("python", right))
    }
    return result


def compare(up: dict, py: dict, rows: list, upstream_root: Path, python_root: Path) -> list[dict]:
    """Keep mapping groups intact. Treat each suggested counterpart as an independent hypothesis."""
    jobs = []
    for row in rows:
        candidates = row.get("candidates", [])
        if row["method"] == "inventory" and not candidates:
            continue
        for hint in sorted(set(candidates)) or [None]:
            left = sorted(row["upstream"]) or ([hint] if hint else [])
            right = sorted(row["python"]) or ([hint] if hint else [])
            jobs.append((row, hint, left, right))
    upstream = _describe(up, {x for _, _, ids, _ in jobs for x in ids}, upstream_root)
    python = _describe(py, {x for _, _, _, ids in jobs for x in ids}, python_root)
    result = []
    for row, hint, us, ps in jobs:
        left, right = [upstream[i] for i in us], [python[i] for i in ps]
        result.append(
            dict(
                id="T-" + digest([row["id"], hint])[:20],
                mapping=row["id"],
                domain=row["domain"],
                basis="candidate" if hint else "mapping",
                status="UNVERIFIED",
                upstream=left,
                python=right,
                comparison=_contrast(left, right),
            )
        )
    return sorted(result, key=lambda x: x["id"])
