import { api, request, StatusError } from "../api";
import type {
  Answer,
  ByHand,
  Check,
  Decisions,
  Drill,
  DrillParams,
  ExportList,
  ExportPage,
  ExportPreview,
  Home,
  Locale,
  May,
  NumberChoice,
  NumberPreview,
  Payload,
  Report,
  ReportChoices,
  ReportLink,
  ReportList,
  ReportText,
  ReviewTable,
  Settings,
  SourceTable,
} from "./types";

export { StatusError };

const body = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });
const at = (id: string) => `/wizard/sessions/${encodeURIComponent(id)}`;
const answerAt = (slug: string) => `/simple/answers/${encodeURIComponent(slug)}`;
const reportAt = (id: string) => `/simple/reports/${encodeURIComponent(id)}`;
const exportAt = (name: string) => `/simple/exports/${encodeURIComponent(name)}`;

async function fetched(path: string): Promise<Blob> {
  const token = api.getToken();
  const res = await fetch(`/api${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail || detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.blob();
}
const lang = (locale: Locale) => `locale=${locale}`;
/** A query string has no null: `null=customer_name` says the row's own cell is empty. */
const drillQuery = (params: DrillParams, locale: Locale) =>
  new URLSearchParams([
    ...Object.entries(params).map(([k, v]) => (v === null ? ["null", k] : [k, v])),
    ["locale", locale],
  ]);

export const simple = {
  /** What the session is about, for one that changes or removes something: a connection, a dashboard or a saved answer. */
  create: (kind: string, locale: Locale, about: { source?: string; dashboard?: string; answer?: string } = {}) =>
    request<Payload>("/wizard/sessions", { ...body({ kind, locale, ...about }), accept: [403] }),
  // The wizard does its own waiting and retrying, so a dropped poll shows at once.
  session: (id: string) => request<Payload>(at(id), { retryable: false, accept: [404] }),
  answer: (id: string, data: { step_id: string; action: string; values?: unknown; text?: string | null }) =>
    request<Payload>(`${at(id)}/answer`, { ...body(data), accept: [400, 403, 404, 409] }),
  /** The file itself is the body; its name only tells the user which one it was. */
  upload: (id: string, file: File) =>
    request<{ name: string; size: number }>(`${at(id)}/upload?${new URLSearchParams({ name: file.name })}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
      timeoutMs: 300_000,
      accept: [400, 403, 404, 409, 413],
    }),
  cancel: (id: string) => request<Payload>(`${at(id)}/cancel`, { ...body({}), accept: [404] }),
  /** Cancel a session unless it has left its first step. With `idle`, also unless someone was at it lately: for one another tab may have open. */
  cancelUnused: (id: string, idle = false) =>
    request<Payload>(`${at(id)}/cancel?unused=true${idle ? "&idle=true" : ""}`, { ...body({}), accept: [404] }),
  sessionDrill: (id: string, params: DrillParams, locale: Locale) =>
    request<Drill>(`${at(id)}/drill?${drillQuery(params, locale)}`, { accept: [403, 409] }),

  home: (locale: Locale) => request<Home>(`/simple/home?${lang(locale)}`),
  /** The same, without waiting for the answers' numbers when they have to be worked out. */
  homeQuick: (locale: Locale) => request<Home>(`/simple/home?quick=true&${lang(locale)}`),
  /** The numbers a figure can be put together from by hand. */
  numbers: (locale: Locale) => request<{ numbers: NumberChoice[] }>(`/simple/numbers?${lang(locale)}`, { accept: [403] }),
  previewNumber: (choice: ByHand, locale: Locale) =>
    request<NumberPreview>(`/simple/numbers/preview?${lang(locale)}`, { ...body(choice), accept: [400, 403] }),
  saveNumber: (choice: ByHand & { title: string }, locale: Locale) =>
    request<{ slug: string }>(`/simple/numbers?${lang(locale)}`, { ...body(choice), accept: [400, 403] }),
  getAnswer: (slug: string, locale: Locale) =>
    request<Answer>(`${answerAt(slug)}?${lang(locale)}`, { accept: [403, 404] }),
  check: (slug: string, locale: Locale) =>
    request<{ checked_at: string; checks: Check[]; against?: string[] }>(`${answerAt(slug)}/check?${lang(locale)}`, { method: "POST" }),
  refresh: (slug: string) => request(`${answerAt(slug)}/refresh`, { method: "POST", accept: [409] }),
  progress: (slug: string) => request<Answer["refresh"]>(`${answerAt(slug)}/refresh`),
  remove: (slug: string) => request(answerAt(slug), { method: "DELETE" }),
  rename: (slug: string, title: string, locale: Locale) =>
    request<{ title: string }>(`${answerAt(slug)}?${lang(locale)}`, { ...body({ title }), method: "PATCH" }),
  /** Give the answer's own chart another form. */
  reform: (slug: string, form: string, locale: Locale) =>
    request<{ form: string }>(`${answerAt(slug)}?${lang(locale)}`, { ...body({ form }), method: "PATCH" }),
  drill: (slug: string, params: DrillParams, locale: Locale) =>
    request<Drill>(`${answerAt(slug)}/drill?${drillQuery(params, locale)}`, { accept: [403] }),

  tables: () => request<{ tables: SourceTable[]; can_decide: boolean }>("/simple/tables"),
  /** `name` is a source's, or `schema.table` for a table that has none. */
  visibility: (name: string, locale: Locale) =>
    request<{ tables: ReviewTable[] }>(`/simple/sources/${encodeURIComponent(name)}/visibility?${lang(locale)}`, {
      accept: [403, 404, 409],
    }),
  saveVisibility: (name: string, decisions: Decisions, locale: Locale) =>
    request<{ tables: ReviewTable[] }>(`/simple/sources/${encodeURIComponent(name)}/visibility?${lang(locale)}`, {
      method: "PUT",
      body: JSON.stringify({ decisions }),
      accept: [400],
    }),

  settings: () => request<Settings>("/simple/settings"),
  changePassword: (passwords: { current: string; new: string }, locale: Locale) =>
    request<{ status: string }>(`/simple/password?${lang(locale)}`, { ...body(passwords), method: "PUT", accept: [400] }),
  invite: (person: { username: string; name: string; may: May; simple_only: boolean }, locale: Locale) =>
    request<{ username: string; password: string }>(`/simple/people?${lang(locale)}`, { ...body(person), accept: [400, 403] }),

  reports: () => request<ReportList>("/simple/reports"),
  reportChoices: (locale: Locale) => request<ReportChoices>(`/simple/reports/new?${lang(locale)}`, { accept: [403] }),
  createReport: (data: { title: string; company: string; period: string; answers: string[] }, locale: Locale) =>
    request<{ id: string }>(`/simple/reports?${lang(locale)}`, { ...body(data), accept: [400] }),
  report: (id: string, locale: Locale) => request<Report>(`${reportAt(id)}?${lang(locale)}`, { accept: [403, 404] }),
  changeReport: (
    id: string,
    data: ReportText & { title?: string; company?: string; period?: string; answers?: string[] },
    locale: Locale,
  ) =>
    request(`${reportAt(id)}?${lang(locale)}`, { method: "PATCH", body: JSON.stringify(data), accept: [400, 404, 409] }),
  prepareReport: (id: string, digest: string, locale: Locale) =>
    request<Report>(`${reportAt(id)}/prepare?${lang(locale)}`, { ...body({ digest }), accept: [409] }),
  reopenReport: (id: string, locale: Locale) =>
    request<Report>(`${reportAt(id)}/reopen?${lang(locale)}`, { method: "POST" }),
  restoreReport: (id: string, locale: Locale) =>
    request<Report>(`${reportAt(id)}/restore?${lang(locale)}`, { method: "POST" }),
  deleteReport: (id: string) => request(reportAt(id), { method: "DELETE" }),
  shareReport: (id: string, days: number) =>
    request<{ link: ReportLink; path: string; url: string | null }>(`${reportAt(id)}/links`, { ...body({ days }), accept: [403] }),
  revokeLink: (id: string, link: string) => request(`${reportAt(id)}/links/${encodeURIComponent(link)}`, { method: "DELETE" }),
  scheduleReport: (id: string, day: number, hour: number) => request(`${reportAt(id)}/schedule`, body({ day, hour })),
  exports: () => request<ExportList>("/simple/exports"),
  exportPage: (name: string) => request<ExportPage>(exportAt(name), { accept: [404] }),
  previewExport: (name: string, locale: Locale) =>
    request<ExportPreview>(`${exportAt(name)}/preview?${lang(locale)}`, { ...body({}), timeoutMs: 150_000, accept: [403, 404] }),
  runExport: (name: string) => request<{ status: string }>(`${exportAt(name)}/run`, { ...body({}), accept: [403, 404, 409] }),
  scheduleExport: (name: string, selected: string) =>
    request<ExportPage["schedule"]>(`${exportAt(name)}/schedule`, { method: "PUT", body: JSON.stringify({ selected }), accept: [400, 403] }),
  deleteExport: (name: string) => request(exportAt(name), { method: "DELETE", accept: [403, 404, 409] }),
  /** The file itself, fetched as the signed-in user: a plain link would not say who is asking. */
  exportFile: (name: string, file: string) => fetched(`${exportAt(name)}/files/${file.split("/").map(encodeURIComponent).join("/")}`),
  /** Pictures of the first pages of a PDF the last run made: one loader for each the server could draw. */
  exportFilePages: async (name: string, file: string) => {
    const at = `${exportAt(name)}/pages/${file.split("/").map(encodeURIComponent).join("/")}`;
    const { pages } = await request<{ pages: number }>(at);
    return Array.from({ length: pages }, (_, i) => () => fetched(`${at}?page=${i + 1}`));
  },
  /** A PDF, picture or web page a preview made. */
  keptFile: (token: string, file: string) => fetched(`/simple/exports/previews/${encodeURIComponent(token)}/${encodeURIComponent(file)}`),
  deleteSchedule: (id: string) => request(`/simple/report-schedules/${encodeURIComponent(id)}`, { method: "DELETE" }),
};
