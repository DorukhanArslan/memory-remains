import { readFileSync, writeFileSync } from "node:fs";
import { createTestPluginApi } from "openclaw/plugin-sdk/plugin-test-api";
import { it, vi } from "vitest";
import plugin from "./index.js";

// Keep the registered plugin and its two-stage routing real. Supply the host, one
// curated note and a deterministic agent response at their normal boundaries.
const trace = vi.hoisted(() => ({ calls: [] as unknown[], summary: "", remember: false }));
vi.mock("./recall.js", () => ({
  maybeResolveActiveRecall: async ({ query, searchQuery, config, conversationRecall }) => {
    trace.calls.push(["helper", query, searchQuery, config.toolsAllow]);
    if (trace.remember) trace.calls.push(["scope", conversationRecall]);
    return { status: "ok", summary: trace.summary };
  },
}));
vi.mock("openclaw/plugin-sdk/agent-runtime", () => ({
  DEFAULT_PROVIDER: "offline",
  parseModelRef: () => ({ provider: "offline", model: "fixture" }),
  resolveAgentEffectiveModelPrimary: () => undefined,
  resolveDefaultModelForAgent: () => { throw new Error("Unexpected model discovery"); },
  resolveAgentDir: () => "/synthetic/agent",
  resolveAgentWorkspaceDir: () => "/synthetic/workspace",
}));
vi.mock("openclaw/plugin-sdk/memory-core-host-runtime-core", () => ({
  resolveRememberAcrossConversations: () => trace.remember,
}));
vi.mock("openclaw/plugin-sdk/memory-host-core", () => ({
  getMemoryCapabilityRegistration: () => ({
    pluginId: "memory-core",
    capability: {
      deterministicRecallToolName: "memory_search",
      supportsPrivateTranscriptRecall: true,
      recallToolNames: ["memory_search", "memory_get"],
    },
  }),
}));
vi.mock("openclaw/plugin-sdk/memory-host-search", () => ({
  getActiveMemorySearchManager: async () => ({
    manager: {
      search: async (query, options) => {
        if (!options.lexicalOnly) throw new Error("Expected a local lookup");
        trace.calls.push(["search", query]);
        return [];
      },
      listTriggerCandidates: async () => [{
        path: "MEMORY.md", startLine: 1, endLine: 1, source: "memory", score: 0,
        snippet: "Choose an aisle seat.", triggers: "boarding",
      }],
    },
  }),
}));
vi.mock("openclaw/plugin-sdk/memory-core-host-engine-storage", () => ({
  isAutomaticMemoryEntryEligible: () => true,
  stripMemoryAnnotationCarriers: text => text,
}));

async function invoke(row) {
  trace.remember = row.remember === true;
  const config = { plugins: {
    slots: { memory: "memory-core" }, entries: { "active-memory": { config: row.config } },
  }};
  const on = vi.fn();
  const api = createTestPluginApi({ id: "active-memory", config, pluginConfig: row.config, on });
  const entry = { sessionId: "fixture", updatedAt: 1, modelSelectionLocked: row.locked };
  Object.assign(api.runtime, {
    config: { current: () => config },
    agent: {
      resolveCliBackendDispatchEligibilityAsync: async () => undefined,
      runEmbeddedAgent: async () => { throw new Error("Unexpected model dispatch"); },
      session: {
        resolveStorePath: () => "/synthetic/sessions",
        getSessionEntryAsync: async () => entry,
        prepareSessionEntryPatch: async params => {
          Object.assign(entry, await params.prepare(entry, { existingEntry: entry }));
          return entry;
        },
      },
    },
    state: { openKeyedStore: () => ({ lookup: async () => ({ disabled: row.disabled }) }) },
  });
  plugin.register(api);
  const hook = on.mock.calls.find(([name]) => name === "before_prompt_build")![1];
  trace.calls = [];
  trace.summary = row.summary;
  const result = await hook(
    { prompt: "Synthetic host envelope", currentUserMessage: row.message, messages: row.history },
    {
      agentId: "main", sessionKey: row.session, sessionId: "fixture", trigger: row.trigger,
      messageProvider: "webchat", inputProvenance: row.provenance,
      toolAuthority: {
        fingerprint: "test", allows: name => row.tools.includes(name), assertActive() {},
      },
    },
  );
  return [trace.calls, result?.prependContext ?? null];
}

it("observes the registered Active Memory hook without starting a model", async () => {
  const root = process.env.ACTIVE_HOOK_DIR!;
  const observations = [];
  for (const row of JSON.parse(readFileSync(root + "/hook-inputs.json", "utf8"))) {
    observations.push(await invoke(row));
  }
  writeFileSync(root + "/hook-outputs.json", JSON.stringify(observations));
});
