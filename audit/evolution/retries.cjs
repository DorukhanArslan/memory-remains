// Run the versioned memory policy with its own scheduler. Inject a deterministic
// draw and collect the waits without invoking a provider or a system timer.
const { readFileSync } = require("node:fs");
const { load, mode, select, source } = require("./source.cjs");
const dir = "extensions/memory-core/src/memory/";
const scheduler = load([source("packages/retry/src/index.ts")]);
const parts = [
  'const { retryAsync } = require("scheduler");',
  select("packages/normalization-core/src/string-coerce.ts", [
    "normalizeNullableString", "normalizeOptionalString",
  ]),
  select("packages/normalization-core/src/record-coerce.ts", ["isRecord", "asOptionalRecord"]),
];
if (mode !== "pinned") {
  parts.push(select(dir + "manager-embedding-errors.ts", [
    "hasBillingInactiveClassification", "isMemoryEmbeddingBillingInactiveError",
  ]));
}
parts.push(select(dir + "manager-embedding-policy.ts", [
  "RATE_LIMITED_MEMORY_EMBEDDING_ERROR_RE", "RETRYABLE_MEMORY_EMBEDDING_SERVICE_ERROR_RE",
  "RETRYABLE_MEMORY_EMBEDDING_TRANSPORT_ERROR_RE", "SPLITTABLE_MEMORY_EMBEDDING_BATCH_ERROR_RE",
  "SHORT_MEMORY_EMBEDDING_RETRY_BUDGET", "MEMORY_EMBEDDING_RETRY_PROFILES",
  "isInvalidEmbeddingResponse", "embeddingRetryMessage", "resolveMemoryEmbeddingRetryBudget",
  "runMemoryEmbeddingRetryLoop",
]));
const { runMemoryEmbeddingRetryLoop } = load(parts, (dependency) => {
  if (dependency !== "scheduler") throw new Error("Unexpected dependency " + dependency);
  return { retryAsync: scheduler.createRetryRunner({ random: () => 0.5 }) };
});

async function runCase({ failures, profile }) {
  const waits = [];
  let attempts = 0;
  const errors = failures.map(fields =>
    Object.assign(new Error("provider failure"), { embeddingErrorMessage: "provider failure" }, fields)
  );
  try {
    await runMemoryEmbeddingRetryLoop({
      profile,
      async run() {
        const error = errors[attempts++];
        if (error) throw error;
      },
      async waitForRetry(ms) { waits.push(ms); },
    });
    return { attempts, waits, outcome: "success" };
  } catch (error) {
    if (!errors.includes(error)) throw error;
    return { attempts, waits, outcome: "error" };
  }
}

const data = JSON.parse(readFileSync(0, "utf8"));
Promise.all(data.map(runCase))
  .then(result => process.stdout.write(JSON.stringify(result)))
  .catch(error => { console.error(error); process.exitCode = 1; });
