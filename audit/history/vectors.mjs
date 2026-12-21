// Exercise the portable binary64 fallback with its real SQL scanner and projection.
import { DatabaseSync } from "node:sqlite";
import path from "node:path";
import { pathToFileURL } from "node:url";

const load = name => import(pathToFileURL(path.resolve(name + ".ts")));
const memory = name => load("extensions/memory-core/src/memory/" + name);
const { encodeMemoryEmbedding } = await load("packages/memory-host-sdk/src/host/embedding-vector");
const { createEmbeddingScorer } = await memory("manager-search-scorer");
const { buildMemorySourceFilter } = await memory("source-filter");
const { searchVector, searchChunksByEmbedding } = await memory("manager-search-vector");

function vector(items) {
  return items.map(item => {
    if (typeof item === "number") return item;
    if (item.special === "nan") return NaN;
    throw Error("Unknown vector fixture coordinate");
  });
}

async function observe(input, index) {
  if (input.kind === "cosine") {
    const score = createEmbeddingScorer(vector(input.a))(encodeMemoryEmbedding(vector(input.b)));
    return Number.isFinite(score) ? score : { number: String(score) };
  }
  if (input.backend !== "scan") throw Error("Unsupported vector backend");
  const filename = input.externalDuringScan ? path.join(process.env.HOME, index + ".sqlite") : ":memory:";
  const db = new DatabaseSync(filename);
  let writer;
  const scanned = [];
  const track = input.observe || input.externalDuringScan || input.mutateAfterBatch ||
    input.abortAfterBatch || input.preAborted;
  const table = track ? "fixture" : "memory_index_chunks";
  const controller = new AbortController();
  const cancellation = new Error("fixture vector scan cancelled");
  const seed = (owner, row) => {
    const bytes = row.embeddingBytesHex ? Buffer.from(row.embeddingBytesHex, "hex") :
      encodeMemoryEmbedding(vector(row.embedding));
    owner.prepare("INSERT OR REPLACE INTO " + table +
      " (rowid,id,path,source,start_line,end_line,model,text,embedding) VALUES (?,?,?,?,?,?,?,?,?)")
      .run(BigInt(row.rowid),row.id,row.path,row.source,row.startLine,row.endLine,row.model,row.text,bytes);
  };
  try {
    if (input.encoding && !["UTF-8", "UTF-16le", "UTF-16be"].includes(input.encoding)) {
      throw Error("Unknown database encoding");
    }
    if (input.encoding) db.exec("PRAGMA encoding='" + input.encoding + "'");
    if (input.externalDuringScan) db.exec("PRAGMA journal_mode=WAL");
    db.exec("CREATE TABLE " + table + " (id TEXT PRIMARY KEY, path TEXT, source TEXT, " +
      "start_line INTEGER, end_line INTEGER, model TEXT, text TEXT, embedding BLOB) STRICT");
    for (const row of input.rows) seed(db,row);
    if (input.externalDuringScan) writer = new DatabaseSync(filename);
    let changed = false;
    if (track) {
      db.function("tap", { useBigIntArguments: true }, (id, bytes) => {
        scanned.push(String(id));
        if (writer && !changed) {
          for (const row of input.externalDuringScan.replaceRows) seed(writer, row);
          changed = true;
        }
        if (scanned.length === 256 && (input.mutateAfterBatch || input.abortAfterBatch)) {
          setImmediate(() => {
            for (const row of input.mutateAfterBatch?.replaceRows ?? []) seed(db,row);
            if (input.abortAfterBatch) controller.abort(cancellation);
            changed = true;
          });
        }
        return bytes;
      });
      db.exec("CREATE VIEW memory_index_chunks AS SELECT rowid AS rowid,id,path,source," +
        "start_line,end_line,model,text,tap(rowid,embedding) AS embedding FROM fixture");
    }
    if (input.preAborted) controller.abort(cancellation);
    const args = {
      providerModel: input.providerModel, providerModelAliases: input.providerModelAliases,
      signal: controller.signal, queryVec: vector(input.queryVec), limit: input.limit,
      snippetMaxChars: input.snippetMaxChars,
    };
    let value;
    try {
      value = { rows: await searchVector({
        ...args, sourceFilterVec: buildMemorySourceFilter("c", input.sources ?? []),
        ensureVectorReady: async () => false,
        runFallback: () => searchChunksByEmbedding({
          ...args, db, sourceFilter: buildMemorySourceFilter(undefined,input.sources ?? []),
        }),
      }) };
    } catch (error) {
      if (error !== cancellation) throw error;
      value = { rows: null, aborted: error.message };
    }
    if (track) Object.assign(value,{ scanned, changed });
    if (writer) value.external = writer.prepare("SELECT id,text FROM fixture ORDER BY rowid").all();
    return value;
  } finally {
    writer?.close();
    db.close();
  }
}

let source = "";
for await (const chunk of process.stdin) source += chunk;
const observations = {};
for (const [index, row] of JSON.parse(source).entries()) {
  observations[row.id] = await observe(row.input,index);
}
process.stdout.write(JSON.stringify({ sqlite: process.versions.sqlite, observations }));
