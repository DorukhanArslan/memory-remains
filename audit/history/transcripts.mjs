// Read JSONL through the pinned host and request the historical prefix lengths.
import path from "node:path";
import { pathToFileURL } from "node:url";

const load = file => import(pathToFileURL(path.resolve(file)));
const { buildSessionEntry, streamSessionEntry } =
  await load("src/plugin-sdk/memory-core-host-engine-sessions.ts");
const { resolveSessionResetRecallCutoff } =
  await load("packages/memory-host-sdk/src/host/session-reset-recall.ts");
const { readSessionResetRecallCutoffMetadata } =
  await load("extensions/memory-core/src/session-reset-recall-metadata.ts");

async function run({ file, input }) {
  const resolvedResetCutoff = input.resetEvents ?
    resolveSessionResetRecallCutoff(input.resetEvents) : null;
  if (input.resetOnly) return { resolvedResetCutoff };
  const options = {
    sessionKind: input.sessionKind ?? "unknown",
    generatedByDreamingNarrative: input.generatedByDreamingNarrative ?? false,
    generatedByCronRun: input.generatedByCronRun ?? false,
  };
  const observed = [];
  const value = await buildSessionEntry(file, {
    ...options,
    onTranscriptMessage: (message, at) => observed.push({ message, at }),
  });
  if (!value || value.absPath !== file) throw Error("Inconsistent transcript identity");
  const prefixHashChecks = [];
  for (const prefixLineCount of [-1, 0, value.lineMap.length, value.lineMap.length + 1]) {
    const summary = await streamSessionEntry(file, options, { prefixLineCount });
    if (!summary) throw Error("Incomplete prefix probe");
    prefixHashChecks.push(summary.prefixHash === value.hash);
  }
  const entry = {
    content: value.content,
    lineMap: value.lineMap,
    messageTimestampsMs: value.messageTimestampsMs,
    lineProvenance: value.lineProvenance,
    hash: value.hash,
    sessionKind: value.sessionKind,
    generatedByDreamingNarrative: value.generatedByDreamingNarrative ?? false,
    generatedByCronRun: value.generatedByCronRun ?? false,
    resetRecallCutoff: readSessionResetRecallCutoffMetadata(value),
  };
  return { entry, observed, prefixHashChecks, resolvedResetCutoff };
}

const results = {};
let input = "";
for await (const chunk of process.stdin) input += chunk;
for (const row of JSON.parse(input)) {
  results[row.id] = await run(row);
}
process.stdout.write(JSON.stringify(results));
