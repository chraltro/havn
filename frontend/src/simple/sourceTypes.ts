/* The sources, what was loaded from them, and the vouchers in their books. Part of types.ts. */
import type { Table } from "./types";

/** The vouchers behind a voucher's or an invoice's number, each with all its postings and where it opens in the source. */
export interface FoundVouchers {
  vouchers: { number: string; day: string | null; address: string | null; table: Table }[];
  more: boolean;
  source: string | null;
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
