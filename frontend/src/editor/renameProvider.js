import { many } from "../plural";
import { api } from "../api";
import { notifyFilesChanged } from "../filesChanged";
import { extractTableRefs, renameTargetAt, qualifierBefore, cteLocalNames, renamedContentFor } from "./references";
import { editorContext, pathFromUri, isTransformSql, bufferIsDirty, DIRTY_BUFFER_REJECTION } from "./editorContext";

export function registerRename(monaco) {
  // F2 on a column renames it in every model that reads it. The plan comes
  // from the server, which is the only thing that can see the downstream
  // models; the editor's job is to show what the plan refuses to do before
  // anything is written.
  monaco.languages.registerRenameProvider("sql", {
    resolveRenameLocation: async (model, position) => {
      const path = pathFromUri(model.uri);
      const word = model.getWordAtPosition(position);
      if (!word) return { rejectReason: "Nothing to rename here" };
      if (!isTransformSql(path)) {
        return { rejectReason: "Only columns in transform models can be renamed" };
      }
      if (bufferIsDirty(path)) return { rejectReason: DIRTY_BUFFER_REJECTION };
      const target = renameTargetAt({
        word: word.word,
        qualifier: qualifierBefore(model.getLineContent(position.lineNumber), word),
        bind: editorContext.bindResults.get(path),
        tableRefs: extractTableRefs(model.getValue()),
        cteLocal: cteLocalNames(model.getValue()),
      });
      if (!target) {
        return { rejectReason: `${word.word} is not a column this editor can resolve` };
      }
      return {
        range: new monaco.Range(position.lineNumber, word.startColumn, position.lineNumber, word.endColumn),
        text: word.word,
      };
    },

    provideRenameEdits: async (model, position, newName) => {
      const path = pathFromUri(model.uri);
      const word = model.getWordAtPosition(position);
      if (!word) return { edits: [], rejectReason: "Nothing to rename here" };
      if (bufferIsDirty(path)) return { edits: [], rejectReason: DIRTY_BUFFER_REJECTION };
      const target = renameTargetAt({
        word: word.word,
        qualifier: qualifierBefore(model.getLineContent(position.lineNumber), word),
        bind: editorContext.bindResults.get(path),
        tableRefs: extractTableRefs(model.getValue()),
        cteLocal: cteLocalNames(model.getValue()),
      });
      if (!target) {
        return { edits: [], rejectReason: `${word.word} is not a column this editor can resolve` };
      }

      let plan;
      try {
        plan = await api.planColumnRename(target.model, target.column, newName);
      } catch (e) {
        return { edits: [], rejectReason: e.message };
      }

      let force = false;
      if ((plan.blocked || []).length > 0) {
        const confirm = editorContext.confirmBlockers;
        const ok = confirm ? await confirm(plan.blocked, plan) : false;
        if (!ok) {
          return {
            edits: [],
            rejectReason: `${many(plan.blocked.length, "place")} the rename cannot see through`,
          };
        }
        force = true;
        try {
          plan = await api.planColumnRename(target.model, target.column, newName, true);
        } catch (e) {
          return { edits: [], rejectReason: e.message };
        }
      }
      if (plan.error) return { edits: [], rejectReason: plan.error };
      if (!(plan.edits || []).length) {
        return { edits: [], rejectReason: `Nothing references ${target.model}.${target.column}` };
      }

      // Renaming the model on screen is what F2 looks like it does. Anything
      // else -- an upstream model's column, reached through an alias -- edits
      // files the cursor was never in, so it is said out loud first.
      const bind = editorContext.bindResults.get(path);
      if (!bind || !bind.model || target.model !== bind.model) {
        const confirmTarget = editorContext.confirmTarget;
        const files = (plan.files || []).length;
        const ok = confirmTarget ? await confirmTarget({ ...target, files }) : false;
        if (!ok) {
          return { edits: [], rejectReason: `Renaming ${target.model}.${target.column} was not confirmed` };
        }
      }

      const hashes = {};
      for (const file of plan.files || []) hashes[file.path] = file.file_hash;
      try {
        await api.applyColumnRename(target.model, target.column, newName, hashes, force);
      } catch (e) {
        return { edits: [], rejectReason: e.message };
      }
      // The API wrote every file, this one included. Reload the buffer from
      // what the server produced rather than replaying the plan's offsets
      // into it: the buffer is then byte for byte what is on disk, and the
      // editor has nothing left to save.
      let renamed = renamedContentFor(plan, path);
      if (renamed == null) {
        try {
          renamed = (await api.readFile(path)).content;
        } catch {
          renamed = null;
        }
      }
      if (renamed != null && editorContext.reloadFile) editorContext.reloadFile(path, renamed);
      notifyFilesChanged((plan.files || []).map((f) => f.path));
      // Nothing for Monaco to splice: every file, including this buffer, is
      // already at its new content.
      return { edits: [] };
    },
  });
}
