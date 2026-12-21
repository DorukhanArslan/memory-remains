const { execFileSync } = require("node:child_process");

const ts = require("typescript");

const [root, sha, mode] = process.argv.slice(2);

function source(path) {
  return execFileSync("git", ["--no-replace-objects", "-C", root, "show", sha + ":" + path], { encoding: "utf8", maxBuffer: 8 * 1024 * 1024 });
}

function select(path, names) {
  const file = ts.createSourceFile(path, source(path), ts.ScriptTarget.Latest, true);
  const wanted = new Set(names);
  const declarations = [];
  for (const statement of file.statements) {
    const name = ts.isFunctionDeclaration(statement)
      ? statement.name?.text
      : ts.isVariableStatement(statement)
        ? statement.declarationList.declarations[0].name.text
        : undefined;
    if ((names === null && name) || wanted.delete(name)) declarations.push(statement.getText(file));
  }
  if (wanted.size) throw new Error("Missing declarations in " + path + ": " + [...wanted]);
  return declarations.join("\n");
}

function load(snippets, dependency) {
  const compiled = ts.transpileModule(snippets.join("\n"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 }
  });
  const api = {};
  // Call only the audited declarations read from the locked git objects in frozen.py.
  new Function("exports", "require", compiled.outputText)(api, dependency);
  return api;
}
module.exports = {select, source, mode, load};
