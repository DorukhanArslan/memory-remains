// Load complete, unmodified TS modules from a disposable Git source snapshot.
// Named imports are resolved lazily. An unavailable accessed import is fatal.
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const sources = {};
const modules = new Map();

function resolve(parent, name) {
  const target = name.startsWith(".")
    ? path.join(path.dirname(parent), name.replace(/\.js$/, ".ts"))
    : name.replace(/^@openclaw\/([\w-]+)\/(.*)$/, "packages/$1/src/$2.ts");
  assert.match(target, /^(src|packages)\/[\w./-]+\.ts$/);
  assert.ok(!target.includes(".."));
  return target;
}

function load(file) {
  if (modules.has(file)) return modules.get(file);
  const source = fs.readFileSync(file, "utf8");
  sources[file] = crypto.createHash("sha256").update(source).digest("hex");
  const result = ts.transpileModule(source, {
    fileName: file, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  assert.deepEqual(result.diagnostics, []);
  const exports = {};
  modules.set(file, exports);
  function dependency(name) {
    if (name === "node:crypto") return crypto;
    const getModule = () => load(resolve(file, name));
    return new Proxy({}, {
      get(_, key) {
        const imported = getModule();
        if (!(key in imported)) throw Error("Unknown import " + name + "." + String(key));
        return imported[key];
      },
      ownKeys() { return Reflect.ownKeys(getModule()); },
      getOwnPropertyDescriptor(_, key) {
        const descriptor = Object.getOwnPropertyDescriptor(getModule(), key);
        return descriptor && { ...descriptor, configurable: true };
      },
    });
  }
  new Function("exports", "require", result.outputText)(exports, dependency);
  return exports;
}

const { buildSessionResetBoundaryEvent } = load("src/config/sessions/session-reset-boundary-event.ts");
const { buildSessionContext } = load("packages/agent-core/src/harness/session/session.ts");
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const observations = {};
for (const [key, steps] of Object.entries(cases)) {
  const events = [];
  observations[key] = steps.map(({ added, request, at }) => {
    events.push(...added);
    const before = JSON.stringify(events);
    const { timestamp, ...boundary } = buildSessionResetBoundaryEvent({ events, ...request });
    assert.equal(new Date(timestamp).toISOString(), timestamp);
    assert.equal(JSON.stringify(events), before);
    assert.equal(boundary.parentId, events.at(-1)?.id ?? null);
    assert.equal(boundary.id, request.boundaryId);
    events.push({ ...boundary, timestamp: at });
    const { messages } = buildSessionContext(events);
    return {
      boundary,
      visible: messages.map(({ role, content }) => [role, content]),
      eventIds: events.map(row => row.id),
    };
  });
}
console.log(JSON.stringify({ node: process.version, typescript: ts.version, sources, observations }));
