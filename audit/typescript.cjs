// Static inspection only. Never import or execute code from the measured repository.
"use strict";
const ts = require("typescript");
const fs = require("node:fs");
const path = require("node:path").posix;
const { createHash } = require("node:crypto");

const { sources, seeds } = JSON.parse(fs.readFileSync(0, "utf8"));
const tracked = new Set(sources);
const digest = (value) => createHash("sha256").update(value).digest("hex");
const sorted = (values) => [...new Set(values)].sort();
const K = ts.SyntaxKind;
const fileTypes = /\.[cm]?[tj]sx?$/;
const alias = { "openclaw/plugin-sdk/*": ["src/plugin-sdk/*.ts"] };
if (tracked.has("tsconfig.json")) {
  const result = ts.parseConfigFileTextToJson("tsconfig.json", fs.readFileSync("tsconfig.json", "utf8"));
  if (result.error) throw Error(ts.flattenDiagnosticMessageText(result.error.messageText, "\n"));
  Object.assign(alias, result.config?.compilerOptions?.paths);
}

function resolve(file, specifier) {
  // Limit resolution to the tracked tree. Never traverse an external package install.
  const paths = [];
  if (specifier.startsWith(".")) {
    paths.push(path.join(path.dirname(file), specifier));
  } else if (Object.hasOwn(alias, specifier)) {
    paths.push(...alias[specifier]);
  } else if (specifier.startsWith("@") || specifier.startsWith("openclaw/")) {
    for (const prefix of Object.keys(alias)) {
      if (!prefix.endsWith("*") || !specifier.startsWith(prefix.slice(0, -1))) continue;
      const tail = specifier.slice(prefix.length - 1);
      paths.push(...alias[prefix].map((p) => p.replace("*", tail)));
    }
  }
  for (const candidate of paths) {
    const target = path.normalize(candidate);
    const base = target.replace(/\.[cm]?jsx?$/, "");
    for (const option of [target, base + ".ts", base + ".tsx", base + ".mts", base + ".cts",
      base + ".d.ts", base + "/index.ts", base + "/index.tsx"]) {
      if (tracked.has(option)) return option;
    }
  }
}

// The syntax tree supplies statement boundaries (including automatic semicolon
// insertion). Retain literal spelling, operators, list boundaries and declaration
// kinds. Comments and trivia never replace the separate byte-level fingerprint.
function fingerprint(node, file, omit) {
  const stream = [];
  function walk(n) {
    if (n === omit) {
      stream.push("NAME");
      return;
    }
    stream.push(n.kind);
    if (ts.isToken(n)) {
      stream.push(n.getText(file));
    } else {
      if (ts.isVariableDeclarationList(n)) stream.push(n.flags & ts.NodeFlags.BlockScoped);
      if (n.operator !== undefined) stream.push(n.operator);
      if (n.isTypeOnly !== undefined) stream.push(n.isTypeOnly);
      ts.forEachChild(n, walk, (items) => {
        stream.push("[");
        items.forEach(walk);
        stream.push("]");
      });
    }
    stream.push(")");
  }
  walk(node);
  return digest(JSON.stringify(stream));
}

const declarations = new Map([
  [K.FunctionDeclaration, "function"], [K.FunctionExpression, "function"],
  [K.MethodDeclaration, "method"], [K.GetAccessor, "getter"], [K.SetAccessor, "setter"],
  [K.Constructor, "constructor"], [K.ClassDeclaration, "class"], [K.ClassExpression, "class"],
  [K.InterfaceDeclaration, "interface"], [K.TypeAliasDeclaration, "type"],
  [K.EnumDeclaration, "enum"], [K.EnumMember, "member"], [K.PropertyDeclaration, "field"],
  [K.PropertySignature, "field"], [K.MethodSignature, "signature"],
]);

function isFunction(value) {
  return value && (ts.isArrowFunction(value) || ts.isFunctionExpression(value));
}

function label(n) {
  if (ts.isVariableDeclaration(n)) {
    if (isFunction(n.initializer)) return;
    if (ts.isVariableStatement(n.parent.parent) && ts.isSourceFile(n.parent.parent.parent)) {
      return "binding";
    }
  } else if (isFunction(n)) {
    if (ts.isCallExpression(n.parent)) return "callback";
    return ts.isArrowFunction(n) ? "arrow" : "function";
  } else if (!(ts.isPropertyDeclaration(n) && isFunction(n.initializer))) {
    return declarations.get(n.kind);
  }
}

function testCall(n) {
  if (!ts.isCallExpression(n)) return;
  const call = n.expression.getText();
  if (!/^(?:it|test|describe|suite)(?:\.|$)/.test(call)) return;
  if (/\.each$/.test(call)) return;
  if (!n.arguments.length || !ts.isStringLiteralLike(n.arguments[0])) return;
  return /^(it|test)\b/.test(call) ? "test" : "suite";
}

function hasExport(n) {
  if (n.modifiers?.some((m) => m.kind === K.ExportKeyword)) return true;
  if (ts.isVariableDeclaration(n)) return hasExport(n.parent.parent);
  return !!(isFunction(n) && ts.isVariableDeclaration(n.parent) && hasExport(n.parent));
}

function nameOf(n, kind) {
  if (kind === "constructor") return kind;
  if (kind === "test" || kind === "suite") return n.arguments[0].text;
  if (kind === "callback") {
    let target = n.parent.expression;
    while (ts.isCallExpression(target)) target = target.expression;
    const label = ts.isPropertyAccessExpression(target) ? target.name.text :
      ts.isIdentifier(target) ? target.text : "callback";
    return "<" + label + ">";
  }
  if (isFunction(n) && n.parent.name) return n.parent.name.getText();
  return n.name?.getText() || "<" + kind + ">";
}

function describe(file, source) {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  if (tree.parseDiagnostics.length) {
    const error = tree.parseDiagnostics[0];
    throw Error(file + ": " + ts.flattenDiagnosticMessageText(error.messageText, "\n"));
  }
  const symbols = [];
  const imports = [];
  const exported = new Set();
  const scopes = [];
  let dynamic = false;
  function visit(n) {
    if ((ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) && n.moduleSpecifier) {
      imports.push(n.moduleSpecifier.text);
    }
    if (ts.isExportDeclaration(n) && !n.moduleSpecifier && n.exportClause?.elements) {
      for (const entry of n.exportClause.elements) exported.add((entry.propertyName || entry.name).text);
    }
    const owner = scopes.at(-1);
    if (ts.isCallExpression(n) || ts.isNewExpression(n)) {
      const target = n.expression;
      if (target.kind === K.ImportKeyword || (ts.isIdentifier(target) && target.text === "require")) {
        const arg = n.arguments?.[0];
        if (arg && ts.isStringLiteralLike(arg)) imports.push(arg.text);
        else dynamic = true;
      }
      if (owner && (ts.isIdentifier(target) || ts.isPropertyAccessExpression(target))) {
        owner.calls.push(target.getText().slice(0, 120));
      }
    }
    if (owner) {
      if (ts.isCatchClause(n) || ts.isThrowStatement(n)) owner.features.push("error");
      if (ts.isBinaryExpression(n) && [K.QuestionQuestionToken, K.BarBarToken].includes(n.operatorToken.kind)) {
        owner.features.push("fallback");
      }
      if (ts.isIfStatement(n) || ts.isConditionalExpression(n) || ts.isCaseClause(n)) owner.branches++;
    }
    const kind = testCall(n) || label(n);
    if (kind) {
      const name = nameOf(n, kind);
      const start = n.getStart(tree);
      const signatureEnd = n.body?.getStart?.(tree) ?? n.initializer?.getStart(tree) ?? n.end;
      const signature = source.slice(start, signatureEnd).trim();
      const callable = ts.isFunctionLike(n) && !!n.body;
      const implemented = callable && (!ts.isBlock(n.body) || n.body.statements.length > 0);
      const features = [];
      if (n.modifiers?.some((m) => m.kind === K.StaticKeyword)) features.push("static");
      if (n.modifiers?.some((m) => m.kind === K.AsyncKeyword)) features.push("async");
      if (kind === "test" && /\.(skip|todo|fails)\b/.test(n.expression.getText())) features.push("conditional");
      const symbol = {
        name, kind, qualified: [...scopes.map((s) => s.name), name].join("."),
        line: tree.getLineAndCharacterOfPosition(start).line + 1,
        end: tree.getLineAndCharacterOfPosition(n.end).line + 1,
        hash: digest(source.slice(start, n.end)), ast: fingerprint(n, tree),
        body: fingerprint(n, tree, n.name), signature: callable ? signature : name,
        public: hasExport(n) || !!(owner?.public && owner.kind === "class" &&
          !n.modifiers?.some((m) => m.kind === K.PrivateKeyword || m.kind === K.ProtectedKeyword) &&
          !name.startsWith("#")),
        unit: implemented && (kind !== "callback" || ts.isBlock(n.body) || ts.isCallExpression(n.body)),
        test: kind === "test", calls: [], features, branches: 0,
      };
      scopes.push(symbol);
      symbols.push(symbol);
    }
    ts.forEachChild(n, visit);
    if (kind) {
      const symbol = scopes.pop();
      if (owner?.kind === "test") owner.calls.push(...symbol.calls);
      symbol.calls = sorted(symbol.calls);
      symbol.features = sorted(symbol.features);
    }
  }
  visit(tree);
  for (const symbol of symbols) if (exported.has(symbol.qualified)) symbol.public = true;
  return { symbols, ast: fingerprint(tree, tree), imports: sorted(imports), dynamic };
}

// Keep transitive platform imports in the invalidation graph even when they do
// not define memory contracts. Stream a single file at a time to bound memory.
const roots = new Set(seeds);
const queue = new Set(seeds);
for (const file of queue) {
  const bytes = fs.readFileSync(file);
  const source = bytes.toString("utf8");
  const hash = digest(bytes);
  const full = roots.has(file);
  const result = full ? describe(file, source) : {
    symbols: [], ast: hash, dynamic: /\b(?:import|require)\s*\(\s*[^"'\s]/.test(source),
    imports: fileTypes.test(file) ?
      sorted(ts.preProcessFile(source, true, true).importedFiles.map((m) => m.fileName)) : [],
  };
  const dependencies = [];
  for (const specifier of result.imports) {
    const target = resolve(file, specifier);
    if (target) {
      dependencies.push(target);
      queue.add(target);
    } else if (/^(?:\.|@?openclaw\/)/.test(specifier)) result.dynamic = true;
  }
  const row = { file, hash, ...result, dependencies: sorted(dependencies), analysis: full ? "ast" : "dependency" };
  fs.writeSync(1, JSON.stringify(row) + "\n");
}
