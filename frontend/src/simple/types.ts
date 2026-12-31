import type { Without } from "../table/differences";
import type { Per } from "../table/subtotals";
import type { Left } from "../charts/fold";
import type { ColumnFormat } from "../charts/cellFormat";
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
  /** What the person wrote to start it, in their own words. */
  asked?: string | null;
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
  /** Covered in a file's preview until somebody asks to see it. */
  private?: boolean;
  /** What the answer calls the column; a ready question's columns are named by the dictionary. */
  label?: string;
  /** Its names begin with a number that is only there to sort them by ("1 mandag"). */
  numbered?: boolean;
  /** Accounts as a reader of English sees them, by the name in the data. */
  names?: Record<string, string>;
  /** Its rows can be added up. */
  adds?: boolean;
  /** The currency, where it holds amounts. */
  unit?: string;
  /** For a share, which cannot be added up: what it is of all the rows. */
  total?: number | null;
  /** Its numbers are percentages. */
  percent?: boolean;
}

export interface Table {
  columns: Column[];
  rows: any[][];
  row_count: number;
  truncated: boolean;
  /** How many are shown from the start and from the end, when `rows` has more than a page is to begin with. */
  ends?: [number, number];
  /** The rows shown to begin with, by their place, where they are more than the ones at the ends. */
  at?: number[];
  /** The sum of each column over all rows there are, where a tile has several that can be added up. */
  sums?: (number | null)[];
  /** The column it has a sum for each value of from the start, where that was asked for. */
  by?: string;
  /** What all the rows down to one of them come to, by its own name. The one after the last names the sum of the table. */
  stops?: { after: number; name: string }[];
  /** The row the figure over the table is from, where the rows keep their own order. */
  marked?: any[];
  /** What each column comes to for all the rows, where a line of totals was asked for in the engineer view. */
  totals?: (number | null)[];
  /** The rows the total of a difference is not of, since they lack one of the two it is the difference of. */
  without?: Without[];
  /** The columns with words that come again, which the table can have a sum for each of. */
  divides?: string[];
  /** The sum for each value of the column `by`, of all the rows there are. The rows of a value stand together. */
  per?: Per;
  /** How the chart its numbers are from writes them. */
  written?: ChartConfig & { columnFormats?: Record<string, ColumnFormat> };
}

export interface Check {
  id: string;
  label: string;
  status: "pass" | "warn" | "fail";
  /** Absent for a reader who may not see every row the check adds up. */
  detail?: string;
  /** The answer's number, where the check compared it with another. */
  left?: string | null;
  /** How many rows found nothing to go with, where so few did not that the check agrees. */
  missing?: number;
}

/** The day that is not loaded yet, and when the next load begins by itself. */
export interface NotLoaded {
  day: string;
  at: string | null;
  /** It is on its way now. */
  loading?: boolean;
  /** The page sets it going: it loads by itself, and has not been tried today. */
  starts?: boolean;
}

export interface Headline {
  value: number | null;
  /** It has amounts of money, nothing says in which currency, and the reader can say it. */
  asks_currency?: boolean;
  /** Said to somebody who sees only a part of the rows behind it. */
  yours?: string | null;
  metric: string;
  /** What the answer calls it in words. */
  label?: string | null;
  /** The type of the number, which tells an amount from a count. */
  type?: string | null;
  grain: string | null;
  period: string | null;
  previous: number | null;
  previous_period: string | null;
  /** The part of `period` and of `previous_period` the figures are for, when that is not all of it. */
  span?: [string, string] | null;
  previous_span?: [string, string] | null;
  /** The day a figure without a period is about: the last date in the data that it counts up to. */
  as_of?: string | null;
  /** What such a figure is added up over: its first day, and the day after its last. */
  held?: [string, string] | null;
  /** The dates it is held against, where it is the difference between two stretches of time. */
  held_before?: [string, string] | null;
  /** The month, quarter or year the name of a figure without a period gives: its kind and its first day. */
  about?: [string, string] | null;
  /** The period of the figure is not over; `day` is the last one it holds, when that is known. */
  so_far?: { day: string | null } | null;
  /** Where the figure is a balance at the end of its period: the day after. */
  stands?: string | null;
  count: number | null;
  /** The first of them in the order the question asked for; `lowest` when that is from below. */
  top: { label: string; value: number; lowest?: boolean; metric?: string; called?: string | null; unit?: string | null } | null;
  /** The answer's other numbers in the same period, and in the one before. */
  also?: { label: string; value: number; previous: number | null; unit?: string | null; of?: "all" | "one" | "highest" | "lowest" | null }[];
  /** What the figure is of, when it stands above a list. */
  of?: FigureOf | null;
  /** The question is which of them it is: the name that answers it, and its number. */
  lead?: Lead | null;
  /** The part of the company or of the data it is of, as it reads in a sentence: "i nettbutikken". */
  among?: string | null;
  /** What the figure is called, where the answer has several and the title does not say which one it is. */
  called?: string | null;
  /** The figure is a share, and is the whole or nothing of it. */
  share?: "all" | "none" | null;
  /** The newest period is still running. */
  unfinished?: Unfinished | null;
  /** How the day stands against the same day of the week lately, in a sentence. */
  than_usual?: string | null;
  /** What was left of the web shop's day, in a sentence. */
  left?: string | null;
  /** The figure is of an earlier day than yesterday, because yesterday is not loaded yet. */
  late?: NotLoaded | null;
  /** Whether a day's amount is with VAT, in words. */
  basis?: string | null;
  /** What the figure counts: "%", "dager". */
  unit?: string | null;
  /** The number came out as something that cannot be, and is left out. */
  impossible?: boolean;
  /** Something here is not shown, because it is about too few people. */
  few?: boolean;
  /** Newest first. */
  periods: [string, number | null][];
  /** Set when the question was about a change: `value` and `period` are then the ones asked about. */
  comparison?: Comparison | null;
  /** The budget the answer has beside its figure, for the same period. */
  budget?: Budget | null;
  /** What the chart is drawn from; null for one number over time, which `periods` holds. */
  picture?: Picture | null;
  /** What someone has said of how the chart is to look, as the chart engine takes it (engine/dashboards/look.py). */
  look?: ChartConfig | null;
  /** The names an answer to who or which opens with, in place of a number of all of them. */
  opening?: Opening | null;
  /** Which of the periods shown the data has only a part of. */
  covers?: string | null;
}

/** What is said to a question or an objection under an answer (engine/wizard/texts/replies.py). */
export interface ReplyTo {
  asked: string;
  /** What the lines are, where they are how it is calculated. */
  first: string | null;
  lines: string[];
  /** The answer on the page does not hold what was asked: it is a question of its own. */
  not_here?: boolean;
}

export interface OpeningRow {
  label: string;
  value: number;
  text: string;
}

/** What an answer to who or which opens with (engine/wizard/numbers/openings.py). Every text is the server's. */
export interface Opening {
  rows: OpeningRow[];
  /** What the numbers are, where the title does not say it. */
  about: string | null;
  /** What the names that are not listed do or have together. */
  rest: string | null;
  /** What all of them come to, where they can be added up, for a place with names of its own. */
  total?: string | null;
  /** The part of the company and the time it is of. */
  where: string | null;
}

export interface Lead {
  label: string;
  value: number;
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
  /** The last day there is something in, where the months do not say it. */
  day?: string | null;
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
    /** What the database calls the kind of number it is. */
    type?: string | null;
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
  /** What the names along the axis are names of. */
  x?: string | null;
  /** The chart somebody chose, where it has no room for these numbers. */
  not_as?: "treemap" | "funnel" | "stacked_area" | "map";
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
  /** The same chart with every name, where this one shows only some of them. */
  all?: Picture | null;
  /** Another chart of the same numbers than the usual one for its form, such as a donut for a pie. */
  kind?: "area" | "stacked_area" | "heatmap" | "bar" | "waterfall" | "treemap" | "funnel" | "map" | "donut";
  /** What else is known of a name in words, such as an address. */
  beside?: Record<string, string>;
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
  /** Another chart of the same numbers, chosen by hand. */
  kind?: Picture["kind"];
}

/** The drill query's parameters from one row; null where the row's cell is empty. */
export type DrillParams = Record<string, string | null>;

export interface Drill extends Table {
  /** The rows are from a table that has the number worked out already, so that they do not prove it. */
  saved?: boolean;
  /** Orders among the rows with the same line twice. */
  repeated?: string | null;
  aggregate_value: number | null;
  /** How the number is worked out, in place of rows, when it belongs to what was pressed: the length of a city's name is not made of the customers there. */
  steps?: string[];
  /** For a balance: what it was before the period, in words, and how many rows belong to the period. */
  opening?: { text: string; rows: number } | null;
  /** How old the unpaid bills among the rows are. */
  ages?: string | null;
  /** What the number is put together from. A line has a column's name, an account's own, or how many small ones it stands for. */
  parts?: { name?: string; label?: string | null; rest?: number; value: number }[];
  /** The SQL of the number in one line. */
  sql?: string | null;
  /** The name that was pressed: those that look like it in the same answer, and what other answers say of it. */
  about?: {
    name: string;
    like: { name: string; value: number | null }[];
    column: Column | null;
    numbers: { slug: string; title: string; as_of: string | null; columns: Column[]; row: unknown[] }[];
  } | null;
  /** How the number comes from the rows: the column it is counted, added up or an average of, and the one it is divided by. */
  made?: { how: "count" | "sum" | "avg" | "median" | "min" | "max" | "ratio" | "share"; column: string | null; per: string | null } | null;
  /** The columns whose values open the voucher they belong to. */
  leads?: string[];
  /** How the number is worked out, a step for each. */
  how?: string[];
  /** Whether everything behind it was loaded, as the source's own totals say it, and when that was. */
  loaded?: Check[];
  loaded_at?: string | null;
  /** The tables on the way. `short` is a few words for each, `from` the ones among them it is made from. */
  chain: { name: string; kind: string; label: string; words?: string; short?: string; from?: string[]; row_count: number | null; last_built_at: string | null }[];
}

/** The vouchers behind a voucher's or an invoice's number, each with all its postings and where it opens in the source. */
export interface FoundVouchers {
  vouchers: { number: string; day: string | null; address: string | null; table: Table }[];
  more: boolean;
  source: string | null;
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
  /** The table of a source it is read straight from. */
  group?: string;
  /** The dates it can go by, where there is more than one. */
  dates?: { name: string; label: string }[];
}

/** A name in the data, as it is there. */
export type SplitName = string | number | boolean | null;

/** What someone chose: a number, and perhaps a split, a length of time and the names to keep. */
export interface ByHand {
  metric: string;
  split?: string | null;
  step?: string | null;
  only?: SplitName[];
  day?: string | null;
}

export interface NumberPreview {
  headline: Headline | null;
  table: Table;
  /** Every name of the split, also those that are left out, and what each is called. */
  names: SplitName[];
  names_as: SplitName[];
}

export interface AnswerCard {
  slug: string;
  title: string;
  updated_at: string | null;
  /** The stretch of time its numbers are of. */
  time?: string | null;
  status: "ok" | "stale" | "failed";
  preview: { columns: string[]; rows: any[][] } | null;
  headline: Headline | null;
  chart?: Chart | null;
  /** The reader has put it on their front page: when, which is also the order there. */
  front?: string | null;
  /** The three largest rows, for an answer without a time in it. */
  bars?: [string | null, number][];
  caveat?: string | null;
  checks: Check[];
}

/** What a saved answer is on, and what only it uses. */
export interface AnswerUses {
  dashboards: string[];
  reports: string[];
  /** The links to it that work, and how often they have been opened. */
  links?: number;
  views?: number;
  tables: string[];
  jobs: number;
}

/** What is in one table of a source. What it does not have is left out. */
export interface TableContents {
  name: string;
  label: string;
  rows?: number;
  first?: string;
  last?: string;
  vouchers?: number;
  debit?: number;
  credit?: number;
  sums?: { column: string; label: string; sum: number }[];
  /** Somebody keeps some of the rows from this reader. */
  withheld?: boolean;
  /** Where it differs from the source's own trial balance, the largest first. `count` is of them all. */
  apart?: { with: string; count: number; rows: { account: string; month: string; stated: number; loaded: number; difference: number }[] } | null;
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
  /** Made in the engineer view or by a script: loaded here, and changed there. */
  outside?: boolean;
  /** The rows came from a stand-in for the system the source is named after. */
  test_server?: boolean;
  /** Invented rows that came with havn. */
  sample?: boolean;
  /** Whose books these are, with the organisation number, when the system tells. */
  company?: string | null;
  /** What was loaded, held against the source's own trial balance (engine/control_totals.py). `accounts` is how many differ. */
  books?: { status: "agrees" | "differs" | "unknown"; with: string; at: string | null; accounts: number; problem: string | null } | null;
  /** A spreadsheet: another file can take its place. */
  /** A file this reader uploaded. */
  mine?: boolean;
  replaceable?: boolean;
  /** When it is loaded by itself: `selected` is null for a time set in the engineer view, `with` are the sources that follow it, and `asleep` is that nothing starts by itself on this server. */
  often?: { selected: "daily" | "weekly" | "hourly" | "manual" | null; next: string | null; with: string[]; asleep?: boolean };
}

/** An answer by e-mail in the morning (engine/wizard/meetings/morning_mail.py): `mail` is whether e-mail is set up here at all. */
export interface Morning {
  mail: boolean;
  by_itself: boolean;
  on: { to: string; sent: string | null; problem: string | null } | null;
  /** Where the person's last one goes, or the address there is reason to think is theirs. */
  last: string | null;
}

/** Yesterday's sales among the slugs of answers, for the e-mail in the morning. */
export const YESTERDAY = "@yesterday";

/** The mail account e-mail is sent from (engine/wizard/meetings/mail_account.py). The password is never read back. */
export interface MailAccount {
  set_up: boolean;
  kind?: "gmail" | "microsoft" | "other";
  address?: string;
  host?: string;
  port?: number;
}

/** What a person may do: see, ask as well, or also connect sources and invite others. */
export type May = "see" | "ask" | "connect";

/** What the workspace has decided about its numbers. */
export interface House {
  smallest_group: number;
  /** Every question stops at its plan before it is calculated. */
  plan_first: boolean;
  /** Whether a saved answer is committed, where the project has a Git repository. */
  commit_answers?: boolean;
  /** The day a week begins on, 0 for Monday. */
  week_starts: number;
  /** The invoice a payment is counted against: the one it was posted on, or the customer's oldest. */
  payments: "invoice" | "oldest";
  payments_changed: { at: string; by: string; before: string } | null;
}

/** Months whose figures stand still in answers, dashboards and reports. */
export interface Locked {
  /** The last of them, YYYY-MM, or null. */
  month: string | null;
  by: string | null;
  at: string | null;
  /** The ones that can be chosen, newest first. */
  months: string[];
}

/** Whose a note is: for everybody, the reader's own, or a suggestion that waits. */
export type Whose = "everyone" | "own" | "suggested";

export interface Note {
  id: string;
  text: string;
  by?: string | null;
  at?: string | null;
  paused?: boolean;
}

export interface NoteChange {
  text?: string;
  paused?: boolean;
  /** Take a suggestion in, or give a note of one's own to everybody. */
  for_everyone?: boolean;
}

/** What havn is to remember. */
export interface Notes extends Record<Whose, Note[]> {
  /** May write those that are for everybody. Others suggest. */
  can_write: boolean;
  /** There are no accounts here: one list is enough. */
  alone: boolean;
}

/** What an answer has to do with the notes. */
export interface Noted {
  followed: Note[];
  /** The reader's own that would change what a number means, and so were not followed. */
  against: Note[];
  /** What the reader put right, as a note. `counts`: it is about what a number holds. */
  remember: { text: string; counts: boolean } | null;
  can_write: boolean;
  alone: boolean;
}

/** What words mean in this company, which accounts its groups hold, and what is decided for every number. */
export interface Rules {
  words: { word: string; means: string }[];
  /** `accounts` is written as "5000-5999, 7100". */
  groups: { name: string; accounts: string }[];
  /** The chart of accounts of the books, or nothing without books. */
  accounts: { number: number; name: string }[];
  can_change: boolean;
  /** May decide what every number follows, such as the smallest group that is shown. */
  can_manage: boolean;
  house: House;
  /** The currency amounts are in: `set` here, and `used`, which is it or that of the accounts. */
  currency: { set: string | null; used: string | null };
  /** The project has a Git repository. */
  in_git?: boolean;
  /** Saved answers that calculate their weeks from another day. */
  other_weeks: { slug: string; title: string }[];
  locked: Locked;
}

export interface Settings {
  can_manage: boolean;
  logins?: boolean;
  /** ``code``: as somebody who may ask questions, they can run code in the engineer view. */
  people?: { username: string; name: string; may: May; simple_only: boolean; code?: boolean; /** Some rows are kept from them. */ limited?: boolean }[];
  model?: { provider: string; name: string; ready: boolean; own_sign_in?: boolean };
  usage?: { month: string; questions?: number; tokens: number; cap: number | null; cap_reached: boolean };
}

/** One table on the page about what somebody sees. */
export interface SeenTable {
  table: string;
  label: string;
  /** ``follows``: the rows that belong to the ones they see in another table. */
  rows: "all" | "some" | "none" | "follows";
  of: number;
  sees?: number;
  column?: string;
  column_label?: string;
  values?: string[];
  follows?: string;
  /** Limited by a policy made in the engineer view too. */
  elsewhere: boolean;
}

/** A table a question can read. `source` is null when it was loaded outside this view. */
export interface SourceTable {
  schema: string;
  name: string;
  source: string | null;
  /** The source as people call it, or the table itself in plain words. */
  label: string;
  columns: number;
  undecided: number;
}

export interface Made {
  answers: boolean;
  dashboards: boolean;
  reports: boolean;
}

export interface Home {
  workspace: { name: string };
  can_connect: boolean;
  /** May upload files of their own, also without the right to connect systems. */
  can_upload?: boolean;
  /** A number havn chose before there was an answer. It stays until somebody takes it away or follows it. */
  first_number?: { from: "shop" | "books"; start: string; end: string; value: number; unit?: string | null; yesterday: boolean; than_usual?: string | null; left?: string | null } | null;
  /** Yesterday is not loaded yet. */
  late?: NotLoaded | null;
  /** What others have asked an administrator to connect. */
  asked?: { id: string; at: string; name: string; what: string; share?: Pick<SentLink, "kind" | "about"> | null }[];
  can_ask: boolean;
  /** Power BI and Tableau can connect; otherwise only Excel can. */
  bi?: boolean;
  /** Has put a figure together before. */
  by_hand?: boolean;
  /** Signed in with a password somebody else made. */
  given_password?: boolean;
  /** There are tables to ask about, also when no source is connected here. */
  has_data?: boolean;
  /** May load a source again. */
  can_load?: boolean;
  /** Whether e-mail can be sent from here, or this person can set it up. */
  can_mail?: boolean;
  /** Whether the questions go to Claude, or to another language model. */
  claude?: boolean;
  /** What there is of each kind. */
  made?: Made;
  sources: Source[];
  /** Ready questions that have no saved answer yet, as a person asks them. */
  ready?: { id: string; text: string; ask?: string }[];
  answers: AnswerCard[];
  /** The answers' numbers are still to come. */
  pending?: boolean;
  open_sessions: { id: string; kind: string; state: string; updated_at: string; about?: string | null; private?: boolean }[];
  /** What the person has asked before, saved or not, the last first. */
  recent?: Asked[];
  /** Drafts a schedule made that nobody has prepared yet. */
  review?: (ReportCard & { refresh_failed: boolean })[];
  /** Lists of rows that wait for somebody to judge them. */
  judge?: { model: string; about: string; open: number }[];
}

/** Something asked before (engine/wizard/saved/asked_before.py): `id` when the answer is not saved, `slug` when it is, `deleted` when it can be had back. */
export interface Asked {
  id?: string;
  slug?: string;
  deleted?: string;
  text?: string | null;
  private?: boolean;
  /** The text is the answer's name, and not what was asked. */
  changed?: boolean;
  /** An answer in words that is saved. */
  kept?: boolean;
  at: string;
}

/** What the language model wrote about an answer's figures. */
export interface Explanation {
  text: string;
  written_at: string;
  /** "Claude", or null for another model. */
  by?: string | null;
  /** A person wrote it. */
  own?: boolean;
  /** Written by a person before the numbers changed. */
  other_numbers?: boolean;
}

/** A name that stands for more than one number: each of them over the same dates, and why they differ. */
export interface OneName {
  name: string;
  count: number;
  /** The dates in words. */
  span: string | null;
  items: { slug: string; title: string; label: string; value: number; from: string }[];
  why: string[];
  /** Between the two, when there are two. */
  difference: number | null;
  unit: string | null;
}

/** The stretch of time an answer's numbers are of, and those it can be shown for (engine/wizard/numbers/shown_period.py). */
export interface Over {
  id: string;
  label: string;
  choices: { id: string; label: string }[];
}

export interface Answer {
  time?: Over | null;
  /** Other answers where the name of this number means something else. */
  names?: OneName[];
  /** Set when its models were changed after its words were written: what they count now, and how to ask for new words. ``year`` when it is the data that went into a new one. */
  changed?: { models: string[]; now: string | null; ask: string; year?: number } | null;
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
    read_from?: string[];
    /** The table the answer is in outside this view, and the file an engineer changes it in. */
    outside?: { table: string; file: string | null } | null;
  };
  headline: Headline | null;
  /** Some of the rows are of accounts that nobody has given a line. */
  unplaced?: boolean;
  company?: string | null;
  explanation?: Explanation | null;
  /** The columns that stand as stars to everybody. */
  hidden?: string[];
  /** Every number here is made of something hidden, by the one named when it is one person. */
  shut?: { by: string | null } | null;
  /** The sources with invented data the number is made of. */
  samples?: string[];
  /** Names in it that may be one and the same, and what to ask to have them counted together. */
  alike?: { text: string; ask: string } | null;
  table: Table;
  chart: Chart | null;
  drill_params: string[] | null;
  /** The metrics whose numbers have rows behind them. */
  opens?: string[];
  checks: Check[];
  /** What the checks that agree were read from: "regnskapet". */
  against?: string[];
  checked_at: string | null;
  /** Updated since its checks were run. */
  stale?: boolean;
  /** It is on the reader's own front page. */
  front?: boolean;
  freshness: { last_built_at: string | null; last_sync_at: string | null; waits?: boolean };
  /** `failed`: the newest finished run did not go through. */
  refresh: { running: boolean; failed: boolean };
  /** `explain`: there is no text about the numbers as they are now, and one can be written. */
  /** What its own chart is shown as, and what it can be. */
  form?: string;
  forms?: string[];
  can: { refresh: boolean; delete: boolean; rename?: boolean; ask?: boolean; explain?: boolean; reveal?: boolean; share?: boolean; mail?: boolean };
}

/** What has moved in one answer since this reader saw it: `rows` are its names, then before and after. */
export interface MovedAnswer {
  slug: string;
  title: string;
  since: string;
  unit?: string | null;
  columns: Column[];
  total: [number | null, number | null] | null;
  rows: any[][];
  more: number;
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
  /** Hidden from the language model only. */
  people?: boolean;
  /** Can be left out of the load altogether. */
  optional?: boolean;
  /** Is left out of the load. */
  out?: boolean;
  /** Has no value in any row. */
  empty?: boolean;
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

/** By table, the columns that are not loaded at all. */
export type LeftOut = Record<string, string[]>;

/** By table, the hidden columns people see all the same. */
export type SeenByPeople = Record<string, string[]>;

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
  answers: { slug: string; title: string; kind: "period" | "as_of" | "tile"; split: boolean; failed: boolean; selected: boolean; how?: string; named?: boolean; stands?: "now" | "end" | "own" | "period" }[];
  /** Whose name is to stand on it, and what goes at its end. */
  author?: string | null;
  appendix?: { figures: boolean; checks: boolean };
  /** Every amount in it with two decimals. */
  ore?: boolean;
  /** The dashboards a new one can start from. */
  boards?: { id: string; title: string }[];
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
  /** It is counted now over what the reader has access to, in place of the figures the report has. */
  yours?: boolean;
  problem: "coarser" | "hidden" | "failed" | "deleted" | "withheld" | null;
  kind?: "period" | "as_of" | "tile";
  /** The period the section's own name gives, where that is not the report's. Absent on older reports. */
  period?: ReportPeriod | null;
  /** Where the figure is a balance: the day after the one it stands at. */
  stands?: string | null;
  metric?: string;
  label?: string | null;
  /** How the number differs from what was asked. */
  caveat?: string | null;
  /** The question is which of the names it is: the first in the table. */
  asks_which?: boolean;
  /** As in `Headline`. A report prepared before there was one may have `said`, whether to drop a product in words. */
  opening?: Opening | null;
  said?: string | null;
  among?: string | null;
  /** What the figure is called, where the title does not say which of several numbers it is. */
  called?: string | null;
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
  held?: [string, string] | null;
  held_before?: [string, string] | null;
  /** It is as it stood at the end of the report's period, and not as it is now. */
  period_end?: boolean;
  built_at?: string | null;
  /** The last month there is data for, when that is before the period's end. */
  data_until?: string | null;
  loaded_early?: boolean;
  by_week?: boolean;
  /** What the figure is made of, in a sentence or two. */
  about?: string | null;
  /** The budget, and what it is held against: `actual` is absent on older reports, where it is the section's figure. */
  budget?: Budget | null;
  /** The language model decided how it is calculated. */
  by_model?: boolean;
  /** A chart or table from a dashboard, that is no saved answer. */
  tile?: import("./dashboards").Tile | null;
  /** Whether it follows the period of the report. */
  dated?: boolean;
  /** The table shows something the bars do not. */
  show_table?: boolean;
  /** The numbers the chart is drawn from, for the end of the report. */
  numbers?: Table | null;
  /** What is written beside each line of the table. */
  notes?: string[];
  new_page?: boolean;
  /** Somebody chose to leave the checks out. */
  checks_off?: boolean;
  /** On a draft: a name for each line, what is chosen, what can be, and what stands there when nothing is. */
  keys?: string[];
  choices?: SectionChoice;
  can?: Record<"about" | "caveat" | "chart" | "table" | "all_rows" | "checks" | "lines", boolean> & Partial<Record<"figure" | "compared" | "ore", boolean>>;
  /** On a draft: the columns that can be left out, also those that are. */
  columns?: { name: string; label?: string | null }[];
  /** Somebody chose to leave the figure out. */
  figure_off?: boolean;
  /** Whether paper has every line of the table. Absent on older reports, which have them. */
  paper_rows?: boolean;
  /** What opens the rows behind a number of it, for a reader who is logged in. `was` has the period of each column with an earlier one. */
  drill?: { params: string[]; opens: string[]; period: string | null; was: Record<string, string> } | null;
  usual?: { title: string; about: string };
}

/** What one part of a report shows. Null is the usual. */
export interface SectionChoice {
  title: string | null;
  about: string | null;
  /** The figure itself, and what it is held against. */
  figure: boolean;
  compared: boolean;
  caveat: boolean;
  chart: boolean;
  table: boolean | null;
  all_rows: boolean;
  /** Every line on paper, however many the page shows. */
  paper_rows: boolean;
  /** The columns that are left out. */
  without: string[];
  /** Amounts with two decimals. */
  ore: boolean;
  checks: boolean;
  new_page: boolean;
  lines: boolean;
}

export interface ReportLook {
  author?: string | null;
  ore?: boolean;
  appendix?: { figures?: boolean; checks?: boolean };
  sections?: Record<string, { [K in keyof SectionChoice]?: SectionChoice[K] | null } & { notes?: Record<string, string | null> }>;
}

export interface ReportContent {
  /** The numbers would be others if it was prepared now. */
  newer_data?: boolean;
  title: string;
  company: string;
  period: ReportPeriod;
  summary: string;
  locale: Locale;
  sections: ReportSection[];
  refresh_failed: { at: string; loaded_at: string | null } | null;
  /** The months after the period that there were numbers for. Not on older reports. */
  later?: { start: string; end: string } | null;
  /** The sources with invented data it is made of. Not on older reports. */
  samples?: string[] | null;
  prepared_at: string | null;
  /** The three below are not on older reports. */
  appendix?: { figures: boolean; checks: boolean } | null;
  ore?: boolean | null;
  /** For one that was prepared again: which version this is, and when the first was prepared. */
  revised?: { number: number; first: string } | null;
  /** Whose name stands on it. */
  author?: string | null;
  /** Whose words the comments are. */
  wrote?: "model" | "person" | "both" | null;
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
  names?: boolean | null;
}

/** A link that works, to an answer, a dashboard or a report. */
export interface SentLink {
  kind: "answer" | "dashboard" | "report";
  id: string;
  /** The answer's slug, or the id of the others. */
  about: string;
  title: string;
  token_hint: string;
  names: boolean;
  /** Who it is for, in the words of the one who made it. */
  sent_to?: string | null;
  /** Its numbers are those of the day it was made. */
  frozen?: boolean;
  created_by: string;
  /** The name of the one who made it. */
  made_by?: string;
  created_at: string;
  expires_at: string | null;
  last_viewed_at?: string | null;
  view_count: number;
  can_revoke: boolean;
}

export interface Report extends ReportContent {
  id: string;
  state: "draft" | "ready";
  digest: string | null;
  /** The words about the summary, and which figures each section shows. On a draft. */
  summary_text?: ReportWords | null;
  figures?: Record<string, string>;
  prepared_by: string | null;
  /** The month it is about, YYYY-MM, when that can still be locked. On a draft. */
  open_month?: string | null;
  /** Every time it was prepared, the newest first, and which of them this is when it is an earlier one. */
  versions?: { version: number; prepared_at: string; prepared_by: string | null }[];
  version?: number | null;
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
  /** What changed of how it looks. */
  choices?: ReportLook;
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

export interface Budget {
  value: number;
  difference: number;
  percent: number | null;
  actual?: number;
  label?: string | null;
  budget_label?: string | null;
  /** The figure is the difference itself. */
  deviates?: boolean;
  /** The names that have only one of the two, and count all the same. */
  note?: string | null;
}
