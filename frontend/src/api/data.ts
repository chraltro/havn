import type { QueryParams, QueryResult, QueryStore, SavedQuery, TableDescription, TableInfo } from "./types/data";
import { parseErrorResponse, request, signedFetch } from "./request";

export const data = {
  // Query
  runQuery: (sql: string, signal?: AbortSignal, extra?: { params?: QueryParams; limit?: number; remember?: boolean }) =>
    request<QueryResult>("/query", {
      method: "POST",
      body: JSON.stringify({
        sql,
        ...(extra?.params && Object.keys(extra.params).length ? { params: extra.params } : {}),
        ...(extra?.limit ? { limit: extra.limit } : {}),
        ...(extra?.remember ? { remember: true } : {}),
      }),
      signal,
    }),
  /** The answers saved in the simple view, by name. */
  listAnswers: () => request<{ answers: { slug: string; title: string }[] }>("/simple/home?quick=true").then((home) => home.answers),
  getQueryHistory: () => request<QueryStore>("/query/history"),
  getEverybodysQueries: () => request<{ history: (QueryStore["history"][number] & { who: string })[]; days: number }>("/query/history/everybody"),
  keepQueries: (queries: { sql: string; ts?: string; params?: QueryParams }[]) =>
    request<QueryStore>("/query/history", { method: "POST", body: JSON.stringify({ queries }) }),
  clearQueryHistory: () => request("/query/history", { method: "DELETE" }),
  saveQuery: (name: string, sql: string, replace = false) =>
    request<SavedQuery>("/query/saved", { method: "POST", body: JSON.stringify({ name, sql, replace }) }),
  deleteSavedQuery: (name: string) => request(`/query/saved?name=${encodeURIComponent(name)}`, { method: "DELETE" }),
  explainQuery: (sql: string, params?: QueryParams) =>
    request<{ plan: Record<string, unknown>; raw: string }>("/query/explain", {
      method: "POST",
      body: JSON.stringify({ sql, ...(params && Object.keys(params).length ? { params } : {}) }),
    }),
  profileQuery: (sql: string, params?: QueryParams) =>
    request<{ plan: Record<string, unknown>; raw: string }>("/query/profile", {
      method: "POST",
      body: JSON.stringify({ sql, ...(params && Object.keys(params).length ? { params } : {}) }),
    }),
  exportCsv: async (sql: string, params?: QueryParams) => {
    const res = await signedFetch("/query/export-csv", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql, ...(params && Object.keys(params).length ? { params } : {}) }),
    });
    // The same readable message as every other call, not the raw JSON body.
    if (!res.ok) throw new Error(await parseErrorResponse(res, "/query/export-csv"));
    // The mark in front tells Excel the letters are UTF-8.
    const url = URL.createObjectURL(new Blob(["\uFEFF", await res.blob()], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "export.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    // Revoking in the same tick can cancel the download before the browser
    // has read the blob (Firefox does this), so give it a moment.
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  },
  /** With `rules` only what breaks those is fixed. Writes nothing. */
  formatSql: (sql: string, rules?: string[]) =>
    request<{ formatted: string }>("/format-sql", { method: "POST", body: JSON.stringify({ sql, rules }) }),

  // Tables
  listTables: (schema: string | null = null) =>
    request<TableInfo[]>(`/tables${schema ? `?schema=${schema}` : ""}`),
  /** How much is in each table: rows, columns, dates, vouchers, and when it was built. */
  listTableContents: () => request<Record<string, any>[]>("/tables/contents"),
  describeTable: (schema: string, table: string) =>
    request<TableDescription>(`/tables/${schema}/${table}`),
  aboutDropping: (schema: string, table: string) =>
    request<{ is_view: boolean; built_by: string | null; keeps_history: boolean; loaded_by: string[]; read_by: string[] }>(`/tables/${schema}/${table}/drop`),
  dropTable: (schema: string, table: string) =>
    request<{ status: string; table: string }>(`/tables/${schema}/${table}`, { method: "DELETE" }),
  sampleTable: (schema: string, table: string, limit: number = 100) =>
    request<QueryResult>(`/tables/${schema}/${table}/sample?limit=${limit}`),

  // Wiki
  listWikiPages: () => request("/wiki"),
  getWikiPage: (slug: string) => request(`/wiki/${encodeURIComponent(slug)}`),
};
