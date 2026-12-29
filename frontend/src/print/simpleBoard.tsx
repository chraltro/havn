import type { Dashboard } from "../simple/dashboards";
import { chosenNow, madeSize, type Picked } from "../simple/dashboards";
import { tr } from "../simple/strings";
import { dateText } from "../simple/format";
import type { Locale } from "../charts/format";
import { flowPlaces } from "../dashboardFlow";
import Tile from "../simple/parts/Tile";
import { choicesText } from "./onPaper";
import type { Board } from "./Paper";

type Printed = Pick<Dashboard, "title" | "tiles" | "pages" | "arranged" | "theme" | "signed"> & Partial<Pick<Dashboard, "filters" | "parameters" | "starts" | "said">>;

/** A dashboard of the simple view, for paper. `said` is the period in words, and `foot` what is true of all its numbers. */
export function simpleBoard(locale: Locale, board: Printed, { said, foot = [], picked, open }: { said: string; foot?: (string | null | undefined)[]; picked?: Picked; open?: string | null }): Board {
  const pages = board.pages?.length ? board.pages : [{ id: "", name: "" }];
  // Nobody arranged it: beside each other as on a usual screen, whatever is wide enough here.
  const wide = Math.max(1200, window.innerWidth);
  const { signed } = board;
  return {
    title: board.title,
    said: [said, ...(picked ? choicesText(locale, { filters: board.filters, parameters: board.parameters, values: chosenNow(board, picked), given: picked.parameters, clicks: picked.clicks }) : (board.said ?? []))],
    foot: [...foot, signed?.holds ? tr(locale, "signed.by", { name: signed.name, date: dateText(locale, signed.at.slice(0, 10)) }) : null].filter((x): x is string => !!x),
    theme: board.theme,
    className: "sv",
    gridClass: "sv-placed",
    open: open ?? pages[0].id,
    pages: pages.map((p) => {
      const here = board.tiles.filter((x) => pages.length < 2 || (x.page ?? pages[0].id) === p.id);
      const placed = board.arranged && here.every((x) => x.place);
      const flow = placed ? [] : flowPlaces(here.map(madeSize), here.map((x) => x.place?.h ?? 5), wide);
      return {
        ...p,
        cells: here.map((tile, i) => ({
          id: tile.id,
          place: placed ? tile.place! : flow[i],
          words: tile.form === "text" && !tile.image && !tile.filter,
          body: <Tile tile={tile} quiet fit />,
        })),
      };
    }),
  };
}
