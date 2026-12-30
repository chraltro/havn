import { parseErrorResponse, request, signedFetch } from "./request";
import type { BindResult, CteListResult, LintResult, ModelInfo, RenameApplyResult, RenamePlan, RenameReferences, TransformResult } from "./types/models";
import type { ExportPreviewResult } from "./types/files";

export const models = {
  // Models
  /**
   * List models, optionally narrowed by a graph selector (`+gold.orders`,
   * `tag:daily`, `state:modified+`, ...). The selector is resolved server
   * side by the same code `havn ls` uses.
   */
  listModels: (select?: string) =>
    request<ModelInfo[]>(
      select ? `/models?select=${encodeURIComponent(select)}` : "/models",
    ),

  // Editor diagnostics
  /** Shadow-bind an unsaved buffer: diagnostics plus inferred output/upstream schemas. */
  bindSql: (path: string | null, content: string, signal?: AbortSignal) =>
    request<BindResult>("/bind", {
      method: "POST",
      body: JSON.stringify({ path, content }),
      signal,
    }),
  /** Enumerate the CTEs in a buffer, flagging the one containing `line`. */
  listCtes: (content: string, line: number | null = null, signal?: AbortSignal) =>
    request<CteListResult>("/sql/ctes", {
      method: "POST",
      body: JSON.stringify({ content, line }),
      signal,
    }),

  // Column rename
  /** Every place a model's column is written, plus what could not be seen. */
  columnReferences: (model: string, column: string, signal?: AbortSignal) =>
    request<RenameReferences>(
      `/rename/references?model=${encodeURIComponent(model)}&column=${encodeURIComponent(column)}`,
      { signal },
    ),
  /** The splices a rename would make. Writes nothing. */
  planColumnRename: (model: string, column: string, newName: string, force = false) =>
    request<RenamePlan>("/rename/plan", {
      method: "POST",
      body: JSON.stringify({ model, column, new_name: newName, force }),
    }),
  /**
   * Apply a rename to every file it touches, or to none of them.
   *
   * `hashes` maps each path to the hash the plan reported; a file that moved
   * since then comes back as a 409 rather than being overwritten.
   */
  applyColumnRename: (
    model: string,
    column: string,
    newName: string,
    hashes: Record<string, string>,
    force = false,
  ) =>
    request<RenameApplyResult>("/rename/apply", {
      method: "POST",
      body: JSON.stringify({ model, column, new_name: newName, force, hashes }),
    }),

  // Transform
  runTransform: (targets: string[] | null = null, force: boolean = false) =>
    request<TransformResult>("/transform", {
      method: "POST",
      body: JSON.stringify({ targets, force }),
    }),

  // Lint
  runLint: (fix: boolean = false) =>
    request<LintResult>(`/lint?fix=${fix}`, { method: "POST" }),
  lintFile: (path: string, fix: boolean = false, content: string | null = null) =>
    request<LintResult>("/lint/file", { method: "POST", body: JSON.stringify({ path, fix, content }) }),
  getLintConfig: () => request("/lint/config"),
  saveLintConfig: (content: string) =>
    request("/lint/config", { method: "PUT", body: JSON.stringify({ content }) }),
  deleteLintConfig: () =>
    request("/lint/config", { method: "DELETE" }),

  // DAG
  getDAG: () => request("/dag"),
  getStructuredDocs: () => request("/docs/structured"),

  // Notebooks
  listNotebooks: () => request("/notebooks"),
  getNotebook: (name: string) => request(`/notebooks/open/${name}`),
  saveNotebook: (name: string, notebook: unknown, expectedHash?: string | null) =>
    request<{ status: string; file_hash?: string }>(`/notebooks/save/${name}`, {
      method: "POST",
      body: JSON.stringify({ notebook, ...(expectedHash ? { expected_hash: expectedHash } : {}) }),
    }),
  createNotebook: (name: string, title: string = "") =>
    request(`/notebooks/create/${name}?title=${encodeURIComponent(title)}`, {
      method: "POST",
    }),
  runCell: (name: string, source: string, { reset = false, cell_type = "code" }: { reset?: boolean; cell_type?: string } = {}) =>
    request(`/notebooks/run-cell/${name}`, {
      method: "POST",
      body: JSON.stringify({ source, cell_type, reset }),
    }),

  // Autocomplete
  getAutocomplete: () => request("/autocomplete"),

  // Model notebook view
  getModelNotebookView: (modelName: string) => request(`/models/${modelName}/notebook-view`),
  // Everything the editor workbench shows for the model defined in `path`.
  /** What people see of these tables: dashboards, reports, answers, metrics and exports, also through the models made from them. */
  getUsedBy: (tables: string[]) => request(`/used-by?${tables.map((t) => `table=${encodeURIComponent(t)}`).join("&")}`),
  getModelWorkbench: (path: string) => request(`/models/workbench?path=${encodeURIComponent(path)}`),

  // Run a Python model's function on the editor buffer; returns its first rows.
  previewPythonModel: (path: string, content: string, limit: number = 100) =>
    request<{ model: string; columns: string[]; rows: unknown[][]; truncated: boolean; output: string }>(
      "/models/preview-python",
      { method: "POST", body: JSON.stringify({ path, content, limit }) },
    ),

  /** What an export script would write, without writing it: the editor's text is what runs. */
  previewExport: (path: string, source: string) =>
    request<ExportPreviewResult>("/exports/preview", { method: "POST", body: JSON.stringify({ script_path: path, source }), timeoutMs: 150_000 }),

  /** A PDF, picture or web page an export preview made, as the signed-in user. */
  exportKeptFile: async (token: string, file: string) => {
    const res = await signedFetch(`/exports/previews/${encodeURIComponent(token)}/${encodeURIComponent(file)}`);
    if (!res.ok) throw new Error(await parseErrorResponse(res, "/exports/previews"));
    return res.blob();
  },

  // Create model
  createModel: (
    name: string,
    schema_name: string = "bronze",
    materialized: string = "table",
    sql: string = "",
    language: "sql" | "python" = "sql",
  ) =>
    request("/models/create", {
      method: "POST",
      body: JSON.stringify({ name, schema_name, materialized, sql, language }),
    }),

  // Lineage
  getLineage: (modelName: string) => request(`/lineage/${modelName}`),
  getAllLineage: () => request("/lineage"),
};
