import type { Tile } from "../dashboards";
import type { ChartConfig } from "../../charts/types";
import type { Headline, Locale } from "../types";
import { measuredAs } from "../format";
import { largest } from "../summary";

/** What a card said when it was pressed. It goes with the page it opened, which may be about another period. */
export interface Pressed {
  card: string;
  /** The number on it, and all of its large line in words. */
  value: number;
  text: string;
}

/** What a tile was given by hand and its answer has not got: the page it opens looks like it. */
export interface Worn {
  title: string | null;
  colours: Pick<ChartConfig, "seriesColors" | "palette"> | null;
}

/** What the browser keeps with the page a tile opened. */
export type Opened = Partial<Pressed> & { worn?: Worn | null };

export function wornBy(tile: Tile): Worn | null {
  const { seriesColors, palette } = tile.look ?? {};
  const colours = seriesColors || palette ? { ...(seriesColors && { seriesColors }), ...(palette && { palette }) } : null;
  return tile.named || colours ? { title: tile.named ? tile.title : null, colours } : null;
}

/** The figure of a tile, as the page behind it can repeat it. `at` is the time beside it. */
export function pressedOf(locale: Locale, tile: Tile, at: string | null | undefined): Pressed | null {
  if (!tile.answer || tile.problem || tile.value === null || tile.value === undefined) return null;
  // The names on the tile are the ones on the page, unless they are of another time.
  const first = tile.opening?.rows[0];
  if (first) return { card: tile.answer, value: first.value, text: [`${first.label} ${first.text}`, tile.opening!.where].filter(Boolean).join(", ") };
  const top = largest(locale, tile, measuredAs(locale, tile.look?.amounts, tile.unit));
  const value = tile.lead?.value ?? (tile.of?.kind === "listed" ? tile.of.value : tile.value);
  return top && { card: tile.answer, value, text: [`${top.text}${top.said.length ? `, ${top.said.join(", ")}` : ""}`, at].filter(Boolean).join(", ") };
}

/** What the card that led here said, when the figure of the page is another one. */
export function saidOnCard(state: Opened | null, slug: string, headline: Headline | null | undefined): string | null {
  if (!headline || headline.impossible || state?.card !== slug || typeof state.text !== "string" || typeof state.value !== "number") return null;
  const here = headline.opening?.rows[0]?.value ?? headline.lead?.value ?? (headline.of?.kind === "listed" ? headline.of.value : headline.value);
  return here !== null && Math.abs(here - state.value) <= Math.abs(here) * 1e-9 ? null : state.text;
}
