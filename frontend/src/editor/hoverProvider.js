import { many } from "../plural";
import { getColumnsCache, buildMacroSignature, getMacrosCache } from "./caches";
import { extractTableRefs, resolveColumnType } from "./references";
import { editorContext, pathFromUri } from "./editorContext";

export function registerHover(monaco) {
  monaco.languages.registerHoverProvider("sql", {
    provideHover: async (model, position) => {
      const line = model.getLineContent(position.lineNumber);
      const word = model.getWordAtPosition(position);
      if (!word) return null;

      const hoverRange = new monaco.Range(position.lineNumber, word.startColumn, position.lineNumber, word.endColumn);

      // Inferred column type from the last bind of this buffer. Shown above
      // whatever else the hover has to say.
      const before = line.substring(0, word.startColumn - 1);
      const dotBefore = before.match(/(\w+)\.\s*$/);
      const bind = editorContext.bindResults.get(pathFromUri(model.uri));
      const typed = resolveColumnType({
        word: word.word,
        qualifier: dotBefore ? dotBefore[1] : null,
        bind,
        tableRefs: bind ? extractTableRefs(model.getValue()) : [],
      });
      const typePrefix = typed ? [`\`${typed.name}\`: **${typed.type}**${typed.source ? ` (${typed.source})` : ""}`, ""] : [];

      // Check if the hovered word is a known macro
      const macros = await getMacrosCache();
      const macroMatch = macros.find((m) => m.name === word.word);
      if (macroMatch) {
        const sig = buildMacroSignature(macroMatch);
        const kindLabel = macroMatch.kind === "table" ? "table macro" : macroMatch.kind === "sql" ? "SQL macro" : "scalar macro";
        const lines = [...typePrefix, `**${sig}** *(${kindLabel})*`];
        if (macroMatch.docstring) {
          lines.push("", macroMatch.docstring);
        }
        return { range: hoverRange, contents: [{ value: lines.join("\n") }] };
      }

      // Detect schema.table pattern around cursor
      let schema = null;
      let table = null;

      // Case 1: cursor is on the table part (after the dot)
      if (dotBefore) {
        schema = dotBefore[1];
        table = word.word;
      }

      // Case 2: cursor is on the schema part (before the dot)
      if (!schema) {
        const after = line.substring(word.endColumn - 1);
        const dotAfter = after.match(/^\s*\.(\w+)/);
        if (dotAfter) {
          schema = word.word;
          table = dotAfter[1];
        }
      }

      // Nothing but the inferred type resolved: still worth showing.
      if (!schema || !table) {
        if (typePrefix.length === 0) return null;
        return { range: hoverRange, contents: [{ value: typePrefix.join("\n").trimEnd() }] };
      }

      const info = await getColumnsCache(schema, table);

      if (!info || !info.columns || info.columns.length === 0) {
        return {
          range: hoverRange,
          contents: [{ value: [...typePrefix, `**${schema}.${table}**: table not found in warehouse`].join("\n") }],
        };
      }

      const lines = [...typePrefix, `**${schema}.${table}**, ${many(info.columns.length, "column")}`, ""];
      for (const col of info.columns) {
        lines.push(`- \`${col.name}\` *${col.type}*`);
      }

      return { range: hoverRange, contents: [{ value: lines.join("\n") }] };
    },
  });
}
