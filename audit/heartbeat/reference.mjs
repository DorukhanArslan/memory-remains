// Run via stdin, with the verified upstream checkout as the current directory.
import { markInterruptedStartupRun } from "./src/cron/service/startup-run-repair.ts";
import { recomputeJobNextRunAtMs } from "./src/cron/service/jobs-scheduling.ts";
import { executeJobCore } from "./src/cron/service/timer-execution.ts";
import { isRunnableJob } from "./src/cron/service/timer-runnable.ts";
import { isCronExecutionIdle } from "./src/cron/execution-idle.ts";
import { createReplyOperation } from "./src/sessions/session-controller.operation.ts";

const now = 1794182400000;
const key = "agent:main:heartbeat";
const job = {
  id: "fixture", name: "report", agentId: "main", enabled: true, idleOnly: true,
  createdAtMs: now - 60000, updatedAtMs: now - 60000,
  schedule: { kind: "every", everyMs: 60000 },
  sessionTarget: "session:" + key, sessionKey: key, wakeMode: "now",
  payload: {kind: "agentTurn", message: "Check report."},
  delivery: {mode: "announce", target: "owner"}, state: {nextRunAtMs: now},
};
const state = {deps: {
  nowMs: () => now, defaultAgentId: "main", log: {warn() {}},
  isExecutionIdle: job => isCronExecutionIdle({}, job, "main"),
}};
const idle = () => state.deps.isExecutionIdle(job);
const runnable = (job, nowMs) => isRunnableJob({job, nowMs});
const before = idle();
const sibling = createReplyOperation({sessionKey:"agent:main:dm:sibling", sessionId:"fixture", resetTriggered:false});
let during, deferred;
try {
  during = idle();
  deferred = await executeJobCore(state, job, undefined, { migrationPending: false });
} finally {
  sibling.complete();
}
const after = idle();
const retry = structuredClone(job);
retry.state.admissionDeferred = {sinceMs: now, retryAtMs: now+30000, attempts: 1, reason: deferred.summary};
const allowed = [runnable(job,now-1),runnable(job,now),runnable(retry,now+29999),runnable(retry,now+30000)];
job.state.runningAtMs = now;
job.state.runningReceiptId = "open";
allowed.push(runnable(job,now));
markInterruptedStartupRun({state, job, runningAtMs: now, nowMs:now+1000});
recomputeJobNextRunAtMs({state, job, nowMs:now+1000, deferredNotifications: []});
const repaired = Object.fromEntries(["lastRunStatus","lastError","lastDurationMs","lastRunAtMs","lastDelivered","lastDeliveryStatus","nextRunAtMs"].map(k=>[k,job.state[k]]));
process.stdout.write(JSON.stringify({idle:[before,during,after],deferred,allowed,repaired}),()=>process.exit(0));
