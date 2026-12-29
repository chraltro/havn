import "./monacoSetup";
import { loader } from "@monaco-editor/react";
import { getModelsCache, getCtes } from "./caches";
import { qualifiedRefAt, findModelDefinition } from "./references";
import { editorContext, pathFromUri, modelUriFor, isTransformSql, FIND_COLUMN_REFERENCES_COMMAND, PREVIEW_CTE_COMMAND, projectPathFromUri } from "./editorContext";
import { registerCompletion } from "./completionProvider";
import { registerHover } from "./hoverProvider";
import { registerRename } from "./renameProvider";
import { registerFixes } from "./fixProvider";
import { SQL_TOKENS } from "./sqlTokens";

// Register SQL hover + completion providers once when Monaco loads
let providersRegistered = false;
loader.init().then((monaco) => {
  if (providersRegistered) return;
  providersRegistered = true;

  monaco.languages.setMonarchTokensProvider?.("sql", SQL_TOKENS);
  registerCompletion(monaco);
  registerHover(monaco);
  registerRename(monaco);
  registerFixes(monaco);

  // --- Definition provider ---
  // Ctrl/Cmd+click and F12 on a `schema.name` reference jump to the file that
  // declares that model.
  monaco.languages.registerDefinitionProvider("sql", {
    provideDefinition: async (model, position) => {
      const word = model.getWordAtPosition(position);
      if (!word) return null;
      const ref = qualifiedRefAt(model.getLineContent(position.lineNumber), word);
      if (!ref) return null;
      const hit = findModelDefinition(await getModelsCache(), ref.schema, ref.name);
      if (!hit) return null;
      return {
        uri: monaco.Uri.parse(modelUriFor(hit.path)),
        range: new monaco.Range(1, 1, 1, 1),
      };
    },
  });

  // --- Find column references ---
  monaco.editor.registerCommand(FIND_COLUMN_REFERENCES_COMMAND, async (_accessor, payload) => {
    if (editorContext.showReferences) editorContext.showReferences(payload);
  });

  // --- CTE preview ---
  // A "Preview" lens above each CTE runs just that CTE, so a long WITH chain
  // can be checked a step at a time instead of only end to end.
  monaco.editor.registerCommand(PREVIEW_CTE_COMMAND, (_accessor, sql, name) => {
    if (editorContext.previewSql && sql) editorContext.previewSql(sql, name);
  });

  monaco.languages.registerCodeLensProvider("sql", {
    provideCodeLenses: async (model) => {
      if (!isTransformSql(pathFromUri(model.uri))) return { lenses: [], dispose: () => {} };
      let result;
      try {
        result = await getCtes(model.getValue(), null);
      } catch {
        return { lenses: [], dispose: () => {} };
      }
      const lenses = (result.ctes || []).map((cte, i) => ({
        range: new monaco.Range(Math.max(1, cte.start_line), 1, Math.max(1, cte.start_line), 1),
        id: `havn-cte-${i}`,
        command: {
          id: PREVIEW_CTE_COMMAND,
          title: "Preview",
          arguments: [cte.preview_sql, cte.name],
        },
      }));
      return { lenses, dispose: () => {} };
    },
  });

  // The editor holds one file at a time and the surrounding app owns which
  // file that is, so opening another model is the app's job, not Monaco's.
  // Handlers registered here run before Monaco's own, which would otherwise
  // swap the model out from under App.jsx's editor state.
  monaco.editor.registerEditorOpener({
    openCodeEditor: (_source, resource, selectionOrPosition) => {
      const path = projectPathFromUri(resource);
      if (!path || !editorContext.openModel) return false;
      // Same file: let Monaco reveal the position in place.
      if (path === editorContext.activeFile) return false;
      const line = selectionOrPosition
        ? selectionOrPosition.lineNumber || selectionOrPosition.startLineNumber || 1
        : 1;
      editorContext.openModel(path, line);
      return true;
    },
  });
});
