// The .jsx and .js files are not type-checked. This finds the names in them that nothing defines, which
// only fail when that line runs.
import ts from "typescript";

const UNKNOWN = new Set([2304, 2552, 18004]);
const { config } = ts.readConfigFile("tsconfig.json", ts.sys.readFile);
const { options, fileNames } = ts.parseJsonConfigFileContent(config, ts.sys, ".");
const files = fileNames.filter((f) => !/\.test\.|\/test\//.test(f));
const program = ts.createProgram(files, { ...options, checkJs: true, strict: false });
const found = files
  .filter((f) => /\.jsx?$/.test(f))
  .flatMap((f) => program.getSemanticDiagnostics(program.getSourceFile(f)))
  .filter((d) => UNKNOWN.has(d.code));

for (const d of found) {
  const { line, character } = d.file.getLineAndCharacterOfPosition(d.start);
  console.error(`${d.file.fileName}:${line + 1}:${character + 1} ${ts.flattenDiagnosticMessageText(d.messageText, " ")}`);
}
process.exit(found.length ? 1 : 0);
