import fs from "node:fs/promises";
import path from "node:path";
import { it } from "vitest";
import {
  buildMemoryPromptSection,
  MEMORY_GET_TOOL_CONTRACT,
  MEMORY_SEARCH_TOOL_CONTRACT,
  resolveMemoryToolContext,
} from "./memory-tool-contract.js";

it("captures recall guidance, configured read tools and argument aliases", async () => {
  const root = process.env.MEMORY_CONTRACT_DIR!;
  const input: {
    prompts: [string[], "auto" | "on" | "off"][];
    sources: [boolean, string[]][];
    arguments: unknown[];
  } = JSON.parse(await fs.readFile(path.join(root, "inputs.json"), "utf8"));
  const prompts = input.prompts.map(([names, citationsMode]) =>
    buildMemoryPromptSection({ availableTools: new Set(names), citationsMode }),
  );
  const tools = input.sources.map(([sessionMemory, extraPaths]) => {
    const context = resolveMemoryToolContext({
      agentId: "main",
      agentSessionKey: "agent:main:main",
      config: {
        memory: {
          search: {
            experimental: { sessionMemory },
            sources: sessionMemory ? ["memory", "sessions"] : ["memory"],
            extraPaths,
          },
        },
      },
    });
    if (!context) throw new Error("Expected memory tools");
    return [MEMORY_SEARCH_TOOL_CONTRACT, MEMORY_GET_TOOL_CONTRACT].map((tool) => ({
      name: tool.name,
      description: tool.describe(context.sources),
      parameters: tool.parameters,
    }));
  });
  const prepared = input.arguments.map((args) => MEMORY_SEARCH_TOOL_CONTRACT.prepareArguments(args));
  await fs.writeFile(path.join(root, "native.json"), JSON.stringify({ prompts, tools, prepared }));
});
