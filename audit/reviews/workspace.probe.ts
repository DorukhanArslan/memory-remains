import fs from "node:fs";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { loadWorkspaceBootstrapFiles, readLocalWorkspaceFileWithGuards } from "./workspace-file-read.js";

it("captures guarded workspace outcomes", async () => {
  const root = process.env.AUDIT_WORKSPACE!;
  const filePath = path.join(root, "AGENTS.md");
  const outcomes = [];
  for (const failures of [0, 1, 2, 3]) {
    const original = fs.read.bind(fs);
    let injected = 0;
    const spy = vi.spyOn(fs, "read").mockImplementation(((...args: unknown[]) => {
      if (injected < failures) {
        injected++;
        const callback = args.at(-1) as (error: Error) => void;
        callback(Object.assign(new Error("Transient read"), {code: "EAGAIN", errno: -11}));
        return;
      }
      return (original as (...args: unknown[]) => void)(...args);
    }) as typeof fs.read);
    try {
      const result = await readLocalWorkspaceFileWithGuards({workspaceDir: root, filePath});
      expect(injected).toBe(failures);
      outcomes.push({failures, injected, content: result.ok ? result.content : null});
    } finally {
      spy.mockRestore();
    }
  }
  const files = await loadWorkspaceBootstrapFiles(root, ["USER.md", "SOUL.md", "MEMORY.md"]);
  fs.writeFileSync(process.env.AUDIT_OUT!, JSON.stringify({
    attempts: outcomes,
    files: files.map(({name, missing, content}) => ({name, missing, content}))
  }));
});
