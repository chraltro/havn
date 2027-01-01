import { request } from "../api";
import type { Locale, Payload } from "../simple/types";

export type How = "as_now" | "everywhere" | "nowhere";
export interface Use {
  kind: string;
  name: string;
  id?: string | null;
}
export interface Group {
  id: string;
  models: { name: string; about: string; rows: number; key: string[]; columns: number; readers: string[]; uses: Use[] }[];
  /** How the rows of two of them go together. */
  pairs: { models: [string, string]; both: number; only: Record<string, number>; differ: Record<string, number> }[];
  /** The conditions only some of them have. */
  conditions: { id: string; sql: string; in: string[]; can_change: boolean }[];
  own_rules: string[];
  apart: { by: string | null; at: string } | null;
  session: { id: string; state: string } | null;
}
export interface Unused {
  name: string;
  about: string;
  rows: number | null;
}
export interface Tidy {
  groups: Group[];
  unused: Unused[];
  all_seen: boolean;
  /** How many models were held against each other, and those where nothing tells the rows apart. */
  compared: number;
  unclear: string[];
  /** Merges whose group is gone, and that can still be undone. */
  sessions: { id: string; state: string }[];
  can_merge: boolean;
  who: string | null;
}
export interface Merge {
  shared: string;
  members: string[];
  gone: string[];
  /** The models that stay as a view, and what reads each. */
  kept: Record<string, string>;
  compared: number;
  answers: string[];
  uses: Use[];
  rule: string | null;
  moved: { model: string; rows_before: number | null; rows_after: number | null }[];
  change_set: string;
}

const post = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });

export const tidy = {
  // Every pair of models about the same thing is compared, and the server stops after half a minute.
  found: () => request<Tidy>("/tidy", { timeoutMs: 60_000, accept: [403] }),
  merge: (models: string[], choices: Record<string, How>, locale: Locale) => request<Payload>("/tidy/merge", { ...post({ models, choices, locale }), accept: [409] }),
  apart: (group: string, apart: boolean) => request<unknown>("/tidy/apart", post({ group, apart })),
  remove: (model: string) => request<unknown>("/tidy/remove", { ...post({ model }), accept: [409], timeoutMs: 60_000 }),
};
