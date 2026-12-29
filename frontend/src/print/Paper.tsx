import { Fragment, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal, flushSync } from "react-dom";
import { BrandContext } from "../charts/brand";
import { dateText } from "../simple/format";
import { tr, type StringId } from "../simple/strings";
import { themed, type Theme } from "../simple/themes";
import { COLOR_THEMES } from "../themes";
import type { Locale } from "../charts/format";
import { GAP } from "../gridLayout";
import { PaperCell, PaperContext, rowsIn, type WrittenTable } from "./onPaper";
import { Rows, under } from "./PaperTable";
import { rowsOver, sheetsOf, widthFor, type Cell, type Sheet } from "./sheets";
import "./paper.css";

/* A dashboard on paper: the page as it looks, on sheets, with nothing of the screen round it. */

export interface PaperPage {
  id: string;
  name?: string;
  /** `waiting` is a cell whose numbers are not here yet. */
  cells: (Cell & { body: ReactNode; waiting?: boolean })[];
}

export interface Board {
  title: string;
  /** The period and what else the numbers are of. */
  said: string[];
  /** At the foot of every sheet. */
  foot?: string[];
  pages: PaperPage[];
  /** The page that is open on the screen. */
  open?: string | null;
  theme?: Theme | null;
  /** For the cells: the simple view's styles need its class. */
  className?: string;
  gridClass?: string;
}

const MM = 96 / 25.4;
const MARGIN = 10 * MM;
const HEAD = 34;
const FOOT = 20;
const SIZES = {
  a4: ["A4", 210, 297],
  a3: ["A3", 297, 420],
  letter: ["Letter", 215.9, 279.4],
} as const;
type Size = keyof typeof SIZES;
const KEPT = "havn:paper";

function kept(): { size: Size; upright: boolean } {
  try {
    const { size, upright } = JSON.parse(localStorage.getItem(KEPT) ?? "{}");
    return { size: size in SIZES ? size : "a4", upright: upright === true };
  } catch {
    return { size: "a4", upright: false };
  }
}

interface Cut {
  title: string;
  table: WrittenTable;
}

/** Some rows of a table that has a sheet of its own, or shares one with another. */
interface Piece {
  cell: string;
  rows: [number, number];
  columns: number[];
  widths: number[];
  scale: number;
  going: boolean;
}

const TITLE = 26;
const BETWEEN = 22;
/** The smallest a wide table is made before its columns go over more sheets. */
const LEAST_SCALE = 0.62;

/** The columns that go together on a sheet: the first one comes along to all of them, so that a row still has its name. */
function columnGroups(widths: number[], room: number): number[][] {
  const out: number[][] = [[]];
  let left = room;
  widths.forEach((w, c) => {
    const now = out[out.length - 1];
    if (w > left && now.length > (out.length > 1 ? 1 : 0)) {
      out.push([0, c]);
      left = room - widths[0] - w;
    } else {
      now.push(c);
      left -= w;
    }
  });
  return out;
}

/** The whole of each table, over as many sheets as it takes. They are all drawn once, out of sight, to know how high their rows are. */
function useTables(cuts: [string, Cut][], room: { width: number; height: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [laid, setLaid] = useState<{ of: string; sheets: Piece[][] }>({ of: "", sheets: [] });
  const of = `${room.width}x${room.height};${cuts.map(([id, c]) => `${id}:${c.table.rows.length}:${c.table.head.length}`).join()}`;
  useLayoutEffect(() => {
    if (laid.of === of) return;
    const sheets: Piece[][] = [];
    let left = 0;
    const fresh = () => {
      sheets.push([]);
      left = room.height;
    };
    cuts.forEach(([cell, { table }], at) => {
      const drawn = box.current?.children[at]?.querySelector("table");
      if (!drawn) return;
      const [head, ...trs] = [...drawn.querySelectorAll("tr")];
      const natural = [...head.children].map((th) => th.getBoundingClientRect().width);
      const wide = natural.reduce((a, b) => a + b, 0);
      const scale = Math.max(LEAST_SCALE, Math.min(1, room.width / wide));
      const heights = trs.map((r) => r.offsetHeight * scale);
      const end = heights.splice(heights.length - under(table)).reduce((sum, h) => sum + h, 0);
      const top = TITLE + head.offsetHeight * scale;
      for (const columns of columnGroups(natural, room.width / scale + 1)) {
        const own = columns.reduce((a, c) => a + natural[c], 0);
        const grow = Math.max(1, Math.min(1.5, room.width / scale / own));
        const widths = columns.map((c) => natural[c] * grow);
        if (left - top < Math.min(8, heights.length) * (heights[0] ?? 0) + (heights.length <= 8 ? end : 0)) fresh();
        rowsOver(heights, left - top, room.height - top, end).forEach((rows, i) => {
          if (i) fresh();
          sheets[sheets.length - 1].push({ cell, rows, columns, widths, scale, going: i > 0 });
          left -= top + heights.slice(...rows).reduce((a, b) => a + b, 0) + end + BETWEEN;
        });
      }
    });
    setLaid({ of, sheets });
  }, [laid.of, of, cuts, room]);
  const measure = !!cuts.length && (
    <div ref={box} className="hv-paper-measure" aria-hidden>
      {cuts.map(([id, { table }]) => (
        <div key={id} className="hv-sheet-table" style={{ width: 20000 }}>
          <Rows table={table} rows={[0, table.rows.length]} total />
        </div>
      ))}
    </div>
  );
  return { sheets: laid.of === of ? laid.sheets : [], measure };
}

interface Props {
  board: Board;
  locale: Locale;
  /** The browser is printing already, and waits for nothing. */
  now?: boolean;
  close: () => void;
}

export default function Paper({ board, locale, now, close }: Props) {
  const say = (id: string, values?: Record<string, string | number>) => tr(locale, id as StringId, values);
  const [readable, setReadable] = useState(false);
  const [{ size, upright }, setPaper] = useState(kept);
  const [onlyOpen, setOnlyOpen] = useState(() => !!now && board.pages.some((p) => p.cells.some((c) => c.waiting)));
  const [full, setFull] = useState(true);
  const [name, short, long] = SIZES[size];
  const [across, down] = upright ? [short, long] : [long, short];
  // A sheet as high as the paper to the last fraction of a pixel makes some browsers begin another one.
  const [width, height] = [across * MM, down * MM - 1];
  const room = useMemo(() => ({ width: width - 2 * MARGIN, height: height - 2 * MARGIN - HEAD - FOOT }), [width, height]);

  const pages = onlyOpen ? board.pages.filter((p) => p.id === board.open) : board.pages;
  const drawn = pages.filter((p) => p.cells.length);
  const setting = `${readable ? "r" : "1"}${size}${upright ? "u" : ""}${onlyOpen ? board.open : ""}`;
  // How much more room than usual it takes before no words are cut.
  const [more, setMore] = useState({ setting, by: 1 });
  const by = more.setting === setting ? more.by : 1;
  const key = `${setting}x${by}`;
  const [cuts, setCuts] = useState<{ key: string; of: Record<string, Cut> }>({ key, of: {} });
  const here = cuts.key === key ? cuts.of : NONE;
  const cut = useCallback((cell: string, table: Cut) => setCuts((was) => ({ key, of: { ...(was.key === key ? was.of : {}), [cell]: table } })), [key]);

  const all = drawn.flatMap((p) => p.cells);
  const waits = all.some((c) => c.waiting);
  const bodies = new Map(all.map((c) => [c.id, c.body]));
  const wide = widthFor(Math.max(1, ...drawn.map((p) => Math.max(...p.cells.map((c) => c.place.y + c.place.h - 1)))), room, readable, by);
  const scale = room.width / wide;
  const sheets: (Sheet & { page: PaperPage })[] = drawn.flatMap((page) => {
    // On readable sheets a table that has a row to itself stands there in full, and not once more in short.
    const alone = (c: Cell) => !page.cells.some((o) => o !== c && o.place.y < c.place.y + c.place.h && c.place.y < o.place.y + o.place.h);
    const cells = readable && full ? page.cells.filter((c) => !(here[c.id] && alone(c))) : page.cells;
    return sheetsOf(cells, room, wide, readable, by).map((s) => ({ ...s, page }));
  });
  const listed = useMemo(() => (full ? Object.entries(here) : []), [here, full]);
  const inOrder = useMemo(() => {
    const at = new Map(all.map((c, i) => [c.id, i]));
    return [...listed].sort(([a], [b]) => at.get(a)! - at.get(b)!);
  }, [listed]); // eslint-disable-line react-hooks/exhaustive-deps
  const { sheets: tables, measure } = useTables(inOrder, room);
  const total = sheets.length + tables.length;
  const sheetOf: Record<string, number> = {};
  tables.forEach((pieces, i) => pieces.forEach((p) => (sheetOf[p.cell] ??= sheets.length + i + 1)));

  const desk = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (by > 2.2) return;
    const tight = [...(desk.current?.querySelectorAll<HTMLElement>("[data-paper-cell]") ?? [])].some(
      (cell) =>
        !cell.querySelector(".hv-paper-table") &&
        [...cell.querySelectorAll<HTMLElement>("*")].some((el) => el.clientHeight > 1 && el.scrollHeight > el.clientHeight + 3 && getComputedStyle(el).overflowY !== "visible"),
    );
    if (tight) setMore({ setting, by: by * 1.1 });
  });

  useEffect(() => {
    try {
      localStorage.setItem(KEPT, JSON.stringify({ size, upright }));
    } catch {
      // Private windows may not keep anything.
    }
  }, [size, upright]);

  // The sheets are as wide as there is room for on the screen.
  const [zoom, setZoom] = useState(1);
  useLayoutEffect(() => {
    const measureDesk = () => setZoom(Math.min(1, ((desk.current?.clientWidth || width + 48) - 48) / width));
    measureDesk();
    window.addEventListener("resize", measureDesk);
    return () => window.removeEventListener("resize", measureDesk);
  }, [width]);

  const go = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const was = document.activeElement as HTMLElement | null;
    go.current?.focus();
    return () => was?.focus?.();
  }, []);
  const box = useRef<HTMLDivElement>(null);
  const keys = (e: { key: string; shiftKey: boolean; stopPropagation: () => void; preventDefault: () => void }) => {
    e.stopPropagation();
    if (e.key === "Escape") close();
    if (e.key !== "Tab") return;
    const stops = [...(box.current?.querySelectorAll<HTMLElement>(".hv-paper-bar :is(input, select, button)") ?? [])];
    const [first, last] = [stops[0], stops[stops.length - 1]];
    if (e.shiftKey ? document.activeElement === first : document.activeElement === last) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
    }
  };

  const look: CSSProperties = {
    ...(COLOR_THEMES["havn-light"].vars as CSSProperties),
    colorScheme: "light",
    background: "var(--havn-bg)",
    color: "var(--havn-text)",
    ...themed(board.theme),
    width,
    height,
    padding: MARGIN,
  };
  const frame = (at: number, head: ReactNode, body: ReactNode) => (
    <div key={at} className="hv-paper-turn" style={{ width: width * zoom, height: height * zoom }}>
      <section className={`hv-sheet ${board.className ?? ""}`} style={{ ...look, transform: zoom < 1 ? `scale(${zoom})` : undefined }}>
        <header className="hv-sheet-head">{head}</header>
        {body}
        <footer className="hv-sheet-foot">
          <span>{board.foot?.filter(Boolean).join(" ")}</span>
          {total > 1 && <span>{`${at + 1} / ${total}`}</span>}
        </footer>
      </section>
    </div>
  );
  const heading = (page?: PaperPage) => (
    <>
      <h1>{[board.title, board.pages.length > 1 && page?.name].filter(Boolean).join(": ")}</h1>
      <p>{[...board.said, say("print.date", { date: dateText(locale, new Date().toLocaleDateString("sv-SE")) })].filter(Boolean).join(". ")}</p>
    </>
  );
  const paper = { locale, size: key, cut, full, sheetOf };
  return (
    <BrandContext.Provider value={board.theme?.base ?? null}>
    <div ref={box} className="hv-paper" role="dialog" aria-modal="true" aria-label={say("print.title")} onKeyDown={keys}>
      <style>{`@page havn-paper { size: ${name} ${upright ? "portrait" : "landscape"}; margin: 0; @bottom-left { content: none; } @bottom-right { content: none; } }`}</style>
      <div className="hv-paper-bar">
        <h2>{say("print.title")}</h2>
        <fieldset aria-label={say("print.how")}>
          <label title={say("print.one_hint")}><input type="radio" name="hv-paper-how" checked={!readable} onChange={() => setReadable(false)} />{say(board.pages.length > 1 && !onlyOpen ? "print.one_each" : "print.one")}</label>
          <label title={say("print.readable_hint")}><input type="radio" name="hv-paper-how" checked={readable} onChange={() => setReadable(true)} />{say("print.readable")}</label>
        </fieldset>
        {Object.keys(here).length > 0 && (
          <label title={say("print.tables_hint")}><input type="checkbox" checked={full} onChange={(e) => setFull(e.target.checked)} />{say("print.tables")}</label>
        )}
        {board.pages.length > 1 && board.open && (
          <label><input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} />{say("print.only_page", { name: board.pages.find((p) => p.id === board.open)?.name ?? "" })}</label>
        )}
        <select aria-label={say("print.paper")} value={`${size}${upright ? "-u" : ""}`} onChange={(e) => setPaper({ size: e.target.value.split("-")[0] as Size, upright: e.target.value.endsWith("-u") })}>
          {(Object.keys(SIZES) as Size[]).flatMap((s) => [
            <option key={s} value={s}>{say("print.landscape", { paper: SIZES[s][0] })}</option>,
            <option key={`${s}-u`} value={`${s}-u`}>{say("print.portrait", { paper: SIZES[s][0] })}</option>,
          ])}
        </select>
        <div className="hv-paper-acts">
          <button type="button" onClick={close}>{say("action.close")}</button>
          <button ref={go} type="button" className="hv-paper-go" disabled={waits} onClick={() => window.print()}>{say(waits ? "print.waits" : "print.go")}</button>
        </div>
      </div>
      <div ref={desk} className="hv-paper-desk">
        <PaperContext.Provider value={paper}>
          {sheets.map((s, at) =>
            frame(
              at,
              heading(s.page),
              <div className="hv-sheet-room" style={{ height: room.height }}>
                <div
                  // Drawn anew for another size: what a card has room for is found out once.
                  key={key}
                  className={`hv-sheet-page ${board.gridClass ?? ""}`}
                  style={{ width: wide, gridTemplateRows: `repeat(${s.rows}, ${s.pitch - GAP}px)`, gridAutoRows: "auto", transform: `scale(${scale})` }}
                >
                  {s.cells.map(({ id, place }) => (
                    <div key={id} data-paper-cell={id} style={{ gridColumn: `${place.x} / span ${place.w}`, gridRow: `${place.y} / span ${place.h}` }}>
                      <PaperCell.Provider value={id}>{bodies.get(id)}</PaperCell.Provider>
                    </div>
                  ))}
                </div>
              </div>,
            ),
          )}
          {tables.map((pieces, i) =>
            frame(
              sheets.length + i,
              heading(),
              <div className="hv-sheet-room" style={{ height: room.height }}>
                {pieces.map((p, n) => {
                  const { title, table } = here[p.cell];
                  return (
                    <div key={n} className="hv-sheet-table">
                      <h2>
                        {title} {p.going && <small>{say("print.goes_on")}</small>}
                      </h2>
                      <div style={{ zoom: p.scale }}>
                        <Rows table={table} rows={p.rows} columns={p.columns} widths={p.widths} total={p.rows[1] === table.rows.length} />
                      </div>
                      {table.count > rowsIn(table) && p.rows[1] === table.rows.length && (
                        <p className="hv-paper-note">{say("print.first_rows", { shown: rowsIn(table), total: table.count })}</p>
                      )}
                    </div>
                  );
                })}
              </div>,
            ),
          )}
        </PaperContext.Provider>
      </div>
      {measure && <div className={`hv-paper-out ${board.className ?? ""}`}>{measure}</div>}
    </div>
    </BrandContext.Provider>
  );
}

const NONE: Record<string, Cut> = {};

/**
 * Printing for a page that shows a dashboard: `[what to draw, how to open it]`. Ctrl and P open it too, and what the
 * browser prints by its own menu is the same sheets.
 */
export function usePaper(locale: Locale, board: () => Board | null): [ReactNode, () => void] {
  const [open, setOpen] = useState<false | "seen" | "printing">(false);
  const inside = useContext(PaperContext);
  const has = useRef(false);
  has.current = !inside && !!board();
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "p" || open || !has.current) return;
      e.preventDefault();
      setOpen("seen");
    };
    const before = () => has.current && flushSync(() => setOpen((was) => was || "printing"));
    const after = () => setOpen((was) => (was === "printing" ? false : was));
    window.addEventListener("keydown", keys);
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("keydown", keys);
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
    };
  }, [open]);
  const what = open ? board() : null;
  return [
    what && createPortal(<Fragment><Paper board={what} now={open === "printing"} locale={locale} close={() => setOpen(false)} /></Fragment>, document.body),
    () => setOpen("seen"),
  ];
}
