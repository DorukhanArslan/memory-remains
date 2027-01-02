import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { it } from "vitest";
import { normalizePluginConfig } from "./config.js";
import { isAllowedChatId, isEligibleInteractiveSession, resolveChatType } from "./session-policy.js";
import { resolveRecallEscalationDecision } from "./escalation.js";
import { buildSearchQuery, buildQuery, extractRecentTurns } from "./query.js";
import { buildRecallPrompt, buildRecallOutcomePrefix, buildPromptPrefix } from "./prompt.js";
import { buildSubagentRecallResult, readMemoryToolResultEvidence } from "./transcript-result.js";
import { buildCacheKey, shouldCacheResult } from "./recall-state.js";
import { buildTriggerRecallContext, selectStrongTriggerMatches } from "./trigger-recall.js";

it("records pinned Active Memory behavior without a model or an external service", () => {
  const root = process.env.ACTIVE_PROBE_DIR!;
  const fixtures = JSON.parse(readFileSync(root + "/cases.json", "utf8"));
  const decisions = fixtures.messages.map(message =>
    ["escalate", "always", "off"].flatMap(mode => [false, true].map(hasStrongLaneOneHit =>
      resolveRecallEscalationDecision({ mode, message, hasStrongLaneOneHit }))));
  const queries = fixtures.queries.map(row => {
    const config = normalizePluginConfig(row.config);
    const recentTurns = extractRecentTurns(row.history);
    const query = buildQuery({ latestUserMessage: row.message, recentTurns, config });
    const searchQuery = buildSearchQuery({ latestUserMessage: row.message, recentTurns });
    const prompt = buildRecallPrompt({ query, searchQuery, config });
    return [recentTurns, query, searchQuery, createHash("sha256").update(prompt).digest("hex")];
  });
  const sessions = fixtures.sessions.map(ctx => {
    const config = normalizePluginConfig(ctx.config);
    return [isEligibleInteractiveSession(ctx), resolveChatType(ctx) ?? null, isAllowedChatId(config,ctx)];
  });
  const hits = fixtures.triggers.map(row => {
    const entries = row.items.map(([id,excerpt,triggers,eligible,score,projectKeys]) => ({
      reference: {providerId: "markdown", id}, excerpt, score, automaticRecall: {triggers, eligible, projectKeys}
    }));
    const selected = selectStrongTriggerMatches(row.message, entries, row.projects);
    return [selected.map(item => item.reference.id), buildTriggerRecallContext(selected) ?? ""];
  });
  const results = fixtures.results.map(([rawReply, details, resultStatus, toolName]) => {
    const evidence = readMemoryToolResultEvidence({ toolName, result: {details}, isError: false,
      toolsAllow: ["memory_search","memory_get"] });
    const result = buildSubagentRecallResult({ subagentResult: {rawReply, resultStatus, ...evidence},
      elapsedMs: 1, maxSummaryChars: 55 });
    return [result.status, result.summary, shouldCacheResult(result)];
  });
  const keys = fixtures.keys.map(row => buildCacheKey(row));
  const prefixes = [buildPromptPrefix("A & B <example>"), buildRecallOutcomePrefix("unavailable"),
                    buildRecallOutcomePrefix("skipped-no-recall-intent")];
  writeFileSync(root + "/observations.json",JSON.stringify({decisions,queries,sessions,hits,results,keys,prefixes}));
});
