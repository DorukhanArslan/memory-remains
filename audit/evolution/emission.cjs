// Compile the exact before/after source blobs without importing or executing the outputs.
// This compares one JavaScript target. It cannot certify declaration or tool behavior.
const { readFileSync } = require("node:fs");
const ts = require("typescript");

function compile(fileName, source) {
  const result = ts.transpileModule(source, {
    fileName,
    reportDiagnostics: true,
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.ESNext,
      removeComments: true,
      allowJs: true,
      newLine: ts.NewLineKind.LineFeed,
    },
  });
  const errors = result.diagnostics.filter(item => item.category === ts.DiagnosticCategory.Error);
  if (errors.length > 0) throw new Error("Cannot compare source file " + fileName);
  return result.outputText;
}

function syntax(output) {
  const source = ts.createSourceFile(
    "result.mjs", output, ts.ScriptTarget.ES2022, false, ts.ScriptKind.JS,
  );
  function visit(node) {
    const children = node.getChildren(source);
    return [node.kind, children.length ? children.map(visit) : node.getText(source)];
  }
  return JSON.stringify(visit(source));
}

const pairs = JSON.parse(readFileSync(0, "utf8"));
const results = pairs.map(({ file, old, current }) => {
  const before = compile(file, old);
  const after = compile(file, current);
  if (before === after) return "identical";
  return syntax(before) === syntax(after) ? "format" : "syntax";
});
process.stdout.write(JSON.stringify({ compiler: ts.version, matches: results }));
