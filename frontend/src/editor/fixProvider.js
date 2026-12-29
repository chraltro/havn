import { api } from "../api";
import { LINT_MARKER_OWNER } from "./diagnostics";

const APPLY = "havn.fixSql";

/**
 * The light bulb on a lint mark: fix this rule in the file, or everything havn can fix.
 *
 * The answer goes into the editor as one edit, so Ctrl+Z takes it back and nothing is on disk before a save.
 */
export function registerFixes(monaco) {
  monaco.editor.registerCommand(APPLY, async (_accessor, uri, rules) => {
    const model = monaco.editor.getModel(uri);
    if (!model) return;
    const before = model.getValue();
    const version = model.getVersionId();
    let after;
    try {
      after = (await api.formatSql(before, rules)).formatted;
    } catch {
      return;
    }
    // What has been typed while the server worked is worth more than the fix.
    if (after == null || after === before || model.isDisposed() || model.getVersionId() !== version) return;
    model.pushStackElement();
    model.pushEditOperations([], [{ range: model.getFullModelRange(), text: after }], () => null);
    model.pushStackElement();
  });

  monaco.languages.registerCodeActionProvider?.("sql", {
    provideCodeActions: (model, _range, context) => {
      const marks = (context.markers || []).filter((m) => m.source === "havn lint" && typeof m.code === "string");
      const codes = [...new Set(marks.map((m) => m.code))];
      const action = (title, rules, diagnostics) => ({
        title, kind: "quickfix", diagnostics, isPreferred: rules.length === 1,
        command: { id: APPLY, title, arguments: [model.uri, rules] },
      });
      const all = [...new Set(monaco.editor.getModelMarkers({ owner: LINT_MARKER_OWNER, resource: model.uri })
        .map((m) => m.code).filter((c) => typeof c === "string"))];
      return {
        actions: codes.length ? [
          ...codes.map((c) => action(`Fix every ${c}`, [c], marks.filter((m) => m.code === c))),
          ...(all.length > 1 ? [action("Fix all marks", all, marks)] : []),
        ] : [],
        dispose: () => {},
      };
    },
  }, { providedCodeActionKinds: ["quickfix"] });
}
