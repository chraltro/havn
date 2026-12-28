import type { Left } from "../charts/fold";
import type { ChartConfig } from "../charts/types";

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
  /** Its names begin with a number that is only there to sort them by ("1 mandag"). */
  numbered?: boolean;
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
  /** The part of `period` and of `previous_period` the figures are for, when that is not all of it. */
  span?: [string, string] | null;
  previous_span?: [string, string] | null;
  /** The day a figure without a period is about: the last date in the data that it counts up to. */
  as_of?: string | null;
  count: number | null;
  /** The first of them in the order the question asked for; `lowest` when that is from below. */
  top: { label: string; value: number; lowest?: boolean; metric?: string } | null;
  /** The answer's other numbers in the same period, and in the one before. */
  also?: { label: string; value: number; previous: number | null; unit?: string | null }[];
  /** What the figure is of, when it stands above a list. */
  of?: FigureOf | null;
  /** The figure is a share, and is the whole or nothing of it. */
  share?: "all" | "none" | null;
  /** The newest period is still running. */
  unfinished?: Unfinished | null;
  /** What the figure counts: "%", "dager". */
  unit?: string | null;
  /** The number came out as something that cannot be, and is left out. */
  impossible?: boolean;
  /** Newest first. */
  periods: [string, number | null][];
  /** Set when the question was about a change: `value` and `period` are then the ones asked about. */
  comparison?: Comparison | null;
  /** What the chart is drawn from; null for one number over time, which `periods` holds. */
  picture?: Picture | null;
  /** What someone has said of how the chart is to look, as the chart engine takes it (engine/dashboards/look.py). */
  look?: ChartConfig | null;
  /** Which of the periods shown the data has only a part of. */
  covers?: string | null;
}

/** What one number above a list is of (engine/dashboards/pictures.py `figure_of`). */
export type FigureOf =
  /** All of the names, added up or worked out as one. `count` is null when nobody counted them. */
  | { kind: "all"; count: number | null; adds: boolean }
  /** The ones the question named a number of; `value` is those together. */
  | { kind: "listed"; count: number; value: number; of: number; order: "asc" | "desc" | "own"; ends: [number, number] | null }
  /** The names have no number together. */
  | { kind: "none" };

/** The period that begins at `at` holds the months before `until`; null there when nothing shorter is known. */
export interface Unfinished {
  at: string;
  until: string | null;
}

/** A chart as the server works it out (engine/dashboards/pictures.py): the same for an answer, a tile and a report. */
export interface Picture {
  form: "line" | "column" | "combo" | "stacked" | "grouped" | "stacked100" | "lines" | "bars" | "pie";
  /** Set when time stands along the axis; the rows are then oldest first. */
  grain: string | null;
  /** What stands along the axis, then a number per series. */
  rows: [string | null, ...(number | null)[]][];
  series: {
    /** A metric, or a name the answer is split by. */
    name: string | null;
    metric: string;
    /** The answer's word for a metric. */
    label?: string;
    unit: string | null;
    panel: number;
    mark: "column" | "line" | "stack" | "slice";
    /** Read against a scale of its own on the right: someone asked for one chart. */
    axis?: "right";
    /** Everything that is not shown on its own. */
    rest: boolean;
  }[];
  /** How many names there are, and how many of them are shown. */
  names: number | null;
  shown: number | null;
  /** How many of them are from each end, when both were asked for. */
  ends?: [number, number] | null;
  /** The ones along the axis are not from an end: some are there so that every series has a place. */
  picked?: boolean;
  /** The names stand in order by this other column, and are written with it. */
  sorted_by?: string;
  sorted_label?: string;
  /** How the names stand: from the lowest, from the largest, or in an order of their own. */
  order: "asc" | "desc" | "own";
  /** Set when each series is a name or a period. */
  split?: string;
  split_grain?: string | null;
  split_order?: "asc" | "desc" | "last";
  /** The same count for the names along the axis, when the series are names too. */
  along?: number | null;
  along_shown?: number | null;
  /** The last slice or bar is the rest. */
  rest?: boolean;
  /** What the rest is made of, where the reader may open it. */
  left?: Left | null;
  /** The numbers are parts of a whole, and what that is. */
  adds?: boolean;
  whole?: number | null;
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
  /** The data does not cover the same part of the two periods, so nothing is compared. */
  uneven?: boolean;
  /** What is compared, when it is not the whole periods. */
  spans?: { period: [string, string]; previous_period: [string, string] } | null;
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
  y: string | string[];
  series: string | null;
  /** How many the question named: "de 20 største". */
  top?: number | null;
  /** And how many from the other end: "de 3 største og de 3 minste". */
  bottom?: number | null;
}

/** The drill query's parameters from one row; null where the row's cell is empty. */
export type DrillParams = Record<string, string | null>;

export interface Drill extends Table {
  aggregate_value: number | null;
  chain: { name: string; kind: string; label: string; row_count: number | null; last_built_at: string | null }[];
}

/** A number that can be chosen for a figure made by hand: what it can be split by and shown per. */
export interface NumberChoice {
  metric: string;
  /** The word an answer has for it; none where the page's own word for the column is to be used. */
  label: string | null;
  description: string | null;
  /** The answer it was last used in. */
  used_in: string | null;
  splits: { name: string; label: string | null }[];
  steps: string[];
  /** What it stands as in a list where two numbers have one word: the word and the answer it was used in. */
  listed?: string;
}

/** What someone chose: a number, and perhaps a split, a length of time and the names to keep. */
export interface ByHand {
  metric: string;
  split?: string | null;
  step?: string | null;
  only?: (string | null)[];
}

export interface NumberPreview {
  headline: Headline | null;
  table: Table;
  /** Every name of the split, also those that are left out. */
  names: (string | null)[];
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
  /** Null for a reader a row policy keeps some of the rows from. */
  rows: number | null;
  last_sync_at: string | null;
  status: "ok" | "failed" | "never";
  /** Why the last load failed, and what to do about it. */
  problem?: string | null;
  /** It is loaded with a login or an address somebody filled in, which can be changed. */
  has_login?: boolean;
  has_tables?: boolean;
  /** The rows came from a stand-in for the system the source is named after. */
  test_server?: boolean;
  /** Whose books these are, with the organisation number, when the system tells. */
  company?: string | null;
  /** A spreadsheet: another file can take its place. */
  replaceable?: boolean;
}

/** What a person may do: see, ask as well, or also connect sources and invite others. */
export type May = "see" | "ask" | "connect";

export interface Settings {
  can_manage: boolean;
  logins?: boolean;
  people?: { username: string; name: string; may: May; simple_only: boolean }[];
  model?: { provider: string; name: string; ready: boolean };
  usage?: { month: string; tokens: number; cap: number | null; cap_reached: boolean };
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
  /** There are tables to ask about, also when no source is connected here. */
  has_data?: boolean;
  /** May load a source again. */
  can_load?: boolean;
  sources: Source[];
  /** Ready questions that have no saved answer yet, as a person asks them. */
  ready?: { id: string; text: string }[];
  answers: AnswerCard[];
  /** The answers' numbers are still to come. */
  pending?: boolean;
  open_sessions: { id: string; kind: string; state: string; updated_at: string; about?: string | null }[];
  /** Drafts a schedule made that nobody has prepared yet. */
  review?: (ReportCard & { refresh_failed: boolean })[];
}

/** What the language model wrote about an answer's figures. */
export interface Explanation {
  text: string;
  written_at: string;
  /** "Claude", or null for another model. */
  by?: string | null;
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
    /** The table the answer is in outside this view, and the file an engineer changes it in. */
    outside?: { table: string; file: string | null } | null;
  };
  headline: Headline | null;
  explanation?: Explanation | null;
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
  /** `explain`: there is no text about the numbers as they are now, and one can be written. */
  /** What its own chart is shown as, and what it can be. */
  form?: string;
  forms?: string[];
  can: { refresh: boolean; delete: boolean; rename?: boolean; ask?: boolean; explain?: boolean };
}

export interface ReviewColumn {
  name: string;
  /** Nobody has saved a choice for it: `visible` is a suggestion, and the model does not see it. */
  undecided?: boolean;
  /** What the column is called in the spreadsheet it came from. */
  label?: string;
  type: string;
  visible: boolean;
  /** Hidden by an engineer's policy or by the column it is made of: not chosen here. */
  fixed?: boolean;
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
  can: { edit: boolean; schedule: boolean; describe?: boolean };
}

export interface ReportChoices {
  title: string;
  company: string;
  period: string;
  periods: ReportPeriod[];
  answers: { slug: string; title: string; kind: "period" | "as_of"; split: boolean; failed: boolean; selected: boolean; how?: string }[];
  /** Whether the language model can suggest a report from a sentence. */
  can_describe?: boolean;
}

export interface ReportChange {
  kind: "previous" | "year_ago";
  period: ReportPeriod;
  value: number;
  difference: number;
  percent: number | null;
}

/** One answer in a report. A section with a `problem` has none of the figures. */
/** What a report's page knows about one box of words. */
export interface ReportWords {
  /** A text by the language model that nobody has saved as theirs. */
  draft?: { text: string; by: string | null; written_at: string } | null;
  /** The figures are others than those the text was written from. */
  outdated?: boolean;
  /** Why the language model wrote nothing here. */
  skipped?: "check" | "limited" | "hidden" | "dropped" | null;
}

export interface ReportSection extends ReportWords {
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
  /** Not on a report that was prepared before there was one. */
  picture?: Picture | null;
  /** What someone has said of how the chart is to look, as the chart engine takes it (engine/dashboards/look.py). */
  look?: ChartConfig | null;
  table?: Table | null;
  checked_at?: string | null;
  loaded_at?: string | null;
  /** The last date in the data a figure without a period counts up to. */
  as_of?: string | null;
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
  /** The words about the summary, and which figures each section shows. On a draft. */
  summary_text?: ReportWords | null;
  figures?: Record<string, string>;
  prepared_by: string | null;
  newer_data: boolean;
  schedule: ReportSchedule | null;
  links: ReportLink[];
  sharing: { enabled: boolean; days: number[] };
  can: { edit: boolean; schedule: boolean; draft?: boolean };
}

export interface ReportText {
  /** The figures on the page while the words were written. */
  figures?: Record<string, string>;
  summary?: string;
  comments?: Record<string, string>;
}

export interface ExportFile {
  name: string;
  size: number;
  made_at: string;
}

export interface ExportRun {
  status: string;
  at: string;
  duration_ms: number | null;
  error: string | null;
}

export type ExportSchedule = "daily" | "weekly" | "monthly" | "manual";

export interface ExportMay {
  make: boolean;
  run: boolean;
  /** The files hold what the last run could see, so they are for someone no mask applies to. */
  fetch: boolean;
  engineer: boolean;
}

export interface ExportCard {
  name: string;
  /** Where the script is in the project. */
  path: string;
  title: string;
  description: string;
  last_run: ExportRun | null;
  files: ExportFile[];
  /** Whether its files go in the folder havn gives it; one that decides for itself has none listed. */
  uses_out: boolean;
  running: boolean;
  /** Null for a schedule set some other way, in the engineer view. */
  schedule: ExportSchedule | null;
}

export interface ExportList {
  exports: ExportCard[];
  can: ExportMay;
}

export interface ExportPage extends Omit<ExportCard, "schedule"> {
  schedule: { selected: ExportSchedule | null; cron: string | null; timezone: string; options: ExportSchedule[]; scheduler_runs?: boolean };
  can: ExportMay;
}

export interface ExportPreview {
  ok: boolean;
  error: string | null;
  children: import("./parts/Shown").ShownChild[];
}
