/* What the server gives of a page that somebody without a login sees. */
import type { Brand } from "../charts/brand";
import type { Dashboard } from "./dashboards";
import type { Chart, Explanation as Text, Headline, SharedReportData, Table } from "./types";

export interface SharedAnswer extends Follows {
  kind: "answer";
  title: string;
  caveat: string | null;
  explanation: Text | null;
  headline: Headline | null;
  table: Table;
  chart: Chart | null;
  updated_at: string | null;
  /** The stretch of time its numbers are of. */
  time?: string | null;
  samples?: string[];
}

/** A page that follows the data says so, and one whose numbers were kept says from when (`kept_from`). */
export type Follows = {
  kept_from?: string | null;
  /** Others now than those that were kept. */
  moved?: boolean;
  /** Newer data has been loaded, and the numbers are of what was there before. */
  waits?: boolean;
};

export type SharedDashboard = { kind: "dashboard" } & Follows & Pick<Dashboard, "title" | "period" | "tiles" | "own_colours" | "theme" | "samples" | "signed" | "pages" | "arranged" | "places" | "said">;

/** The logo comes along where the reader has no login to fetch it with. */
export type Shared = (SharedAnswer | SharedDashboard | ({ kind: "report" } & SharedReportData)) & { logo?: string | null; company?: string | null; look?: Brand | null };
