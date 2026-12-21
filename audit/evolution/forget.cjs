// Replay the ordinary note path only. No import markers, Markdown code or
// historical quotation hashes are supplied. Dependencies for unsupported
// branches are deliberately absent and would fail the run if called.
const { readFileSync } = require("node:fs");
const { select, mode, load } = require("./source.cjs");
const parts = [
  select("src/shared/regexp.ts", ["escapeRegExp"]),
  select("src/config/sessions/transcript-file-names.ts", null),
  select("extensions/memory-core/src/memory-forget-content.ts", null),
];
if (mode === "head") {
  parts.push(select("extensions/memory-core/src/session-import-item.ts", [
    "IMPORT_PREFIX", "IMPORT_IDENTITY", "hasSelectedSessionImport", "removeSessionImports"
  ]));
}
const api = load(parts);
const output = JSON.parse(readFileSync(0, "utf8")).map(({content}) =>
  api.scrubMemoryContent({
    content, entryKeys: new Set(), sessionIds: new Set(["target"]),
    corpusSnippets: new Set(), agentId: "main",
  })
);
process.stdout.write(JSON.stringify(output));
