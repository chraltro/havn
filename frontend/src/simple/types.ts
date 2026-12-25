export type Locale = "nb" | "en";

export interface Action {
  id: string;
  label: string;
  kind: "primary" | "secondary" | "quiet";
  href?: string;
}

export interface Step {
  id: string;
  state: string;
  component: string;
  title: string;
  body: string | null;
  props: any;
  actions: Action[];
  free_text: { enabled: boolean; placeholder: string | null };
  progress: { index: number; total: number } | null;
  pending: boolean;
  poll_ms: number;
  error: string | null;
}

export interface Session {
  id: string;
  kind: string;
  state: string;
  locale: Locale;
  revision: number;
  updated_at: string;
  finished?: boolean;
}

export interface Payload {
  session: Session;
  step: Step;
}

export interface Column {
  name: string;
  type?: string;
  /** Masked for this reader: the header says so in words. */
  hidden?: boolean;
  /** What the answer calls the column; a ready question's columns are named by the dictionary. */
  label?: string;
}

export interface Table {
  columns: Column[];
  rows: any[][];
  row_count: number;
  truncated: boolean;
}

export interface Check {
  id: string;
  label: string;
  status: "pass" | "warn" | "fail";
  /** Absent for a reader who may not see every row the check adds up. */
  detail?: string;
}

export interface Headline {
  value: number | null;
  metric: string;
  grain: string | null;
  period: string | null;
  previous: number | null;
  previous_period: string | null;
  count: number | null;
  top: { label: string; value: number } | null;
  /** The answer's other numbers in the same period, and in the one before. */
  also?: { label: string; value: number; previous: number | null }[];
  /** What the figure counts: "%", "dager". */
  unit?: string | null;
  /** The number came out as something that cannot be, and is left out. */
  impossible?: boolean;
  /** Newest first. */
  periods: [string, number | null][];
  /** Set when the question was about a change: `value` and `period` are then the ones asked about. */
  comparison?: Comparison | null;
}

export interface Comparison {
  /** The number as it reads inside a sentence: "marginen". */
  name: string;
  period: string;
  previous_period: string;
  value: number | null;
  previous: number | null;
  change: number | null;
  assumed: "up" | "down" | null;
  /** Whether the direction the question took for granted is what happened. */
  holds: boolean | null;
  /** One of the periods has no number (any more). */
  missing: boolean;
  /** Largest effect first; the effects add up to `change`. */
  parts: { label: string; from: number; to: number; effect: number | null }[];
  /** The part the others were measured against, so that it moves nothing by itself. */
  relative_to?: string | null;
  /** What `groups` are: "Varegruppe". */
  by?: string | null;
  /** The number itself for each group, what the group moved the whole, and the part of it that moved the group most. */
  groups?: { label: string | null; from: number | null; to: number | null; effect: number; part: string | null }[];
  /** The groups that are not listed. */
  rest?: { count: number; effect: number } | null;
}

export interface Chart {
  type: string;
  x: string;
  y: string;
  series: string | null;
}

/** The drill query's parameters from one row; null where the row's cell is empty. */
export type DrillParams = Record<string, string | null>;

export interface Drill extends Table {
  aggregate_value: number | null;
  chain: { name: string; kind: string; label: string; row_count: number | null; last_built_at: string | null }[];
}

export interface AnswerCard {
  slug: string;
  title: string;
  updated_at: string | null;
  status: "ok" | "stale" | "failed";
  preview: { columns: string[]; rows: any[][] } | null;
  headline: Headline | null;
  chart?: Chart | null;
  /** The three largest rows, for an answer without a time in it. */
  bars?: [string | null, number][];
  caveat?: string | null;
  checks: Check[];
}

export interface Source {
  name: string;
  connector: string;
  label: string;
  tables: string[];
  rows: number;
  last_sync_at: string | null;
  status: "ok" | "failed" | "never";
  /** The rows came from a stand-in for the system the source is named after. */
  test_server?: boolean;
  /** Whose books these are, with the organisation number, when the system tells. */
  company?: string | null;
  /** A spreadsheet: another file can take its place. */
  replaceable?: boolean;
}

/** A table a question can read. `source` is null when it was loaded outside this view. */
export interface SourceTable {
  schema: string;
  name: string;
  source: string | null;
  columns: number;
  undecided: number;
}

export interface Home {
  workspace: { name: string };
  can_connect: boolean;
  can_ask: boolean;
  sources: Source[];
  /** Ready questions that have no saved answer yet, as a person asks them. */
  ready?: { id: string; text: string }[];
  answers: AnswerCard[];
  open_sessions: { id: string; kind: string; state: string; updated_at: string }[];
  /** Drafts a schedule made that nobody has prepared yet. */
  review?: (ReportCard & { refresh_failed: boolean })[];
}

export interface Answer {
  answer: {
    slug: string;
    title: string;
    summary: string;
    /** How the number differs from what was asked; absent from answers that say nothing about it. */
    caveat?: string | null;
    steps: string[];
    assumptions: string[];
    /** The tables it is read from. */
    sources?: string[];
  };
  headline: Headline | null;
  table: Table;
  chart: Chart | null;
  drill_params: string[] | null;
  checks: Check[];
  /** What the checks that agree were read from: "regnskapet". */
  against?: string[];
  checked_at: string | null;
  /** Updated since its checks were run. */
  stale?: boolean;
  freshness: { last_built_at: string | null; last_sync_at: string | null };
  /** `failed`: the newest finished run did not go through. */
  refresh: { running: boolean; failed: boolean };
  can: { refresh: boolean; delete: boolean };
}

export interface ReviewColumn {
  name: string;
  /** What the column is called in the spreadsheet it came from. */
  label?: string;
  type: string;
  visible: boolean;
  reason?: string;
}

export interface ReviewTable {
  schema: string;
  name: string;
  label: string;
  row_count: number;
  columns: ReviewColumn[];
}

export type Decisions = Record<string, Record<string, boolean>>;

export interface ReportPeriod {
  id: string;
  kind: "month" | "quarter" | "ytd";
  start: string;
  /** The first day after the period. */
  end: string;
}

export interface ReportCard {
  id: string;
  title: string;
  company: string;
  period: ReportPeriod;
  state: "draft" | "ready";
  prepared_at: string | null;
  review: boolean;
}

export interface ReportSchedule {
  id: string;
  title: string;
  period_kind: ReportPeriod["kind"];
  day: number;
  hour: number;
  next_run_at: string | null;
  /** False when nothing on the server starts jobs at their time. */
  scheduler_runs: boolean;
}

export interface ReportList {
  reports: ReportCard[];
  schedules: ReportSchedule[];
  has_answers: boolean;
  can: { edit: boolean; schedule: boolean };
}

export interface ReportChoices {
  title: string;
  company: string;
  period: string;
  periods: ReportPeriod[];
  answers: { slug: string; title: string; kind: "period" | "as_of"; split: boolean; failed: boolean; selected: boolean }[];
}

export interface ReportChange {
  kind: "previous" | "year_ago";
  period: ReportPeriod;
  value: number;
  difference: number;
  percent: number | null;
}

/** One answer in a report. A section with a `problem` has none of the figures. */
export interface ReportSection {
  slug: string;
  title: string;
  comment: string;
  checks: Check[];
  limited: boolean;
  problem: "coarser" | "hidden" | "failed" | "deleted" | "withheld" | null;
  kind?: "period" | "as_of";
  metric?: string;
  label?: string | null;
  unit?: string | null;
  /** The period one row covers, on a section whose problem is "coarser". */
  grain?: "quarter" | "year";
  value?: number | null;
  changes?: ReportChange[];
  /** Oldest first; null where the data has no row. */
  chart?: { form: "columns" | "line"; grain: string; points: [string, number | null][] } | null;
  table?: Table | null;
  checked_at?: string | null;
  loaded_at?: string | null;
  built_at?: string | null;
  /** The last month there is data for, when that is before the period's end. */
  data_until?: string | null;
  loaded_early?: boolean;
  by_week?: boolean;
}

export interface ReportContent {
  title: string;
  company: string;
  period: ReportPeriod;
  summary: string;
  locale: Locale;
  sections: ReportSection[];
  refresh_failed: { at: string; loaded_at: string | null } | null;
  prepared_at: string | null;
}

export interface SharedReportData extends ReportContent {
  expires_at: string;
}

export interface ReportLink {
  id: string;
  token_hint: string;
  status: "active" | "expired" | "revoked";
  created_at: string;
  created_by: string;
  expires_at: string;
  view_count: number;
  last_viewed_at: string | null;
}

export interface Report extends ReportContent {
  id: string;
  state: "draft" | "ready";
  digest: string | null;
  prepared_by: string | null;
  newer_data: boolean;
  schedule: ReportSchedule | null;
  links: ReportLink[];
  sharing: { enabled: boolean; days: number[] };
  can: { edit: boolean; schedule: boolean };
}

export interface ReportText {
  summary?: string;
  comments?: Record<string, string>;
}
