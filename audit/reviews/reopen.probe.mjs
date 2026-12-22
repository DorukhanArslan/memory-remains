// Run this module through "node --import=tsx --input-type=module -e" from the pin.
import fs from "node:fs/promises";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { setRuntimeConfigSnapshot } from "./src/config/config.ts";
import {
  getMemorySearchManager,
  closeAllMemorySearchManagers,
} from "./extensions/memory-core/src/memory/index.ts";
import { runInMemoryTestBackgroundContext } from "./extensions/memory-core/src/memory/background-context.test-support.ts";
import { createMemorySearchTool } from "./extensions/memory-core/src/tools.ts";

const [workspace] = process.argv.slice(1);
const fixture = JSON.parse(await fs.readFile(path.join(workspace, "fixture.json"), "utf8"));
const cfg = {
  plugins: { enabled: false },
  agents: { defaults: { workspace }, entries: { main: { workspace } } },
  memory: { search: { provider: "none", sync: { watch: false } } },
};
setRuntimeConfigSnapshot(cfg);
const context = { cfg, agentId: "main", runInBackgroundContext: runInMemoryTestBackgroundContext };
const open = async () => {
  const { manager, error } = await getMemorySearchManager({ ...context, purpose: "default" });
  if (!manager) throw Error(error || "No search manager");
  return manager;
};
const tool = createMemorySearchTool({
  ...context,
  config: cfg,
  agentSessionKey: "agent:main:dm:fixture",
});
const read = async (mgr) => {
  const observations = {};
  for (const [name, args] of Object.entries(fixture.queries)) {
    const { details } = await tool.execute(name, tool.prepareArguments(args));
    if (!Array.isArray(details.results) || details.disabled || details.unavailable)
      throw Error(JSON.stringify(details));
    const { results, stale, warning, action } = details;
    observations[name] = { results, stale, warning, action };
  }
  const { dirty, lastSyncError } = await mgr.statusAsync({ includeCounts: false });
  return { dirty, lastSyncError, queries: observations };
};
const result = {};
const note = path.join(workspace, "memory/note.md");
const setNote = async (key, time) => {
  await fs.writeFile(note, fixture[key]);
  await fs.utimes(note, time, time);
};
const exec = async (manager, sql) => {
  const db = new DatabaseSync((await manager.statusAsync({ includeCounts: false })).dbPath);
  try {
    db.exec(sql);
  } finally {
    db.close();
  }
};
const bounded = (promise, label) => {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error(label)), 45000);
    }),
  ]).finally(() => clearTimeout(timer));
};
try {
  await setNote("before", fixture.mtime);
  const initial = await open();
  await initial.sync({ force: true, reason: "audit-retrieval" });
  result.first = await read(initial);
  await closeAllMemorySearchManagers();
  const control = await open();
  result.reopenedUnchanged = await read(control);
  await control.sync({ reason: "audit-unchanged-reconcile" });
  result.unchangedSettled = await read(control);
  await closeAllMemorySearchManagers();
  await setNote("after", fixture.mtime + 60);
  const manager = await open();
  result.reopenedChanged = await read(manager);
  const refusal =
    "CREATE TRIGGER refusal BEFORE INSERT ON memory_index_chunks BEGIN SELECT RAISE(ABORT,'fixture publication refused'); END;";
  await exec(manager, refusal);
  const original = manager.runSync;
  const admitted = Promise.withResolvers(),
    release = Promise.withResolvers();
  manager.runSync = async function (...args) {
    admitted.resolve();
    await release.promise;
    return original.apply(this, args);
  };
  const operation = manager.sync({ reason: "audit-pending-reconcile" }).then(
    () => null,
    (error) => error.message,
  );
  try {
    await bounded(admitted.promise, "Refresh did not reach runSync");
    result.pending = await bounded(read(manager), "Readers did not observe a held publication");
  } finally {
    release.resolve();
    manager.runSync = original;
  }
  result.refusal = await bounded(operation, "Failed refresh did not settle");
  if (!result.refusal?.includes("fixture publication refused")) throw Error(JSON.stringify(result));
  result.failed = await read(manager);
  await exec(manager, "DROP TRIGGER refusal");
  await manager.sync({ reason: "audit-retry" });
  result.completed = await read(manager);
} finally {
  await closeAllMemorySearchManagers();
}
process.stdout.write(JSON.stringify(result), () => process.exit(0));
