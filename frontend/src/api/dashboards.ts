import type { Choices } from "../filters/words";
import type { Dashboard, DashboardExport, DashboardFull, DashboardShare, DashboardSteps, Freshness, Pressed, PublishedDashboard, Report, ReportCapabilities, ReportDelivery, ReportPreview, ShareCreate, WidgetQueryResult } from "./types/dashboards";
import { request, signedFetch } from "./request";
import type { FoundRelation, MetricFigure, RelationFile } from "./types/data";

export const dashboards = {
  // Dashboards
  listDashboards: (): Promise<Dashboard[]> => request("/dashboards"),
  listDashboardTemplates: () => request("/dashboards/templates"),
  createDashboard: (name: string, description: string = "", templateId?: string) =>
    request("/dashboards", {
      method: "POST",
      body: JSON.stringify({ name, description, template_id: templateId }),
    }),
  getDashboard: (id: string): Promise<DashboardFull> => request(`/dashboards/${id}`),
  updateDashboard: (id: string, updates: Record<string, unknown>) =>
    request(`/dashboards/${id}`, { method: "PUT", body: JSON.stringify(updates) }),
  /** What a filter on the page can be set to: its values, or how far a range goes. */
  dashboardFilterOptions: (id: string, filterId: string) => request<Choices>(`/dashboards/${id}/filters/${encodeURIComponent(filterId)}/options`),
  deletePage: (id: string, page: string) => request(`/dashboards/${id}/pages/${encodeURIComponent(page)}`, { method: "DELETE" }),
  /** Takes the last change back, or makes it again. One made elsewhere is asked about first: `ask` says what it is, and `sure` means it all the same. */
  stepDashboard: (id: string, way: "undo" | "redo", sure = false): Promise<{ said?: string; ask?: string; steps: DashboardSteps; dashboard: DashboardFull }> =>
    request(`/dashboards/${id}/${way}`, { method: "POST", body: JSON.stringify({ sure }) }),
  deleteDashboard: (id: string) =>
    request(`/dashboards/${id}`, { method: "DELETE" }),
  cloneDashboard: (id: string, name: string = "Copy") =>
    request(`/dashboards/${id}/clone?name=${encodeURIComponent(name)}`, { method: "POST" }),
  exportDashboard: (id: string): Promise<DashboardExport> =>
    request(`/dashboards/${id}/export`),
  importDashboard: (data: { dashboard: Record<string, unknown>; widgets: Record<string, unknown>[] }) =>
    request("/dashboards/import", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Dashboard widgets
  addWidget: (dashboardId: string, widget: Record<string, unknown>) =>
    request(`/dashboards/${dashboardId}/widgets`, {
      method: "POST",
      body: JSON.stringify(widget),
    }),
  updateWidget: (dashboardId: string, widgetId: string, updates: Record<string, unknown>) =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}`, {
      method: "PUT",
      body: JSON.stringify(updates),
    }),
  updateWidgets: (dashboardId: string, changes: { id: string; updates: Record<string, unknown> }[]) =>
    request(`/dashboards/${dashboardId}/widgets`, { method: "PATCH", body: JSON.stringify({ changes }) }),
  updateWidgetPositions: (dashboardId: string, positions: { id: string; position: Record<string, number> }[]) =>
    request(`/dashboards/${dashboardId}/widgets/positions`, {
      method: "PATCH",
      body: JSON.stringify({ positions }),
    }),
  deleteWidget: (dashboardId: string, widgetId: string) =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}`, { method: "DELETE" }),

  // Dashboard widget queries
  // `period` is the dashboard's period for widgets that follow one: last12, this_year, last_year, all or YYYY-MM.
  /** The query behind a widget, and the files of the models it reads. */
  widgetSource: (dashboardId: string, widgetId: string): Promise<{ sql: string; models: { name: string; file: string | null }[] }> => request(`/dashboards/${dashboardId}/widgets/${widgetId}/source`),
  queryWidget: (dashboardId: string, widgetId: string, filters: Record<string, unknown> = {}, parameters: Record<string, unknown> = {}, period?: string | null, { click, drill }: { click?: Pressed[]; drill?: { column: string; value: unknown }[] } = {}): Promise<WidgetQueryResult> =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}/query`, {
      method: "POST",
      body: JSON.stringify({ filters, parameters, ...(period ? { period } : {}), ...(click ? { click } : {}), ...(drill ? { drill } : {}) }),
    }),
  /** The rows one mark of a widget is made of, with what the page shows around it. */
  markRows: (dashboardId: string, widgetId: string, body: { mark: { column: string; value: unknown }; filters?: Record<string, unknown>; parameters?: Record<string, unknown>; period?: string | null; click?: Pressed[] }): Promise<WidgetQueryResult> =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}/rows`, { method: "POST", body: JSON.stringify({ ...body, period: body.period || undefined }) }),
  /** Who has put their name to the numbers of a dashboard, and whether that still holds. */
  dashboardChecked: (dashboardId: string) => request<{ signed: { name: string; at: string; holds: boolean } | null }>(`/dashboards/${dashboardId}/checked`),
  checkDashboard: (dashboardId: string, checked: boolean) =>
    request<{ signed: { name: string; at: string; holds: boolean } | null }>(`/dashboards/${dashboardId}/checked`, { method: "PUT", body: JSON.stringify({ checked }) }),
  /** A widget that is not saved yet, read as it will be on the dashboard. */
  previewWidget: (dashboardId: string, body: { widget_id?: string; widget_type: string; chart_type?: string | null; sql_query?: string; source?: string; source_ref?: string; config: Record<string, unknown>; filters?: Record<string, unknown>; parameters?: Record<string, unknown>; period?: string | null; click?: Pressed[] }): Promise<WidgetQueryResult> =>
    request(`/dashboards/${dashboardId}/preview`, { method: "POST", body: JSON.stringify({ ...body, period: body.period || undefined }) }),
  /** The figures of `metrics/`, as a widget can show them. */
  metrics: () => request<{ metrics: MetricFigure[]; errors: string[] }>("/semantic/metrics"),
  relations: () => request<RelationFile>("/relations"),
  saveRelations: (body: Pick<RelationFile, "relations" | "columns"> & { stamp?: string }) => request<RelationFile>("/relations", { method: "PUT", body: JSON.stringify(body) }),
  suggestRelations: () => request<{ relations: FoundRelation[]; columns: { column: string; of: string }[] }>("/relations/suggest", { method: "POST" }),
  drillChoices: (sql_query: string, parameters: Record<string, unknown> = {}) =>
    request<{ columns: { column: string; type: string; timed: boolean }[]; problem?: string }>("/dashboards/drill-choices", {
      method: "POST",
      body: JSON.stringify({ sql_query, parameters }),
    }),
  queryDashboardBatch: (dashboardId: string, filters: Record<string, unknown> = {}, parameters: Record<string, unknown> = {}, period?: string | null, { widgets, fresh, click }: { widgets?: string[]; fresh?: boolean; click?: Pressed[] } = {}) =>
    request<{ results: Record<string, WidgetQueryResult> }>(`/dashboards/${dashboardId}/query-batch`, {
      method: "POST",
      body: JSON.stringify({ filters, parameters, ...(period ? { period } : {}), ...(widgets ? { widgets } : {}), ...(fresh ? { fresh } : {}), ...(click ? { click } : {}) }),
    }),

  // Published dashboards: share links (management needs an account)
  listDashboardShares: (dashboardId: string) =>
    request<DashboardShare[]>(`/dashboards/${dashboardId}/shares`),
  createDashboardShare: (dashboardId: string, body: ShareCreate) =>
    request<DashboardShare>(`/dashboards/${dashboardId}/shares`, { method: "POST", body: JSON.stringify(body) }),
  updateDashboardShare: (shareId: string, body: { expires_in_days?: number; expires_at?: string; clear_expiry?: boolean }) =>
    request<DashboardShare>(`/shares/${encodeURIComponent(shareId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  revokeDashboardShare: (shareId: string) =>
    request<DashboardShare>(`/shares/${encodeURIComponent(shareId)}`, { method: "DELETE" }),

  // Published dashboards: the read-only API behind /p/<key>
  getPublished: (key: string) => request<PublishedDashboard>(`/published/${encodeURIComponent(key)}`),
  queryPublished: (key: string, filters: Record<string, unknown> = {}, parameters: Record<string, unknown> = {}, widgetIds?: string[]) =>
    request<{ results: Record<string, WidgetQueryResult>; freshness: Freshness }>(`/published/${encodeURIComponent(key)}/query`, {
      method: "POST",
      body: JSON.stringify({ filters, parameters, ...(widgetIds ? { widget_ids: widgetIds } : {}) }),
      retryable: true,
    }),
  publishedFilterOptions: (key: string, filterId: string) =>
    request<Choices>(`/published/${encodeURIComponent(key)}/filters/${encodeURIComponent(filterId)}/options`, {
      method: "POST",
      retryable: true,
    }),

  // Scheduled reports
  reportCapabilities: () => request<ReportCapabilities>("/reports/capabilities"),
  listReports: () => request<Report[]>("/reports"),
  getReport: (id: string) => request<Report & { deliveries: ReportDelivery[] }>(`/reports/${encodeURIComponent(id)}`),
  createReport: (body: Partial<Report>) =>
    request<Report>("/reports", { method: "POST", body: JSON.stringify(body) }),
  updateReport: (id: string, body: Partial<Report>) =>
    request<Report>(`/reports/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteReport: (id: string) => request(`/reports/${encodeURIComponent(id)}`, { method: "DELETE" }),
  sendReport: (id: string, force = false) =>
    request<ReportDelivery>(`/reports/${encodeURIComponent(id)}/send?force=${force ? "true" : "false"}`, { method: "POST" }),
  previewReport: (id: string) =>
    request<ReportPreview>(`/reports/${encodeURIComponent(id)}/preview`, { method: "POST" }),
  downloadReport: async (id: string, format: "pdf" | "png" | "html") => {
    const res = await signedFetch(`/reports/${encodeURIComponent(id)}/render?format=${format}`);
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch { /* not JSON */ }
      throw new Error(detail);
    }
    return res.blob();
  },
};
