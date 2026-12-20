// Only inject filesystem timing and error facts. OpenClaw decides which paths to return.
import path from "node:path";
import fs from "node:fs/promises";
import os from "node:os";
import { pathToFileURL } from "node:url";
import { syncBuiltinESMExports } from "node:module";

const source = path.resolve("src/plugin-sdk/memory-core-host-runtime-files.ts");
const { listMemoryFiles } = await import(pathToFileURL(source));
const save = { readdir: fs.readdir, lstat: fs.lstat, home: os.homedir };

function detail(error) {
  return {
    type: error.name, message: error.message, code: error.code ?? null,
    path: error.path ?? null, cause: error.cause ? detail(error.cause) : null,
  };
}

async function observe({ base, extra, input, moves }) {
  const root = path.join(base, "workspace");
  const actions = [];
  async function before(op, name) {
    if (op === "scan" && input.removeOnScan && name === path.resolve(root, input.removeOnScan)) {
      actions.push("disappear");
      await fs.rename(name, path.join(base, "moved"));
    }
    const fault = input.failure;
    if (fault?.operation === op && name === path.resolve(root, fault.path)) {
      actions.push(op);
      throw Object.assign(new Error(fault.message), { code: fault.code, path: name });
    }
  }
  const snapshot = async () => {
    const skipped = [];
    const callback = input.captureSkippedSymlinkRoots ? root => skipped.push(root) : undefined;
    try {
      const files = await listMemoryFiles(root, extra, input.multimodal, callback);
      return { files, skipped };
    } catch (error) {
      if (error.name !== "MemorySourceScanError") throw error;
      return { error: detail(error), skipped };
    }
  };
  try {
    os.homedir = () => path.join(base, "home");
    fs.readdir = async (value, ...args) => {
      await before("scan", value);
      return save.readdir(value, ...args);
    };
    fs.lstat = async (value, ...args) => {
      await before("stat", value);
      return save.lstat(value, ...args);
    };
    syncBuiltinESMExports();
    const snapshots = [await snapshot()];
    for (const step of moves) {
      for (const [previous, next] of step) await fs.rename(previous, next);
      snapshots.push(await snapshot());
    }
    return { actions, snapshots };
  } finally {
    os.homedir = save.home;
    fs.readdir = save.readdir;
    fs.lstat = save.lstat;
    syncBuiltinESMExports();
  }
}

let sourceText = "";
for await (const chunk of process.stdin) sourceText += chunk;
const rows = {};
for (const row of JSON.parse(sourceText)) rows[row.id] = await observe(row);
process.stdout.write(JSON.stringify(rows));
