import { request } from "../api";
import type { Column } from "../simple/types";

export interface JudgeList {
  model: string;
  about: string;
  open: number | null;
  rows: number | null;
  problem?: string;
}
export interface JudgeRow {
  flag: string;
  cells: unknown[];
  open: boolean;
  /** It was to be put right, and has stood as it was for too long. */
  still?: boolean;
  judgement: { answer: "fine" | "wrong"; reason: string | null; by: string | null; at: string } | null;
  /** What it was judged on, when that has changed since. */
  was: string | null;
  rule: { reason: string; by: string | null; since: string | null; when: string | null } | null;
  /** What the language model says of a row that waits. It decides nothing. `reason` is what is kept when a person agrees. */
  advice?: { answer: "fine" | "ask"; by: string | null; text: string; reason: string } | null;
}
export interface JudgeRows {
  model: string;
  about: string;
  can_judge: boolean;
  /** Who can look into the rows that wait, how many of them it has not looked into, and if it does so after every load. */
  asks?: { who: string | null; rows: number; after_loads: boolean } | null;
  columns: Column[];
  key: string;
  judged_on: string[];
  rows: JudgeRow[];
  /** What was to be put right and is no longer in the list. */
  put_right?: Pick<JudgeRow, "flag" | "cells" | "judgement">[];
  /** Where the rows are loaded from, for somebody who can load it again. */
  source?: { name: string; label: string } | null;
  /** When the list was last made. */
  looked_at?: string | null;
  truncated: boolean;
}

const at = (model: string) => `/judgements/${encodeURIComponent(model)}`;
const post = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });

/** What the lists and the rows of one are remembered by while the tab is open (simple/seen.ts). */
export const LISTS = "judge:lists";
export const rowsKey = (model: string) => `judge rows\n${model}`;

export const judgements = {
  lists: () => request<JudgeList[]>("/judgements"),
  rows: (model: string) => request<JudgeRows>(at(model), { accept: [403, 404, 409] }),
  judge: (model: string, flags: string[], answer: "fine" | "wrong" | "open" | "advised", reason = "") =>
    request<JudgeRows>(at(model), { ...post({ flags, answer, reason }), accept: [404, 409] }),
  /** The same reason for every row that holds what `flag` holds in the columns `same`. */
  likeIt: (model: string, rule: { flag: string; same: string[]; month_of: string | null; reason: string }) =>
    request<JudgeRows>(`${at(model)}/rules`, { ...post(rule), accept: [400, 404, 409] }),
  afterLoads: (model: string, on: boolean) => request<JudgeRows>(`${at(model)}/after-loads`, { method: "PUT", body: JSON.stringify({ on }), accept: [404, 409] }),
  stop: (model: string, when: string) => request<JudgeRows>(`${at(model)}/rules?${new URLSearchParams({ when })}`, { method: "DELETE", accept: [404, 409] }),
};
