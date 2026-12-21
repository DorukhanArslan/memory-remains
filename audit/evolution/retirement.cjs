// Read-only cross-product compatibility check. The main retirement scanner receives
// synthetic regular file entries in memory and has no filesystem mutation adapter.
const fs = require("node:fs");
const path = require("node:path");
const { createRequire } = require("node:module");
const { source, select, load } = require("./source.cjs");
const base = "extensions/memory-core/src/migration/";
const lock = path.resolve(process.argv[5], "package-lock.json");
const dependency = JSON.parse(fs.readFileSync(lock, "utf8")).packages["node_modules/typebox"];
const version = JSON.parse(source("extensions/memory-core/package.json")).dependencies.typebox;
const prefix = "  typebox@" + version + ":\n    resolution: {integrity: ";
if (dependency.version !== version || !source("pnpm-lock.yaml").includes(prefix + dependency.integrity + "}")) {
  throw new Error("TypeBox version or archive differs from the selected OpenClaw dependency");
}
const packageRequire = createRequire(lock);
const checker = load([source(base + "retired-memory-json.ts")], (name) => {
  if (name === "typebox" || name === "typebox/value") return packageRequire(name);
  throw new Error("Unexpected dependency " + name);
});
const { retiredMemoryFiles } = load([
  'const path = require("node:path"), {createHash} = require("node:crypto");',
  select(base + "doctor-host-event-sources.ts", ["legacyMemoryHostEventPatterns", "legacyMemoryHostEventParser"]),
  select(base + "doctor-retired-memory-files.ts", ["sources", "parseEvent", "corpus", "digest", "retiredMemoryFiles"])
], (name) => {
  if (name === "./retired-memory-json.js") return checker;
  if (name === "node:path" || name === "node:crypto") return require(name);
  throw new Error("Unexpected dependency " + name);
});

const data = JSON.parse(fs.readFileSync(0, "utf8"));
async function run() {
  const result = { typebox: version };
  for (const [label, files] of Object.entries(data)) {
    const found = await retiredMemoryFiles({
      async list(dir) {
        return Object.keys(files)
          .filter(file => path.posix.dirname(file) === dir)
          .map(file => ({name: path.posix.basename(file), isFile: true, isSymbolicLink: false, nlink: 1}));
      },
      async read(file) { return {buffer: Buffer.from(files[file], "utf8")}; }
    });
    result[label] = found.map(file => file.relative).sort();
  }
  process.stdout.write(JSON.stringify(result));
}
run().catch((error) => {console.error(error); process.exitCode = 1;});
