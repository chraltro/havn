import type { Place } from "../dashboardFlow";
import { GAP, ROW_HEIGHT } from "../gridLayout";

/* How the cells of a dashboard are shared out over sheets of paper. All lengths are CSS pixels: 96 of them are an inch. */

export interface Cell {
  id: string;
  place: Place;
  /** Words over what comes after them: never the last thing on a sheet. */
  words?: boolean;
}

export interface Band {
  rows: number;
  cells: Cell[];
}

export interface Sheet {
  cells: Cell[];
  rows: number;
  /** From the top of one row to the top of the next, before the sheet is made smaller. */
  pitch: number;
}

const PITCH = ROW_HEIGHT + GAP;
/** Rows are pressed together on paper before the text is made smaller, but no closer than this. */
const LEAST_PITCH = 50;
const MOST_PITCH = 104;
/** What the text of a dashboard on one page, and on readable pages, is of its size on the screen, at most. */
const ONE = 0.9;
export const READABLE = 0.85;
/** How much closer the rows may stand to spare a sheet. */
const SQUEEZE = 0.82;
/** Readable sheets get fewer rows, down to this share of them, before their text is made smaller. */
const FEWER = 1.7;

/** The cells in rows that can stand on a sheet by themselves: nothing reaches from one into the next. */
export function bands(cells: Cell[]): Band[] {
  const out: (Band & { top: number; end: number })[] = [];
  for (const cell of [...cells].sort((a, b) => a.place.y - b.place.y || a.place.x - b.place.x)) {
    const { y, h } = cell.place;
    const last = out[out.length - 1];
    if (last && y < last.end) {
      last.cells.push(cell);
      last.end = Math.max(last.end, y + h);
    } else out.push({ cells: [cell], rows: 0, top: y, end: y + h });
  }
  return out.map(({ cells, top, end }) => ({
    rows: end - top,
    cells: cells.map((c) => ({ ...c, place: { ...c.place, y: c.place.y - top + 1 } })),
  }));
}

const joined = (all: Band[]): Band => {
  let rows = 0;
  const cells = all.flatMap((b) => {
    const from = rows;
    rows += b.rows;
    return b.cells.map((c) => ({ ...c, place: { ...c.place, y: c.place.y + from } }));
  });
  return { rows, cells };
};

/** Words stand on the sheet of what they are about. */
function withWords(all: Band[]): Band[] {
  const out: Band[] = [];
  let held: Band[] = [];
  for (const b of all) {
    if (b.cells.every((c) => c.words)) held.push(b);
    else {
      out.push(joined([...held, b]));
      held = [];
    }
  }
  if (held.length) out.push(joined([...out.splice(-1), ...held]));
  return out;
}

/** As few sheets of `most` rows as hold them all, each about as full as the others, so that nothing is alone on the last. */
export function shared(all: Band[], most: number): Band[] {
  const best: { sheets: number; uneven: number; from: number }[] = [{ sheets: 0, uneven: 0, from: 0 }];
  for (let n = 1; n <= all.length; n++)
    for (let from = n - 1, rows = 0; from >= 0; from--) {
      rows += all[from].rows;
      if (rows > most && from < n - 1) break;
      const here = { sheets: best[from].sheets + 1, uneven: best[from].uneven + Math.max(0, most - rows) ** 2, from };
      if (!best[n] || here.sheets < best[n].sheets || (here.sheets === best[n].sheets && here.uneven < best[n].uneven)) best[n] = here;
    }
  const out: Band[] = [];
  for (let n = all.length; n > 0; n = best[n].from) out.unshift(joined(all.slice(best[n].from, n)));
  return out;
}

/** How wide the page is drawn before it is made as small as the paper: wider is smaller. `more` is how much more room than usual its cards need. */
export function widthFor(rows: number, room: { width: number; height: number }, readable: boolean, more = 1): number {
  if (readable) return (room.width / READABLE) * Math.max(1, more / FEWER);
  return Math.max(room.width / ONE, (rows * LEAST_PITCH * room.width) / room.height) * more;
}

/** The sheets of one page of a dashboard, drawn `width` wide on paper with `room`; `more` as for the width. */
export function sheetsOf(cells: Cell[], room: { width: number; height: number }, width: number, readable: boolean, more = 1): Sheet[] {
  const all = bands(cells);
  if (!all.length) return [];
  const height = (room.height * width) / room.width;
  const usual = Math.floor((height + GAP) / PITCH);
  const out = readable ? shared(withWords(all), Math.floor(usual / SQUEEZE / Math.min(more, FEWER))) : [joined(all)];
  return out.map(({ cells, rows }) => ({ cells, rows, pitch: Math.min(more > 1 ? Infinity : MOST_PITCH, (height + GAP) / rows) }));
}

/** The rows of a table that has `heights`, over sheets: `first` is the room there is left where it begins. Never one or two alone at the end. */
export function rowsOver(heights: number[], first: number, room: number, end: number): [number, number][] {
  const out: [number, number][] = [];
  let [from, left] = [0, first];
  heights.forEach((h, i) => {
    const needs = h + (i === heights.length - 1 ? end : 0);
    if (needs > left && i > from) {
      out.push([from, i]);
      [from, left] = [i, room];
    }
    left -= h;
  });
  out.push([from, heights.length]);
  const [last, before] = [out[out.length - 1], out[out.length - 2]];
  const short = 3 - (last[1] - last[0]);
  if (before && short > 0 && before[1] - before[0] > 3 + short) {
    before[1] -= short;
    last[0] -= short;
  }
  return out;
}
