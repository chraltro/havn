/* The sources, what was loaded from them, and the vouchers in their books. Part of types.ts. */
import type { Table } from "./types";

/** The vouchers behind a voucher's or an invoice's number, each with all its postings and where it opens in the source. */
export interface FoundVouchers {
  vouchers: { number: string; day: string | null; address: string | null; table: Table }[];
  more: boolean;
  source: string | null;
}

/** What a posting that was flagged is odd beside. */
export interface HeldAgainst {
  /** The accounts it is about in the voucher, the first and the last of each. */
  lines: [number, number][];
  months: { account: string; at: string[]; unit: string | null; rows: [string, number][] } | null;
  others: { about: "supplier" | "buyer" | "customer" | "bill" | "account"; table: Table } | null;
}

/** The vouchers that made a figure in a report another, with the amount of each before and now. */
export interface MovedBy extends Table {
  /** What changed without a voucher's number. */
  rest: number;
  /** What the figure is shown by, such as the account. */
  split: string[];
  /** The columns whose values open a voucher. */
  leads: string[];
}

/** A source behind a draft whose last load failed. The report cannot be prepared before it has loaded. */
export interface FailedLoad {
  label: string;
  at: string;
  loaded_at: string | null;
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

/** Rows of two lists that are in one of them only, or in another month in the other, and what all of them come to. */
export interface MatchRows extends Table {
  sum: number;
}

/** Two lists of the same money held against each other in a month. */
export interface Matching {
  lists: { id: string; label: string }[];
  left: string | null;
  right: string | null;
  months: string[];
  month: string | null;
  /** A list that was asked for is not there any more, and another is shown. */
  gone: boolean;
  /** Why the two could not be compared. */
  problem: "too_many" | "hidden" | null;
  result: {
    left: number;
    right: number;
    difference: number;
    /** Money in is a minus in the one and a plus in the other, and `right` is shown the way `left` counts. */
    turned: boolean;
    matched: number;
    /** What is said of the rows that are missing from each of the lists. */
    missing: { left: string; right: string };
    unit: string | null;
    only_left: MatchRows;
    only_right: MatchRows;
    later: MatchRows;
    /** The same payment with another amount in the other list. */
    uneven: MatchRows;
    /** The last day of a list that stops before the month is over, while the other goes on. */
    ends: { left?: string; right?: string };
  } | null;
}

/** A calendar week that is to come, and what it is taken to be made of. */
export interface CashWeek {
  start: string;
  end: string;
  /** At the end of the week. */
  balance: number;
  in: number;
  out: number;
  lines: { label: string; how: string; amount: number }[];
  /** The open invoices that are expected in the week. */
  invoices: MatchRows;
}

/** The bank account the next thirteen weeks. Everything but the first two is missing when there is a problem. */
export interface Cash {
  problem: "hidden" | "too_many" | "no_books" | "too_short" | null;
  can_change: boolean;
  /** The last day money moved in the books, and what the accounts held then. */
  start: string;
  balance: number;
  /** That day is a while ago. */
  old: boolean;
  unit: string | null;
  weeks: CashWeek[];
  lowest: { balance: number; start: string; end: string; miss: number | null };
  /** How far off the same count usually was, that many weeks ahead. */
  misses: { weeks: number; amount: number; times: number }[];
  /** Invoices that are so late that nobody should count on them. */
  given_up: MatchRows;
  /** What somebody has added. */
  own: { id: string; day: string; amount: number; text: string; created_by: string }[];
}

/** What a ready question says under its figure (engine/wizard/numbers/own_words.py), and the page that says more. */
export interface Told {
  lines: string[];
  page?: "cash" | null;
}

/** The mail account e-mail is sent from (engine/wizard/meetings/mail_account.py). The password is never read back. */
export interface MailAccount {
  set_up: boolean;
  kind?: "gmail" | "microsoft" | "other";
  address?: string;
  host?: string;
  port?: number;
}
