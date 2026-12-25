import { request, StatusError } from "../api";
import type {
  Answer,
  Check,
  Decisions,
  Drill,
  DrillParams,
  Home,
  Locale,
  Payload,
  Report,
  ReportChoices,
  ReportLink,
  ReportList,
  ReportText,
  ReviewTable,
  SourceTable,
} from "./types";

export { StatusError };

const body = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });
const at = (id: string) => `/wizard/sessions/${encodeURIComponent(id)}`;
const answerAt = (slug: string) => `/simple/answers/${encodeURIComponent(slug)}`;
const reportAt = (id: string) => `/simple/reports/${encodeURIComponent(id)}`;
const lang = (locale: Locale) => `locale=${locale}`;
/** A query string has no null: `null=customer_name` says the row's own cell is empty. */
const drillQuery = (params: DrillParams, locale: Locale) =>
  new URLSearchParams([
    ...Object.entries(params).map(([k, v]) => (v === null ? ["null", k] : [k, v])),
    ["locale", locale],
  ]);

export const simple = {
  /** `source` is the connection the session is about, for one that changes or removes it. */
  create: (kind: string, locale: Locale, source?: string) =>
    request<Payload>("/wizard/sessions", { ...body({ kind, locale, source }), accept: [403] }),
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
  /** Cancel a session unless it has left its first step, in another tab for instance. */
  cancelUnused: (id: string) => request<Payload>(`${at(id)}/cancel?unused=true`, { ...body({}), accept: [404] }),
  sessionDrill: (id: string, params: DrillParams, locale: Locale) =>
    request<Drill>(`${at(id)}/drill?${drillQuery(params, locale)}`, { accept: [403, 409] }),

  home: (locale: Locale) => request<Home>(`/simple/home?${lang(locale)}`),
  getAnswer: (slug: string, locale: Locale) =>
    request<Answer>(`${answerAt(slug)}?${lang(locale)}`, { accept: [403, 404] }),
  check: (slug: string, locale: Locale) =>
    request<{ checked_at: string; checks: Check[]; against?: string[] }>(`${answerAt(slug)}/check?${lang(locale)}`, { method: "POST" }),
  refresh: (slug: string) => request(`${answerAt(slug)}/refresh`, { method: "POST", accept: [409] }),
  remove: (slug: string) => request(answerAt(slug), { method: "DELETE" }),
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
  deleteSchedule: (id: string) => request(`/simple/report-schedules/${encodeURIComponent(id)}`, { method: "DELETE" }),
};
