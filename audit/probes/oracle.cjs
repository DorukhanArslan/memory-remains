// Execute selected OpenClaw source modules in a fresh Node process. Resolve named
// dependencies lazily so unrelated gateway adapters need no installation.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const root = fs.realpathSync(process.argv[2]);
const loaded = new Map();
const core = "extensions/memory-core/src/";
const toolSource = core + "memory-tool-contract.ts";

function markdown() {
  const declared = JSON.parse(fs.readFileSync(path.join(root, "extensions/memory-core/package.json"), "utf8"));
  const lock = require("./package-lock.json").packages;
  if (declared.dependencies?.["markdown-it"] !== lock["node_modules/markdown-it"].version) {
    throw new Error("Review the Markdown parser version for this reference");
  }
  const pnpm = fs.readFileSync(path.join(root, "pnpm-lock.yaml"), "utf8");
  for (const [key, record] of Object.entries(lock)) {
    if (!key) continue;
    const name = path.basename(key);
    if (!pnpm.includes(name + "@" + record.version + ":") || !pnpm.includes(record.integrity)) {
      throw new Error("Review dependency identity for " + name);
    }
  }
  return require("markdown-it");
}

function dependency(parent, specifier) {
  if ([
    "node:crypto", "node:path", "node:fs/promises", "node:fs", "node:util",
    "node:util/types", "node:os", "node:async_hooks", "node:diagnostics_channel",
  ].includes(specifier)) {
    return require(specifier);
  }
  if (specifier.startsWith(".")) {
    return load(path.join(path.dirname(parent), specifier.replace(/\.js$/, ".ts")));
  }
  if (specifier.startsWith("openclaw/plugin-sdk/")) {
    return load("src/" + specifier.slice("openclaw/".length) + ".ts");
  }
  if (specifier === "@openclaw/normalization-core") {
    return load("packages/normalization-core/src/index.ts");
  }
  const pkg = /^@openclaw\/([\w-]+)\/(.+)$/.exec(specifier);
  if (pkg) return load(`packages/${pkg[1]}/src/${pkg[2]}.ts`);
  throw new Error("Unsupported import " + specifier + " in " + parent);
}

function load(filename) {
  if (loaded.has(filename)) return loaded.get(filename);
  const absolute = fs.realpathSync(path.resolve(root, filename));
  if (!absolute.startsWith(root + path.sep)) throw new Error("Source outside reference");
  let source = fs.readFileSync(absolute, "utf8");
  // Expose the production source-list builder without a live agent configuration.
  if (filename === toolSource) source += "\nexport { resolveMemorySourceContract };\n";
  if (filename === core + "standing-intents-tool.ts") source += "\nexport { parseExpiry };\n";
  const compiled = ts.transpileModule(source, {
    fileName: filename,
    compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2023, esModuleInterop: true,
    },
    reportDiagnostics: true,
  });
  if (compiled.diagnostics?.length) throw new Error("Cannot transpile " + filename);
  const exports = {};
  loaded.set(filename, exports);
  try {
    const requireLazy = (specifier) => {
      if (specifier === "markdown-it") return markdown();
      return new Proxy({}, {
        ownKeys() {
          return Reflect.ownKeys(dependency(filename, specifier));
        },
        getOwnPropertyDescriptor(_object, key) {
          const desc = Object.getOwnPropertyDescriptor(dependency(filename, specifier), key);
          return desc && {...desc, configurable: true};
        },
        get(_object, key) {
          const mod = dependency(filename, specifier);
          if (key !== "__esModule" && !Object.hasOwn(mod, key)) {
            throw new Error(`Missing import ${String(key)} from ${specifier} in ${filename}`);
          }
          return mod[key];
        },
      });
    };
    new Function("exports", "require", compiled.outputText)(exports, requireLazy);
    return exports;
  } catch (err) {
    loaded.delete(filename);
    throw err;
  }
}

async function observe({contract, input: x, source, symbol}) {
  const mod = load(source);
  const fn = mod[symbol];
  switch (contract) {
    case "search-arguments":
      return fn.prepareArguments(x);
    case "search-definition":
    case "get-definition": {
      const sources = mod.resolveMemorySourceContract(x);
      return {name: fn.name, description: fn.describe(sources), parameters: fn.parameters};
    }
    case "recall-prompt":
      return fn({...x, availableTools: new Set(x.availableTools)});
    case "search-unavailable":
      return fn(x.error, x.options);
    case "hybrid": {
      const merged = await fn(x);
      const selected = mod.selectHybridSearchResults({
        merged, keyword: x.keyword, vectorCandidates: x.vector,
        maxResults: x.maxResults, minScore: x.minScore,
      });
      return {merged, selected};
    }
    case "presentation":
      return [...fn(x.results, x.include).values()];
    case "embedding-bytes":
      return fn(x.text, x.limit);
    case "embedding-order":
      try {
        return {vectors: fn(x, 2, "openai embeddings failed")};
      } catch (err) {
        if (err.code !== "INVALID_EMBEDDING_RESPONSE") throw err;
        return {error: err.code, message: err.message};
      }
    case "origin":
      return fn(x.message, x.turnOrigin);
    case "timestamp":
      return fn(x.record, x.message);
    case "artifact-path":
      return fn(x) ?? null;
    case "dream-policy":
      return fn({cfg: x, pluginConfig: mod.resolveMemoryDreamingPluginConfig(x)});
    case "forget":
      return fn({
        ...x,
        entryKeys: new Set(x.entryKeys),
        sessionIds: new Set(x.sessionIds),
        corpusSnippets: new Set(x.corpusSnippets),
      });
    case "chunks":
      return fn(x.text, x.options);
    case "intent-expiry":
      try {
        return {expiresAt: fn(x.expiresAt, x.nowMs)};
      } catch (err) {
        if (!err.message.startsWith("expiresAt must be")) throw err;
        return {error: err.message};
      }
    case "embedding-split": {
      const calls = [], successes = [];
      try {
        const result = await fn({
          items: x.items,
          run: async items => {
            calls.push(items.length);
            if (items.length > x.cap) throw new Error(x.message);
            return items;
          },
          onSuccess: items => successes.push(items.length),
          waitForRetry: async () => { throw new Error("Unexpected timed retry"); },
        });
        return {result, calls, successes};
      } catch (err) {
        if (err.message !== x.message) throw err;
        return {error: err.message, calls, successes};
      }
    }
    case "intent-match": {
      const prepared = mod.prepareStandingIntentMatch({prompt: x.prompt});
      return !!prepared && fn(x.keyword, new Set(prepared.promptTokens), prepared.promptText);
    }
    case "dream-dedupe":
      return fn(x.entries, x.threshold);
    case "contamination":
      return fn(x.snippet, {allowTranscriptTurnSnippet: x.allowTranscriptTurnSnippet});
    case "promotion-text":
      return fn(x.text, x.maxTokens);
    default:
      return fn(x);
  }
}

async function main() {
  const output = [];
  for (const row of JSON.parse(fs.readFileSync(0, "utf8"))) {
    try {
      const value = await observe(row);
      if (value === undefined) throw new Error("Unexpected undefined result");
      // The observation boundary is JSON. Reject lossy non-finite serialization.
      const json = JSON.stringify(value, (_key, v) => {
        if (typeof v === "number" && !Number.isFinite(v)) throw new Error("Non-finite output");
        return v;
      });
      output.push({id: row.id, value: JSON.parse(json)});
    } catch (err) {
      output.push({id: row.id, error: String(err).replaceAll(root, "<upstream>")});
    }
  }
  process.stdout.write(JSON.stringify(output));
}
main().catch((err) => {
  process.stderr.write(String(err));
  process.exitCode = 1;
});
