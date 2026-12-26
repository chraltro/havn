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

  /** Run the export script in the editor as a preview and show the files it would write. */
  async function previewExport() {
    if (!isExportScript(activeFile)) return;
    setPreviewRunning(true);
    setPreviewError(null);
    setPreviewLabel("Export preview");
    try {
      const data = await api.previewExport(activeFile, fileContent);
      for (const note of data.notes || []) addOutput("info", note);
      if (data.output) addOutput(data.ok ? "info" : "error", data.output);
      if (!data.ok && !data.files.length) {
        setPreview(null);
        setPreviewError(data.error || "The script failed");
        return;
      }
      setPreview({ ...shownFile(data.files[0]), files: data.files, stopped: data.ok ? null : data.error });
      if (!data.files.length) addOutput("warn", "The script wrote no file in the preview.");
    } catch (e) {
      setPreviewError(e.message);
      setPreview(null);
    } finally {
      setPreviewRunning(false);
    }
  }

  return {
    preview, setPreview, previewError, setPreviewError, previewRunning, previewLabel, previewSql,
    previewCurrentFile, previewExport,
  };
}

export const isExportScript = (path) => !!path && path.startsWith("export/") && path.endsWith(".py");

/** One file of an export preview in the shape the preview pane's table takes. */
export function shownFile(file) {
  if (!file) return { columns: [], rows: [] };
  if (file.view) return { columns: [], rows: [], view: file.view, name: file.name, pages: file.page_count };
  if (file.columns) return { columns: file.columns, rows: file.rows, of: file.row_count };
  if (typeof file.text === "string") return { columns: [file.name], rows: file.text.split("\n").slice(0, 200).map((line) => [line]) };
  return { columns: [file.name], rows: [[`${file.size} bytes${file.unreadable ? `, not shown: ${file.unreadable}` : ""}`]] };
}
