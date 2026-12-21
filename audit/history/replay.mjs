// Run pinned production exports with archived inputs. Loading from cwd keeps
// dependencies owned by the upstream checkout and its frozen workspace lock.
import { pathToFileURL } from "node:url";
import path from "node:path";

const load = (file) => import(pathToFileURL(path.resolve(file)));
const memory = (file) => load("extensions/memory-core/src/memory/" + file + ".ts");
const { prepareSimilarityText } = await memory("tokenize");
const { applyMMRToHybridResults } = await memory("mmr");
const { applyTemporalDecayToHybridResults } = await memory("temporal-decay");
const { prepareExactPathMatcher } = await memory("manager-search");
const { mergeHybridResults, selectHybridSearchResults } = await memory("hybrid");
const { bm25RankToScore, planKeywordSearch } = await memory("keyword-query");
const { bindSqliteFullText } = await load("src/infra/database-engine/sqlite-full-text.ts");
const { chunkMarkdown } = await load("packages/memory-host-sdk/src/host/markdown-chunks.ts");

function sqliteExpression(query, matchAny) {
  const { matchQuery } = planKeywordSearch({ query, matchAny, canonicalVariants: true });
  if (!matchQuery) return null;
  const store = {};
  const index = { store, table: "memory_index_chunks_fts" };
  const raw = bindSqliteFullText(store).match(index, matchQuery).toOperationNode();
  const parameters = raw.parameters.filter((entry) => entry.kind === "ValueNode");
  if (parameters.length !== 1 || typeof parameters[0].value !== "string") {
    throw new Error("SQLite MATCH binding changed");
  }
  return parameters[0].value;
}

const times = (rows) => rows && new Map(Object.entries(rows));

async function observe({ input: data, operation, workspaceDir }) {
  switch (operation) {
    case "fts-query":
      return [sqliteExpression(data.text, false), sqliteExpression(data.text, true)];
    case "tokenization":
      return [...prepareSimilarityText(data.text).tokens];
    case "bm25":
      return bm25RankToScore(typeof data.rank === "number" ? data.rank :
        { nan: NaN, infinity: Infinity, "-infinity": -Infinity }[data.rank]);
    case "mmr":
      return applyMMRToHybridResults(data.items, data.lambda);
    case "temporal-decay":
      return applyTemporalDecayToHybridResults({
        results: data.results, nowMs: data.nowMs,
        sessionSourceMtimes: times(data.sessionSourceMtimes),
        temporalDecay: { enabled: data.enabled, halfLifeDays: data.halfLifeDays },
      });
    case "exact-path-priority":
      return data.paths.map(prepareExactPathMatcher(data.query));
    case "markdown-chunking":
      return chunkMarkdown(data.content ?? String.fromCharCode(...data.contentUnits), data);
    case "hybrid-scoring": {
      const merged = await mergeHybridResults({
        ...data, workspaceDir,
        temporalDecay: { enabled: false, halfLifeDays: 30, ...data.temporalDecay },
        mmr: { enabled: false, lambda: 0.7, ...data.mmr },
        isNonTextMediaPath: data.mediaPaths && ((file) => data.mediaPaths.includes(file)),
        sessionSourceMtimes: times(data.sessionSourceMtimes),
        memorySourceMtimes: times(data.memorySourceMtimes),
      });
      if (data.kind === "merge") return { merged };
      const selected = selectHybridSearchResults({
        merged, keyword: data.keyword, vectorCandidates: data.vector,
        minScore: data.minScore, maxResults: data.maxResults,
      });
      return { merged, selected };
    }
    default:
      throw new Error("Unknown archived operation");
  }
}

const out = {};
let input = "";
for await (const chunk of process.stdin) input += chunk;
for (const row of JSON.parse(input)) out[row.id] = await observe(row);
process.stdout.write(JSON.stringify(out, (_, value) =>
  typeof value === "number" && !Number.isFinite(value) ? { number: String(value) } : value));
