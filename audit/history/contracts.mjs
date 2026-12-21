// Preserve catalog order so process-local bootstrap warning deduplication is observable.
import path from "node:path";
import { pathToFileURL } from "node:url";

const load = name => import(pathToFileURL(path.resolve(name + ".ts")));
const context = await load("src/agents/embedded-agent-helpers/bootstrap");
const budget = await load("src/agents/bootstrap-budget");
const parser = await load("src/agents/tools/common");
const citations = await load("extensions/memory-core/src/tools.citations");
const search = await load("extensions/memory-core/src/tools.shared");
const read = await load("packages/memory-host-sdk/src/host/read-file-shared");

function bootstrap(x) {
  const statsFor = injectedFiles =>
    budget.buildBootstrapInjectionStats({ bootstrapFiles: x.files, injectedFiles });
  if (x.kind === "stats") return { stats: statsFor(x.injectedFiles) };
  const maxChars = x.maxChars ?? context.resolveBootstrapMaxChars();
  const totalMaxChars = x.totalMaxChars ?? Math.max(maxChars, context.resolveBootstrapTotalMaxChars());
  const limits = { bootstrapMaxChars: maxChars, bootstrapTotalMaxChars: totalMaxChars };
  const warnings = [];
  const files = context.buildBootstrapContextFiles(x.files, {
    maxChars, totalMaxChars, warn: message => warnings.push(message),
  });
  const stats = statsFor(files);
  const analysis = budget.analyzeBootstrapBudget({
    files: stats, ...limits, nearLimitRatio: x.nearLimitRatio,
  });
  let previous;
  const warningTransitions = [];
  for (const step of x.warningSteps ?? [{}]) {
    const { bootstrapPromptWarning: current } = budget.buildBootstrapBudgetState({
      config: { agents: { defaults: limits } }, files: stats,
      previousSignature: step.usePrevious && previous ? previous.signature : step.previousSignature,
      seenSignatures: step.useSeen && previous ? previous.warningSignaturesSeen : step.seenSignatures,
    });
    warningTransitions.push({
      ...current, signature: current.signature ?? null,
      notice: budget.buildBootstrapPromptWarningNotice(current.lines) ?? null,
    });
    previous = current;
  }
  return { files, warnings, stats, analysis, warningTransitions };
}

function observe({operation, input: x}) {
  if (operation === "bootstrap-budget") return bootstrap(x);
  switch (x.kind) {
    case "params": {
      try {
        const params = parser.asToolParamsRecord(x.params);
        if (operation === "search-contract") return { params: {
          query: parser.readToolStringParam(params, "query", { required: true }),
          maxResults: parser.readPositiveIntegerParam(params, "maxResults"),
          minScore: parser.readFiniteNumberParam(params, "minScore"),
        }};
        return { params: {
          path: parser.readToolStringParam(params, "path", { required: true }),
          from: parser.readPositiveIntegerParam(params, "from"),
          lines: parser.readPositiveIntegerParam(params, "lines"),
        }};
      } catch (error) {
        if (error.name !== "ToolInputError") throw error;
        return { error: { name: error.name, message: error.message, status: error.status } };
      }
    }
    case "presentation": {
      const mode = citations.resolveMemoryCitationsMode({ memory: { citations: x.citationMode } });
      const include = citations.shouldIncludeCitations({ mode, sessionKey: x.sessionKey });
      return { citations: mode, includeCitations: include,
        results: [...citations.buildMemorySearchPresentation(x.results, include).values()] };
    }
    case "unavailable":
      return { result: search.buildMemorySearchUnavailableResult(x.error, x.overrides) };
    case "read-result":
      return { result: read.buildMemoryReadResult(x.options) };
    case "read-result-slice":
      return { result: read.buildMemoryReadResultFromSlice(x.options) };
    default:
      throw Error("Unsupported archived input");
  }
}

let source = "";
for await (const chunk of process.stdin) source += chunk;
const rows = {};
for (const row of JSON.parse(source)) rows[row.id] = observe(row);
process.stdout.write(JSON.stringify(rows));
