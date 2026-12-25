import { useState } from "react";
import { api } from "../api";
import { stripModelDirectives } from "../editor/editorStatus";
import { isPythonModelPath } from "../modelFiles";

/** Row cap for the editor preview pane (whole model and single CTE alike). */
const PREVIEW_LIMIT = 100;

/** The rows shown under the editor when a model or a CTE is previewed. */
export function useEditorPreview({ addOutput, activeFile, fileContent }) {
  const [preview, setPreview] = useState(null);
  const [previewError, setPreviewError] = useState(null);
  const [previewRunning, setPreviewRunning] = useState(false);
  const [previewLabel, setPreviewLabel] = useState(null);

  /** Run SQL and show it in the editor's preview pane. */
  async function previewSql(sql, label) {
    if (!sql || !sql.trim()) return;
    setPreviewRunning(true);
    setPreviewError(null);
    setPreviewLabel(label || "Editor SQL");
    if (label) addOutput("info", `Previewing ${label}...`);
    try {
      const data = await api.runQuery(sql, undefined, { limit: PREVIEW_LIMIT });
      setPreview(data);
    } catch (e) {
      setPreviewError(e.message);
      setPreview(null);
    } finally {
      setPreviewRunning(false);
    }
  }

  async function previewCurrentFile() {
    if (!activeFile) return;
    if (isPythonModelPath(activeFile)) return previewPythonModel();
    if (!activeFile.endsWith(".sql")) return;
    await previewSql(stripModelDirectives(fileContent));
  }

  /** Run the Python model's function on the editor buffer and show its rows. */
  async function previewPythonModel() {
    setPreviewRunning(true);
    setPreviewError(null);
    setPreviewLabel("Model function");
    try {
      const data = await api.previewPythonModel(activeFile, fileContent, PREVIEW_LIMIT);
      setPreview(data);
      if (data.output && data.output.trim()) addOutput("info", data.output.trimEnd());
    } catch (e) {
      setPreviewError(e.message);
      setPreview(null);
    } finally {
      setPreviewRunning(false);
    }
  }

  return {
    preview, setPreview, previewError, setPreviewError, previewRunning, previewLabel, previewSql,
    previewCurrentFile,
  };
}
