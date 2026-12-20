// Fixed-source probe for the SQLite unicode61 projection boundary. No reimplementation
// of matching, coverage or UTF-16 handling. The caller supplies already matched rows.
const { readFileSync } = require("node:fs");
const {select, source, mode, load} = require("./source.cjs");
const directory = "extensions/memory-core/src/memory/";
const snippets = [
  select("packages/normalization-core/src/utf16-slice.ts", [
    "isHighSurrogate", "isLowSurrogate", "sliceUtf16Safe", "truncateUtf16Safe"
  ]),
  select(directory + "manager-search-shared.ts", ["projectMemorySearchRow"])
];
const manager = directory + "manager-search.ts";
if (mode === "head") {
  snippets.push(
    select(directory + "keyword-query.ts", [
      "simpleCaseFold", "UNICODE61_DIACRITIC", "UNICODE61_MARK", "UNICODE61_WORD",
      "foldUnicode61Character", "foldUnicode61Text", "unicode61TokenizerKey",
      "canonicalTermForms", "unicode61SnippetPhrase", "unicode61SnippetQueryPhrases",
      "prepareUnicode61SnippetQuery", "findStrongerUnicode61Window"
    ]),
    select(manager, ["selectKeywordSnippet"]),
    "export {selectKeywordSnippet};"
  );
} else if (!source(manager).includes("Object.assign(projectMemorySearchRow(row, params.snippetMaxChars, score)")) {
  throw new Error("Unexpected historical projection");
}

const api = load(snippets);
const output = JSON.parse(readFileSync(0, "utf8")).map(({text, tokens, lineCount}) => {
  const row = { id: "1", path: "memory/log.md", source: "memory", start_line: 1,
    end_line: lineCount, text };
  const {snippet} = api.projectMemorySearchRow(row, 700, 0);
  if (mode !== "head") return {snippet};
  return api.selectKeywordSnippet(text, snippet, 700, api.prepareUnicode61SnippetQuery(tokens));
});
process.stdout.write(JSON.stringify(output));
