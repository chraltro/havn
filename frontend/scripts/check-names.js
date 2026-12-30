// The .jsx and .js files are not type-checked. This finds the names in them that nothing defines, which
// only fail when that line runs, and in every file the names that nothing uses.
import ts from "typescript";

const UNKNOWN = new Set([2304, 2552, 18004]);
const UNUSED = new Set([6133, 6192, 6196, 6198]);
const { config } = ts.readConfigFile("tsconfig.json", ts.sys.readFile);
const { options, fileNames } = ts.parseJsonConfigFileContent(config, ts.sys, ".");
const files = fileNames.filter((f) => !/\.test\.|\/test\//.test(f));
const program = ts.createProgram(files, { ...options, checkJs: true, strict: false, noUnusedLocals: true });
const found = files
  .flatMap((f) => program.getSemanticDiagnostics(program.getSourceFile(f)))
  .filter((d) => UNUSED.has(d.code) || (UNKNOWN.has(d.code) && /\.jsx?$/.test(d.file.fileName)));

for (const d of found) {
  const { line, character } = d.file.getLineAndCharacterOfPosition(d.start);
  console.error(`${d.file.fileName}:${line + 1}:${character + 1} ${ts.flattenDiagnosticMessageText(d.messageText, " ")}`);
}
process.exit(found.length ? 1 : 0);
