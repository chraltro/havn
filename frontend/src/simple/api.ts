import { request as asked, signedFetch, StatusError } from "../api";
import type { Brand } from "../charts/brand";
import type { ModelChoice } from "../api/types/files";
import type { Cash, Matching } from "./sourceTypes";
import type { Looks, SavedLook } from "../looks/CompanyBrand";
import type {
  MailAccount,
  Morning,
  House,
  Answer,
  AnswerUses,
  ByHand,
  Check,
  Decisions,
  SeenByPeople,
  Drill,
  DrillParams,
  ExportList,
  FoundVouchers,
  HeldAgainst,
  ExportPage,
  ExportPreview,
  Home,
  Locale,
  MovedBy,
  Locked,
  Made,
  NumberChoice,
  NumberPreview,
  Payload,
  Report,
  ReportChoices,
  ReportLook,
  ReportList,
  ReportText,
  ReviewTable,
  Rules,
  Settings,
  SourceTable,
  MovedAnswer,
  NoteChange,
  Notes,
  TableContents,
  Whose,
} from "./types";

/** A page that may not be read says so. Without this it would ask the reader to look at their network. */
export const request: typeof asked = (path, options = {}) => asked(path, options.method || options.accept ? options : { ...options, accept: [403] });

export { StatusError };

export const body = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });
const at = (id: string) => `/wizard/sessions/${encodeURIComponent(id)}`;
const answerAt = (slug: string) => `/simple/answers/${encodeURIComponent(slug)}`;
const noteAt = (whose: Whose, note: string, locale: Locale) => `/simple/notes/${whose}/${note}?${lang(locale)}`;
const reportAt = (id: string) => `/simple/reports/${encodeURIComponent(id)}`;
const exportAt = (name: string) => `/simple/exports/${encodeURIComponent(name)}`;

async function fetched(path: string): Promise<Blob> {
  const res = await signedFetch(path);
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
export const lang = (locale: Locale) => `locale=${locale}`;
/** The stretch of time a reader has picked, when it is not the answer's own. */
export const timed = (time?: string | null) => (time ? `&time=${time}` : "");
/** A query string has no null: `null=customer_name` says the row's own cell is empty. */
const drillQuery = (params: DrillParams, locale: Locale, skip = 0, of?: string) =>
  new URLSearchParams([
    ...Object.entries(params).map(([k, v]) => (v === null ? ["null", k] : [k, v])),
    ["locale", locale],
    ...(skip ? [["skip", String(skip)]] : []),
    ...(of ? [["of", of]] : []),
  ]);

export const simple = {
  /** Where the data is, who sees it and which language model gets some of it. */
  dataUse: () => request<{ model: string | null; company: string | null; results: boolean; administrators: string }>("/simple/data-use"),
  /** Done with what somebody asked an administrator for. */
  takeAwayAsked: (id: string) => request<unknown>(`/simple/asked/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** What the session is about, for one that changes or removes something: a connection, a dashboard or a saved answer. */
  create: (kind: string, locale: Locale, about: { source?: string; dashboard?: string; at_once?: boolean; answer?: string } = {}) =>
    request<Payload>("/wizard/sessions", { ...body({ kind, locale, ...about }), accept: [403] }),
  // The wizard does its own waiting and retrying, so a dropped poll shows at once.
  session: (id: string) => request<Payload>(at(id), { retryable: false, accept: [404], timeoutMs: 15_000 }),
  answer: (id: string, data: { step_id: string; action: string; values?: unknown; text?: string | null }) =>
    request<Payload>(`${at(id)}/answer`, { ...body(data), accept: [400, 403, 404, 409] }),
  /** The file itself is the body; its name only tells the user which one it was. */
  upload: (id: string, file: File, more = false) =>
    request<{ name: string; size: number }>(`${at(id)}/upload?${new URLSearchParams({ name: file.name, ...(more && { more: "true" }) })}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
      timeoutMs: 300_000,
      accept: [400, 403, 404, 409, 413],
    }),
  // Nobody waits minutes to get out: a network that is gone may never answer at all.
  cancel: (id: string) => request<Payload>(`${at(id)}/cancel`, { ...body({}), accept: [404], timeoutMs: 6_000, keepalive: true }),
  /** Cancel a session unless it has left its first step. With `idle`, also unless someone was at it lately: for one another tab may have open. */
  cancelUnused: (id: string, idle = false) =>
    request<Payload>(`${at(id)}/cancel?unused=true${idle ? "&idle=true" : ""}`, { ...body({}), accept: [404] }),
  sessionDrill: (id: string, params: DrillParams, locale: Locale, skip = 0, of?: string) =>
    request<Drill>(`${at(id)}/drill?${drillQuery(params, locale, skip, of)}`, { accept: [403, 409] }),

  home: (locale: Locale) => request<Home>(`/simple/home?${lang(locale)}`),
  /** The same, without waiting for the answers' numbers when they have to be worked out. */
  homeQuick: (locale: Locale) => request<Home>(`/simple/home?quick=true&${lang(locale)}`),
  menu: () => request<Made>("/simple/menu"),
  /** The numbers a figure can be put together from by hand. */
  numbers: (locale: Locale) => request<{ numbers: NumberChoice[] }>(`/simple/numbers?${lang(locale)}`, { accept: [403] }),
  fields: (locale: Locale) => request<{ numbers: NumberChoice[] }>(`/simple/numbers/fields?${lang(locale)}`, { accept: [403] }),
  previewNumber: (choice: ByHand, locale: Locale) =>
    request<NumberPreview>(`/simple/numbers/preview?${lang(locale)}`, { ...body(choice), accept: [400, 403] }),
  saveNumber: (choice: ByHand & { title: string }, locale: Locale) =>
    request<{ slug: string }>(`/simple/numbers?${lang(locale)}`, { ...body(choice), accept: [400, 403] }),
  /** `reveal`: with the hidden values, for an administrator. It is written in the audit log. */
  getAnswer: (slug: string, locale: Locale, reveal = false, time?: string | null) =>
    request<Answer>(`${answerAt(slug)}?${lang(locale)}${reveal ? "&reveal=1" : ""}${timed(time)}`, { accept: [403, 404] }),
  check: (slug: string, locale: Locale) =>
    request<{ checked_at: string; checks: Check[]; against?: string[] }>(`${answerAt(slug)}/check?${lang(locale)}`, { method: "POST" }),
  refresh: (slug: string) => request(`${answerAt(slug)}/refresh`, { method: "POST", accept: [409] }),
  progress: (slug: string) => request<Answer["refresh"]>(`${answerAt(slug)}/refresh`),
  remove: (slug: string, all = false) => request(`${answerAt(slug)}${all ? "?all=true&later=true" : ""}`, { method: "DELETE", accept: [403, 404, 409] }),
  /** What only a deleted answer used, when it is not wanted back. */
  removeRest: (slug: string) => request(`${answerAt(slug)}/rest`, { method: "DELETE", keepalive: true, accept: [403, 404, 409] }),
  putBack: (slug: string) => request<{ slug: string }>(`${answerAt(slug)}/put-back`, { ...body({}), accept: [404] }),
  /** What it is on, and what nothing else uses. */
  morning: (slug: string) => request<Morning>(`${answerAt(slug)}/morning`, { accept: [403, 404] }),
  setMorning: (slug: string, to: string, locale: Locale) =>
    request<Morning>(`${answerAt(slug)}/morning?${lang(locale)}`, { ...body({ to }), method: "PUT", accept: [400, 403, 409, 502] }),
  stopMorning: (slug: string) => request(`${answerAt(slug)}/morning`, { method: "DELETE" }),
  morningNow: (slug: string, to: string, locale: Locale) =>
    request<{ to: string }>(`${answerAt(slug)}/morning/now?${lang(locale)}`, { ...body({ to }), accept: [400, 403, 409, 502] }),
  mornings: () => request<{ set_up?: boolean; yesterday?: boolean; mail: { slug: string; title: string; to: string; problem?: string | null }[] }>("/simple/morning"),
  uses: (slug: string) => request<AnswerUses>(`${answerAt(slug)}/uses`),
  /** `was` is what the page showed, so that what somebody else has saved since is not written over unseen. */
  rename: (slug: string, title: string, was: string, locale: Locale) =>
    request<{ title: string }>(`${answerAt(slug)}?${lang(locale)}`, { ...body({ title, was: { title: was } }), method: "PATCH" }),
  /** On the reader's own front page, or off it. */
  onFront: (slug: string, on: boolean) => request(`${answerAt(slug)}/front`, { ...body({ on }), method: "PUT" }),
  /** The order of the answers that are there. */
  orderFront: (answers: string[]) => request("/simple/front/answers", { ...body({ answers }), method: "PUT" }),
  /** What stands under the answer's number, in a person's words. Empty is the page's own sentence. */
  rewrite: (slug: string, text: string, was: string, locale: Locale) =>
    request(`${answerAt(slug)}?${lang(locale)}`, { ...body({ text, was: { text: was } }), method: "PATCH" }),
  /** Give the answer's own chart another form. */
  reform: (slug: string, form: string, was: string | null | undefined, locale: Locale) =>
    request<{ form: string }>(`${answerAt(slug)}?${lang(locale)}`, { ...body({ form, ...(was ? { was: { form: was } } : {}) }), method: "PATCH" }),
  reportDrill: (id: string, slug: string, params: DrillParams, locale: Locale, skip = 0, of?: string) =>
    request<Drill>(`${reportAt(id)}/drill/${encodeURIComponent(slug)}?${drillQuery(params, locale, skip, of)}`, { accept: [403] }),
  drill: (slug: string, params: DrillParams, locale: Locale, reveal = false, skip = 0, of?: string, time?: string | null) =>
    request<Drill>(`${answerAt(slug)}/drill?${drillQuery(params, locale, skip, of)}${reveal ? "&reveal=1" : ""}${timed(time)}`, { accept: [403] }),

  vouchers: (by: string, value: string, locale: Locale) =>
    request<FoundVouchers>(`/simple/vouchers?${new URLSearchParams({ by, value, locale })}`, { accept: [403] }),

  /** What something that was flagged is odd beside: the other months of the account, or what else the supplier or the customer has. */
  beside: (flags: string[], voucher: string | undefined, locale: Locale) =>
    request<HeldAgainst>(`/simple/vouchers/beside?${new URLSearchParams([...flags.slice(0, 50).map((f) => ["flag", f]), ...(voucher ? [["voucher", voucher]] : []), ["locale", locale]])}`, { accept: [403] }),

  /** What came in from a source: rows, dates, vouchers and sums, table by table. */
  contents: (name: string, locale: Locale) => request<{ tables: TableContents[] }>(`/simple/sources/${encodeURIComponent(name)}/contents?locale=${locale}`),
  tables: () => request<{ tables: SourceTable[]; can_decide: boolean }>("/simple/tables"),
  /** `name` is a source's, or `schema.table` for a table that has none. */
  visibility: (name: string, locale: Locale) =>
    request<{ tables: ReviewTable[] }>(`/simple/sources/${encodeURIComponent(name)}/visibility?${lang(locale)}`, {
      accept: [403, 404, 409],
    }),
  renameSource: (name: string, label: string, was: string, locale: Locale) =>
    request<{ label: string }>(`/simple/sources/${encodeURIComponent(name)}/name?${lang(locale)}`, {
      method: "PUT",
      body: JSON.stringify({ label, was: { label: was } }),
      accept: [403, 404, 409],
    }),
  setOften: (name: string, selected: string) =>
    request(`/simple/sources/${encodeURIComponent(name)}/often`, { ...body({ selected }), method: "PUT", accept: [403, 404, 409] }),
  saveVisibility: (name: string, decisions: Decisions, people: SeenByPeople, locale: Locale) =>
    request<{ tables: ReviewTable[] }>(`/simple/sources/${encodeURIComponent(name)}/visibility?${lang(locale)}`, {
      method: "PUT",
      body: JSON.stringify({ decisions, people }),
      accept: [400],
    }),

  settings: () => request<Settings>("/simple/settings"),
  logo: () => request<{ logo: string | null }>("/simple/logo"),
  saveLogo: (picture: string | null, locale: Locale) => request<{ logo: string | null }>(`/simple/logo?${lang(locale)}`, { ...body({ picture }), method: "PUT", accept: [400] }),
  looks: () => request<Looks>("/simple/looks"),
  saveLook: (what: { look: Brand; id: string | null; company: boolean }, locale: Locale) =>
    request<Looks & { id: string }>(`/simple/looks?${lang(locale)}`, { ...body(what), method: "PUT", accept: [400] }),
  companyLook: (id: string | null, locale: Locale) => request<Looks>(`/simple/looks/company?${lang(locale)}`, { ...body({ id }), method: "PUT", accept: [400] }),
  deleteLook: (id: string, locale: Locale) => request<Looks>(`/simple/looks/${encodeURIComponent(id)}?${lang(locale)}`, { method: "DELETE" }),
  readThemeFile: (text: string, locale: Locale) =>
    request<{ look: SavedLook; left_out: string[] }>(`/simple/looks/read?${lang(locale)}`, { ...body({ text }), accept: [400] }),
  loadYesterday: () => request<{ loading: boolean }>("/simple/yesterday", { method: "POST", accept: [403, 409] }),
  yesterday: () => request<{ loading: boolean }>("/simple/yesterday"),
  mailAccount: () => request<MailAccount>("/simple/settings/mail", { accept: [403] }),
  /** A trial goes out first, and nothing is kept when it is not taken. */
  setMailAccount: (account: { kind: string; address: string; password: string; host?: string; port?: number }, locale: Locale) =>
    request<MailAccount>(`/simple/settings/mail?${lang(locale)}`, { ...body(account), method: "PUT", accept: [400, 403, 502] }),
  tryMailAccount: (locale: Locale) => request<{ to: string }>(`/simple/settings/mail/trial?${lang(locale)}`, { method: "POST", accept: [403, 409, 502] }),
  forgetMailAccount: () => request<MailAccount>("/simple/settings/mail", { method: "DELETE", accept: [403] }),
  saveHouse: (house: Partial<House>, was: House, locale: Locale) =>
    request<House>(`/simple/settings/house?${lang(locale)}`, { ...body({ ...house, was: Object.fromEntries(Object.keys(house).map((k) => [k, was[k as keyof House]])) }), method: "PUT", accept: [400] }),
  modelChoice: () => request<ModelChoice>("/config/model"),
  saveModelChoice: (model: string, effort: string) => request<ModelChoice>("/config/model", { ...body({ model, effort }), method: "PUT" }),
  saveCurrency: (currency: string) => request<Rules["currency"]>("/simple/settings/currency", { ...body({ currency }), method: "PUT" }),
  notes: (locale: Locale) => request<Notes>(`/simple/notes?${lang(locale)}`),
  addNote: (whose: "everyone" | "own", text: string, locale: Locale) =>
    request<Notes>(`/simple/notes?${lang(locale)}`, { ...body({ whose, text }), accept: [400] }),
  changeNote: (whose: Whose, note: string, change: NoteChange, locale: Locale) =>
    request<Notes>(noteAt(whose, note, locale), { ...body(change), method: "PUT", accept: [400, 404] }),
  removeNote: (whose: Whose, note: string, locale: Locale) =>
    request<Notes>(noteAt(whose, note, locale), { method: "DELETE", accept: [404] }),
  cash: (locale: Locale) => request<Cash>(`/simple/cash?${lang(locale)}`),
  addCashLine: (line: { day: string; amount: number; text: string }, locale: Locale) =>
    request<Cash>(`/simple/cash/lines?${lang(locale)}`, { ...body(line), accept: [400] }),
  removeCashLine: (id: string, locale: Locale) =>
    request<Cash>(`/simple/cash/lines/${encodeURIComponent(id)}?${lang(locale)}`, { method: "DELETE" }),
  matching: (locale: Locale, left: string, right: string, month: string) =>
    request<Matching>(`/simple/matching?${new URLSearchParams({ locale, left, right, month })}`, { accept: [400] }),
  rules: (locale: Locale) => request<Rules>(`/simple/rules?${lang(locale)}`),
  saveRules: (rules: Pick<Rules, "words" | "groups">, was: Pick<Rules, "words" | "groups">, locale: Locale) =>
    request<Pick<Rules, "words" | "groups">>(`/simple/rules?${lang(locale)}`, { ...body({ ...rules, was }), method: "PUT", accept: [400] }),
  lockMonths: (month: string | null, locale: Locale) =>
    request<Locked>(`/simple/settings/locked?${lang(locale)}`, { ...body({ month }), method: "PUT", accept: [400] }),

  /** `news`: only what moved since the last time this was asked. */
  moved: (answers: string[], news: boolean, locale: Locale) =>
    request<{ moved: MovedAnswer[] }>(`/simple/moved?${lang(locale)}&${answers.map((a) => `answer=${encodeURIComponent(a)}`).join("&")}${news ? "&new=true" : ""}`),

  reports: () => request<ReportList>("/simple/reports"),
  reportChoices: (locale: Locale, from?: { board: string | null; period: string | null }) =>
    request<ReportChoices>(
      `/simple/reports/new?${new URLSearchParams({ locale, ...(from?.board ? { board: from.board } : {}), ...(from?.period ? { period: from.period } : {}) })}`,
      { accept: [403, 404] },
    ),
  createReport: (data: { title: string; company: string; period: string; answers: string[]; choices?: ReportLook }, locale: Locale) =>
    request<{ id: string }>(`/simple/reports?${lang(locale)}`, { ...body(data), accept: [400] }),
  report: (id: string, locale: Locale, version?: number | null) =>
    request<Report>(`${reportAt(id)}?${lang(locale)}${version ? `&version=${version}` : ""}`, { accept: [403, 404] }),
  /** The vouchers that moved the figures from version `since` to `until`, or to now. */
  movedBy: (id: string, locale: Locale, since: number, until?: number) => {
    const between = `since=${since}${until ? `&until=${until}` : ""}`;
    return request<{ sections: Record<string, MovedBy> }>(`${reportAt(id)}/vouchers?${lang(locale)}&${between}`, {
      accept: [403, 404],
    });
  },
  reportFile: (id: string, version?: number | null) => fetched(`${reportAt(id)}/excel${version ? `?version=${version}` : ""}`),
  changeReport: (
    id: string,
    data: ReportText & { title?: string; company?: string; period?: string; answers?: string[]; was?: Record<string, unknown> },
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
  /** Saves the number as an answer, from the same place. */
  followFirstNumber: (locale: Locale) => request<{ slug: string }>(`/simple/first-number?${lang(locale)}`, { ...body({}), accept: [400, 403, 404, 409] }),
  takeAwayFirstNumber: () => request("/simple/first-number", { method: "DELETE" }),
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
