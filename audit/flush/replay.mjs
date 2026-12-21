// Load the pinned owners directly through the checkout's tsx loader.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const load = (name) => import(pathToFileURL(resolve(name + ".ts")).href);
const reply = "src/auto-reply/reply/";
const gates = await load(reply + "memory-flush");
const { runMemoryFlushIfNeeded } = await load(reply + "agent-runner-memory");
const { normalizeUsage } = await load("src/agents/usage");
const { estimateContextTokensFromSessionTranscript, readPreflightTranscriptContextMessages } = await load(
  reply + "agent-runner-memory-transcript-context",
);
const { shouldEstimatePreflightTranscript } = await load(reply + "agent-runner-memory-runtime");
const { resolveEffectiveCompactionReserveTokens } = await load("src/agents/agent-compaction-constants");
const { resolveFreshSessionTotalTokens } = await load("src/config/sessions/types");
const { buildMemoryFlushPlan } = await load("extensions/memory-core/src/flush-plan");
const { resolveCronStyleNow } = await load("src/agents/current-time");
const { resolveUserTimeFormat } = await load("src/agents/date-time");
const { setRuntimeConfigSnapshot } = await load("src/config/config");
const { registerMemoryCapability } = await load("src/plugins/memory-state");
const { createEmptyPluginRegistry } = await load("src/plugins/registry-empty");
const { setActivePluginRegistry } = await load("src/plugins/runtime");

const inputs = JSON.parse(readFileSync(0, "utf8"), (_, value) =>
  value?.number ? Number(value.number) : value,
);
const owner = "agent:main:main";
const clockFormat = resolveUserTimeFormat(undefined);
if (clockFormat !== "24" || Intl.DateTimeFormat().resolvedOptions().timeZone !== "Pacific/Honolulu") {
  throw new Error("Replay requires the specified host clock and timezone");
}
let nowMs;
let plan;
let observedWindow;
setRuntimeConfigSnapshot({});
setActivePluginRegistry(createEmptyPluginRegistry());
registerMemoryCapability("memory-core", {
  flushPlanResolver(params) {
    observedWindow = params.contextWindowTokens;
    plan = buildMemoryFlushPlan({ ...params, nowMs });
    return plan;
  },
});

async function runtime(x) {
  nowMs = x.now;
  plan = undefined;
  observedWindow = undefined;
  const cfg = {
    agents: { defaults: { userTimezone: x.zone, compaction: { memoryFlush: x.settings } } },
    models: { providers: { anthropic: { models: [{ id: "claude", contextTokens: x.window }] } } },
  };
  setRuntimeConfigSnapshot(cfg);
  const sessionId = "flush-audit";
  const followupRun = {
    prompt: x.prompt,
    run: { sessionId, sessionKey: owner, provider: "anthropic", model: "claude", agentId: "main" },
  };
  // Abort before preparation can touch a workspace or execute a model.
  const admitted = new Error("Reached flush admission");
  let started = false;
  try {
    const result = await runMemoryFlushIfNeeded({
      cfg,
      followupRun,
      defaultModel: "claude",
      sessionEntry: { sessionId, ...x.entry },
      agentHarnessId: "openclaw",
      recoveryContextTokenBudget: x.recovery,
      replyOperation: {
        setPhase(phase) {
          if (phase !== "memory_flushing") throw new Error("Unexpected phase " + phase);
          throw admitted;
        },
      },
    });
    if (result.outcome !== "skipped") throw new Error("Unexpected runtime outcome");
  } catch (error) {
    if (error !== admitted) throw error;
    started = true;
  }
  if (observedWindow !== (x.recovery ?? x.window) || !plan) {
    throw new Error("The selected plugin did not receive the expected model window");
  }
  return { started, path: plan.relativePath };
}

async function observe({ operation, input: x }) {
  switch (operation) {
    case "reserve":
      return resolveEffectiveCompactionReserveTokens(x);
    case "threshold":
      return gates.resolveCompactionThreshold(x);
    case "gate":
      return gates.shouldRunPreflightCompaction(x);
    case "snapshot": {
      const fresh = resolveFreshSessionTotalTokens(x.entry);
      return {
        fresh: fresh ?? null,
        read: shouldEstimatePreflightTranscript(x.entry, x.sessionKey, "openclaw", fresh),
      };
    }
    case "prompt":
      return gates.estimatePromptTokensForMemoryFlush(x.prompt) ?? null;
    case "no-store": {
      const scope = { agentId: "main", sessionId: "flush-audit", sessionKey: owner };
      const estimate = gates.estimatePromptTokensForMemoryFlush(x.prompt);
      const context = await estimateContextTokensFromSessionTranscript(
        { ...scope, contextWindowTokens: x.window },
        { turnTainted: true },
      );
      return {
        context: context?.contextTokens ?? null,
        estimate,
        projected: gates.resolveProjectedPromptTokens(undefined, estimate, context),
      };
    }
    case "usage": {
      const usage = normalizeUsage({ input: x.input, output: x.output });
      const context = await estimateContextTokensFromSessionTranscript(
        { sessionId: "flush-audit", agentId: "main", contextWindowTokens: x.window },
        { usage: { promptTokens: usage.input, outputTokens: usage.output, trailingMessages: x.trailing } },
      );
      if (!context) throw new Error("A supplied provider anchor failed to project");
      return gates.resolveProjectedPromptTokens(
        undefined, gates.estimatePromptTokensForMemoryFlush(x.prompt), context,
      );
    }
    case "clock":
      return resolveCronStyleNow({ agents: { defaults: { userTimezone: x.zone } } }, x.now);
    case "runtime":
      return runtime(x);
    default:
      throw new Error("Unexpected operation " + operation);
  }
}
// Diagnose the no-store fixture without recording any local paths.
try {
  const rows = await readPreflightTranscriptContextMessages({
    sessionId: "flush-audit", agentId: "main", sessionKey: owner,
  });
  process.stderr.write("No-store transcript size " + rows.length + "\n");
} catch (error) {
  if (error.name !== "SessionTranscriptStorageUnavailableError") throw error;
  process.stderr.write("No-store reader error " + error.name + "\n");
}
const observations = {};
for (const row of inputs) {
  // Deliberately invalid low-level arguments can raise or produce non-finite numbers.
  try {
    observations[row.id] = { value: await observe(row) };
  } catch (error) {
    if (row.scope !== "invalid" || row.operation === "runtime") throw error;
    observations[row.id] = { error: error.name, message: error.message };
  }
}
process.stdout.write(JSON.stringify(observations, (_, value) =>
  typeof value === "number" && !Number.isFinite(value) ? { number: String(value) } : value,
));
