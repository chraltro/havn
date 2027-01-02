import { createContext, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import Bars from "../../charts/Bars";
import Kpi, { kpiText, type KpiConfig } from "../../charts/Kpi";
import Note from "../../charts/Note";
import { measureOf } from "../../charts/measure";
import SavedChart, { displayNames, type SavedConfig } from "../../charts/SavedChart";
import WidgetChart from "../../charts/WidgetChart";
import { tableLook } from "../../charts/tableLook";
import { cellSize, cellWriter, headingNote, type ColumnFormat } from "../../charts/cellFormat";
import { ruleStyle, type CellRule } from "../../charts/rules";
import { surface, unitsNote } from "../../charts/style";
import { nameOf, readable } from "../../charts/columns";
import TimeChart from "../../charts/TimeChart";
import { CountedIn } from "../../charts/Tooltip";
import { periodText, spanText, valueText } from "../../charts/format";
import { places as placesOf, sizeOf, unsaid } from "../../charts/rounding";
import { counted } from "../../table/cellSum";
import { numbersIn, ofTable, withoutText } from "../../table/differences";
import { withSums } from "../../table/subtotals";
import { isCode, totalOf } from "../../table/totals";
import { plainName } from "../../plainName";
import { useCopy } from "../context";
import type { Form, Press, Tile as TileData, TileChange } from "../dashboards";
import { isYesterday, amountIn, cell, dateText, decimals, difference, headingOf, isNumeric, monthsIn, over, percent, sentence, when, whole, wordOf } from "../format";
import { ofOne } from "../chartLook";
import { roundsApart } from "../roundingNote";
import { columnLabel, tr, type StringId } from "../strings";
import { alsoText, counted as withWord, heldText, readOn, saidAlready, besideFigure, checksLine, figureOf, largest, movedAt, soFar, trustLine, unfinishedText } from "../summary";
import type { ChartConfig } from "../../charts/types";
import type { Column, Locale, Picture as PictureData, Table } from "../types";
import { Caveat } from "./Basis";
import Link from "./Link";
import Mark from "./Mark";
import Short from "./Short";
import Opening from "./Opening";
import Picture, { NotAs, totalOfAll, useLeftOut } from "./Picture";
import { openTile } from "./openTile";
import { pressedOf, wornBy } from "./pressed";
import TableScroll from "./TableScroll";
import ToAnswer from "./ToAnswer";
import Told from "./Told";
import { OnPageContext, useOnPage } from "../../charts/onPage";
import { Marked, MarkContext, type MarkActions } from "../../charts/marks";
import { doesNotFollow } from "../../relations/why";
import Slicer from "../../filters/Slicer";
import { isSet, type Choices } from "../../filters/words";
import { useNarrow } from "../motion";
import { PaperContext, type WrittenTable } from "../../print/onPaper";
import { Months, NameRows } from "../boards/Bars";
import { CLOSED, FieldContext, useField } from "../boards/context";
import { drawsMonths, drawsNames, namesIn } from "../boards/draws";
import { useGrown } from "../boards/useGrown";
import PaperTable from "../../print/PaperTable";

/** What a tile on a big screen tries first. It then shows as many rows as there is height for. */
const ROWS_LARGE = 12;
const LINES_LARGE = 30;
/** With fewer than this in sight a list says too little there. */
const FEW_LARGE = 4;
/**
 * How many rows there is room for on the front page. The server has cut the list for a dashboard.
 * It is three on a phone, where it should fit in one look, and what fills the tile beside a chart on a wide screen.
 */
const PLAIN_NARROW = 3;
const PLAIN_WIDE = 6;
/** The lines of a table in a field that is not open. */
const FIELD_LINES = 6;

/** `items` where there is room for `most`, as `few` in engine/dashboards/forms.py: never one or two left out, nor half a week. */
function few<T>(items: T[], most: number | null, order?: PictureData["order"], ends?: [number, number] | null, measured = false): { items: T[]; ends?: [number, number] | null } {
  if (most === null || items.length <= most + (measured ? 0 : 2) || (order === "own" && items.length <= 12)) return { items, ends };
  if (!ends) return { items: items.slice(0, most) };
  const last = Math.floor(most / 2);
  return { items: [...items.slice(0, most - last), ...items.slice(-last)], ends: [most - last, last] };
}

/** How many rows a tile on a big screen has height for, found by leaving out one at a time until nothing is cut. */
function useRoom(tile: TileData, large: number | undefined, cramped?: (tile: string) => void): [RefObject<HTMLDivElement | null>, number] {
  const at = useRef<HTMLDivElement>(null);
  const first = tile.form === "table" ? LINES_LARGE : ROWS_LARGE;
  const [found, setFound] = useState({ tile, large, rows: first });
  const rows = found.tile === tile && found.large === large ? found.rows : first;
  const listed = tile.form === "bars" || tile.form === "table";
  useLayoutEffect(() => {
    const el = at.current;
    if (!large || !el || rows <= 1 || el.scrollHeight <= el.clientHeight + 1) return;
    if (!listed || rows <= FEW_LARGE) cramped?.(tile.id);
    setFound({ tile, large, rows: listed ? rows - 1 : 1 });
  });
  // Letters of another width than those it was measured with.
  useEffect(() => {
    let here = true;
    if (large) document.fonts?.ready.then(() => here && setFound((was) => ({ ...was, rows: first })));
    return () => {
      here = false;
    };
  }, [large, first]);
  return [at, rows];
}

export function changeText(locale: Locale, t: ReturnType<typeof useCopy>["t"], c: TileChange, tile: Pick<TileData, "unit" | "grain" | "to" | "look">, next = false, amounts = false): string {
  const unit = tile.unit;
  const amount =
    c.difference === 0
      ? t("tile.same")
      : unit === "%"
        ? t("tile.points", { value: difference(locale, c.difference, [c.difference], "points") })
        : c.percent !== null && !amounts
          ? percent(locale, c.percent)
          : `${c.difference > 0 ? "+" : ""}${amountIn(locale, tile.look?.amounts, c.difference, unit)}`;
  if (c.kind === "beside") return t("tile.change_beside", { change: amount, label: c.label ?? "", value: amountIn(locale, tile.look?.amounts, c.previous, unit) });
  const then =
    c.kind === "last12"
      ? t("tile.last12_before")
      : c.kind === "before"
        ? periodText(locale, c.then[0]!, tile.grain)
        : spanText(locale, c.then[0]!, c.then[1]!);
  // The newest month is still running, so the change is about the whole ones before it, and their sum stands with it.
  const shorter = c.now[1] && tile.to && c.kind !== "before" && c.now[1] < tile.to.slice(0, 10);
  // After the first one the months and their sum have been said.
  if (!shorter || next) return t("tile.change", { change: next && c.difference === 0 ? amount.toLowerCase() : amount, period: then });
  return t("tile.change_until", {
    months: sentence(monthsIn(locale, { start: c.now[0]!, end: c.now[1]! })),
    value: amountIn(locale, tile.look?.amounts, c.previous + c.difference, unit),
    change: c.difference === 0 ? amount.toLowerCase() : amount,
    period: then,
  });
}

/** The number a table is about, no further in than after two names: that is what fits beside them on a tile. */
function nearer(table: Table, of?: string): Table {
  const at = table.columns.findIndex((c) => c.name === of);
  if (at <= 2) return table;
  const move = <T,>(row: T[]): T[] => [...row.slice(0, 2), row[at], ...row.slice(2, at), ...row.slice(at + 1)];
  return { ...table, columns: move(table.columns), rows: table.rows.map(move), ...(table.sums ? { sums: move(table.sums) } : {}), ...(table.totals ? { totals: move(table.totals) } : {}), ...(table.per ? { per: { ...table.per, sums: table.per.sums.map(([v, values]) => [v, move(values)]) } } : {}) };
}

/** A table for a sheet of paper, written once. */
function Written({ title, make }: { title: string; make: () => WrittenTable }) {
  const [table] = useState(make);
  return <PaperTable table={table} title={title} />;
}

function SmallTable({ table: given, label, most, measured, plain, config, amounts, of, onOpen }: { table: Table; label: string; most: number | null; measured?: boolean; plain?: boolean; config?: Record<string, unknown> | null; amounts?: ChartConfig["amounts"]; of?: string; onOpen?: (at: { column: string; value: unknown; name: string; also?: { column: string; value: unknown }[] }) => void }) {
  const { locale, t } = useCopy();
  const paper = useContext(PaperContext);
  const table = useMemo(() => nearer(given, of), [given, of]);
  // Only the number the tile is about is known to be an amount in kroner.
  const size = (c: Column) => (c.name !== of ? 1 : sizeOf(amounts));
  const names = table.columns.map((c) => c.name);
  // A grade from 1 to 5 that the rows are split by is a name.
  const numeric = table.columns.map((c, j) => isNumeric(c.type) && !(j === 0 && !!of && names.indexOf(of) > 0));
  const rules = config?.conditionalRules as CellRule[] | undefined;
  const look = tableLook(config, table.columns.map((c) => c.name), table.rows);
  if (!table.rows.length) return <p className="sv-small">{t("table.empty")}</p>;
  const codes = table.columns.map((c, j) => isCode(c.name, table.rows.map((r) => r[j])));
  // Written the way somebody has asked for in the engineer view.
  const asked = table.columns.map((c) => (config?.columnFormats as Record<string, ColumnFormat> | undefined)?.[c.name]);
  const ways = asked.map((a) => cellWriter(a, locale, config?.currency as string | undefined));
  const heads = table.columns.map((c, j) => [asked[j]?.name || (asked[j] || size(c) > 1 ? columnLabel(locale, c.name, c.label) : headingOf(locale, c)), headingNote(asked[j], c.label ?? c.name, locale)] as const);
  const shown = few(table.rows, most, undefined, null, measured).items;
  const places = table.columns.map((c, j) => (size(c) > 1 ? placesOf(numbersIn(table.rows, j), null, amounts) : decimals(table.rows.map((row) => row[j]), c, amounts !== "ore")));
  // The sum of some of the rows is not the total.
  const complete = table.rows.length >= (table.row_count ?? 0);
  const served = (config?.showSummary ? table.totals : null) ?? table.sums;
  const { totals, without } = served
    ? { totals: served, without: table.without }
    : ofTable(table.columns.map((c) => c.name), table.columns.map((c) => c.label), table.rows, table.columns.map((_, j) => numeric[j] && !codes[j]), table.columns.map((c, j) => (complete && numeric[j] ? totalOf(c.name, table.rows.map((row) => row[j])) : null)));
  const first = totals.findIndex((v) => v === null);
  // A number opens its rows where the names and the time in its line say which ones they are.
  const keys = table.columns.flatMap((_, j) => (numeric[j] ? [] : [j]));
  const opens = !!onOpen && !!of && keys.length > 0 && keys.every((j) => !table.columns[j].hidden);
  const open = (row: any[]) => {
    const parts = keys.map((j) => ({ column: names[j], value: row[j] }));
    onOpen!({ ...parts[0], ...(parts.length > 1 && { also: parts.slice(1) }), name: keys.map((j) => cell(locale, row[j], table.columns[j], 0) || t("value.none")).join(", ") });
  };
  // What all the rows down to one of them come to, where the table is a statement.
  const stops = complete && !table.per ? (table.stops ?? []) : [];
  const stopAt = (after: number) => stops.find((s) => s.after === after)?.name;
  const laid = (rows: Table["rows"]) =>
    withSums(names, rows, table.per) ??
    rows.flatMap((row, i) => {
      const name = i + 1 < table.rows.length && stopAt(i + 1);
      const so_far = () => totals.map((v, j) => (v === null ? null : table.rows.slice(0, i + 1).reduce((n, r) => n + (Number(r[j]) || 0), 0)));
      return [{ row, i, sum: undefined }, ...(name ? [{ row: undefined, i, sum: { values: so_far(), at: first, of: undefined, name } }] : [])];
    });
  const sum = ({ values, at, of, name }: { values: (number | null)[]; at: number; of: unknown; name?: string }) =>
    table.columns.map((c, j) => (j === at ? (name ?? t("table.sum_in", { group: cell(locale, of, c, 0) || t("value.none") })) : values[j] === null || values[j] === undefined ? null : ways[j]?.(values[j]) || cell(locale, values[j], c, places[j], size(c))));
  const summed = !!config?.showSummary || (!!table.sums && !plain);
  const column = (name: string) => table.columns[names.indexOf(name)];
  const left = summed || table.per ? withoutText(summed ? without : table.without, locale, (c) => columnLabel(locale, c, column(c).label), (c, v) => cell(locale, v, column(c), 0)) : "";
  if (paper)
    return (
      <Written
        title={label}
        make={() => {
          const lines = laid(table.rows);
          const write = (v: Table["rows"][number][number], c: Column, j: number) => ways[j]?.(v) || cell(locale, v, c, places[j], size(c)) || null;
          return {
            head: heads.map(([name, note]) => (note ? `${name} (${note})` : name)),
            numeric,
            rows: lines.map(({ row, sum: s }) => (s ? sum(s) : table.columns.map((c, j) => write(row![j], c, j)))),
            styles: rules?.length || look || table.per || stops.length ? lines.map(({ row, i, sum: s }) => table.columns.map((c, j) => (s ? { fontWeight: 600 } : { ...look?.cell(row![j], j, i), ...ruleStyle(rules, [c.name, c.label ?? undefined], row![j]) }))) : undefined,
            headStyles: look ? table.columns.map((_, j) => look.head(j)) : undefined,
            size: look?.table?.fontSize,
            note: left,
            total: summed ? table.columns.map((c, j) => (totals[j] !== null ? write(totals[j], c, j) ?? "" : j === first ? (stopAt(table.rows.length) ?? t("table.sum_of", { count: whole(locale, table.row_count) })) : "")) : null,
            sums: lines.flatMap(({ sum: s }, i) => (s ? [i] : [])),
            count: table.row_count,
          };
        }}
      />
    );
  const cutRows = table.row_count > shown.length && [t("table.shown", { shown: shown.length, total: whole(locale, table.row_count) }), table.truncated && t("table.truncated", { total: whole(locale, table.row_count) })].filter(Boolean).join(" ");
  // Written another way, a number is not what the rule for amounts says of it.
  const apart = summed && complete && !asked.some(Boolean) && roundsApart(table.columns, table.rows, places, true, table.columns.map(size));
  return (
    <>
      <TableScroll label={label} columns={table.columns.length} small fit={measured} note={cutRows}>
        <table className="sv-table" style={look?.table}>
          <thead>
            <tr>
              {table.columns.map((c, j) => (
                <th key={c.name} scope="col" style={look?.head(j)} className={numeric[j] ? "sv-num" : undefined} data-main={c.name === of ? "" : undefined}>
                  {heads[j][0]}
                  {heads[j][1] && ` (${heads[j][1]})`}
                  {c.hidden && <span className="sv-th-note">{t("table.hidden")}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {laid(shown).map(({ row, i, sum: s }) => s ? (
              <tr key={`sum ${i}`} className="sv-subtotal">
                {sum(s).map((text, j) => (
                  <td key={names[j]} className={numeric[j] ? "sv-num" : undefined} style={look && asked[j]?.align ? { textAlign: asked[j]!.align! } : undefined}>
                    {text}
                  </td>
                ))}
              </tr>
            ) : (
              <tr key={i}>
                {table.columns.map((c, j) => (
                  <td key={c.name} {...counted(c.name, numeric[j], row[j], codes[j], ways[j] ? cellSize(asked[j]) : size(c))} className={numeric[j] ? (Number(row[j]) < 0 && !stops.length ? "sv-num sv-minus" : "sv-num") : undefined} style={look ? { ...look.cell(row[j], j, i), ...ruleStyle(rules, [c.name, c.label ?? undefined], row[j]) } : ruleStyle(rules, [c.name, c.label ?? undefined], row[j])}>
                    {opens && c.name === of && typeof row[j] === "number" ? (
                      <button type="button" className="sv-cell" aria-label={t("table.open", { value: ways[j]?.(row[j]) || cell(locale, row[j], c, places[j], size(c)) })} onClick={() => open(row)}>
                        {ways[j]?.(row[j]) || cell(locale, row[j], c, places[j], size(c))}
                      </button>
                    ) : ways[j]?.(row[j]) || cell(locale, row[j], c, places[j], size(c)) || <span className={j === 0 ? "sv-none" : "sv-sr"}>{t("value.none")}</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {summed && (
            <tfoot>
              <tr>
                {table.columns.map((c, j) => (
                  <td key={c.name} className={numeric[j] ? "sv-num" : undefined} style={look && asked[j]?.align ? { textAlign: asked[j]!.align! } : undefined} data-said={j === first ? "" : undefined}>
                    {totals[j] !== null ? ways[j]?.(totals[j]) || cell(locale, totals[j], c, places[j], size(c)) : j === first ? (stopAt(table.rows.length) ?? t("table.sum_of", { count: whole(locale, table.row_count) })) : null}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </TableScroll>
      {left && <p className="sv-tile-note">{left}</p>}
      {apart && <p className="sv-tile-note">{t("table.rounded")}</p>}
    </>
  );
}

/** Whether a tile's figure passed every check, with nothing left to say about it. */
export function settled(locale: Locale, tile: TileData): boolean {
  if (!tile.trust || tile.form === "text") return false;
  const { checks, stale, refresh } = tile.trust;
  const line = checksLine(locale, checks, stale ? "stale" : "ok", false);
  return line.tone === "pass" && !line.partly && !refresh.running && !refresh.failed;
}

/** Said once for a board: which of its figures passed every check. Null when none did, and the tiles say why. */
export function useAllChecked(): (tiles: TileData[]) => string | null {
  const { locale, t } = useCopy();
  return (tiles) => {
    const fine = tiles.filter((x) => settled(locale, x)).map((x) => x.trust!.updated_at);
    const figures = tiles.filter((x) => x.form !== "text").length;
    if (!fine.length) return null;
    const oldest = fine.filter(Boolean).sort()[0];
    const some = fine.length * 2 < figures;
    // "The others are checked" is wrong of one in eleven.
    return oldest ? t(some ? "front.some_checked" : fine.length === figures ? "front.all_checked" : "front.rest_checked", { when: when(locale, oldest), count: fine.length, all: figures }) : t("trust.checked_only");
  };
}

/**
 * Whether the figure is checked, and how old it is. With `quiet`, a page that says it once for all its tiles
 * leaves it out where everything passed.
 */
export function TrustLine({ tile, quiet }: { tile: TileData; quiet?: boolean }) {
  const { locale, t } = useCopy();
  const narrow = useNarrow();
  if (tile.form === "text") return null;
  if (quiet && settled(locale, tile)) return null;
  if (!tile.trust) return null;
  const { checks, stale, updated_at, refresh } = tile.trust;
  // That nobody has checked it is said once for the page (PageChecked).
  if (!checks.length && !refresh.running && !refresh.failed) return null;
  const line = checksLine(locale, checks, stale ? "stale" : "ok", false);
  return (
    <div className="sv-tile-trust">
      <p className="sv-line">
        {line.tone !== "pass" && <Mark tone={line.tone} />}
        <span>
          {narrow ? <Short text={trustLine(locale, line, updated_at && when(locale, updated_at))} /> : trustLine(locale, line, updated_at && when(locale, updated_at))}
          {refresh.running && ` ${t("tile.refreshing")}`}
        </span>
      </p>
      {refresh.failed && !refresh.running && (
        <p className="sv-line sv-tile-bad">
          <Mark tone="fail" />
          <span>{t("tile.refresh_failed")}</span>
        </p>
      )}
    </div>
  );
}

/** What the server may have drawn a form as when its numbers cannot be drawn that way. */
const PICTURED: Partial<Record<Form, (Form | string)[]>> = { bars: ["pie"], column: ["stacked"], stacked: ["stacked100"] };

const METERS = ["gauge", "progress", "bullet"];
/** Drawn as high as their bars are, unless there is less room than that. */
const OWN_HEIGHT = ["hbar", "progress", "bullet"];
/** The least height of a chart someone made. On a big screen it is little, since the chart takes what the tile has. */
const leastOf = (type: string, large: number, fill: boolean) => (large && fill ? 120 * large : (large || 1) * (SHORT[type] ?? 240));
/** Charts that need less height than the rest, or for bars only a least one. */
const SHORT: Record<string, number> = { progress: 100, bullet: 100, gauge: 190, hbar: 120 };

/** What a chosen height does to the usual one. On a big screen the tile decides. */
const HEIGHT: Record<string, number> = { low: 0.65, "": 1, high: 1.7 };

/** The least height of a chart in a tile that has a height of its own: it takes the room there is. */
const LEAST_FIT = 60;

/** What a chosen size does to the figure: the largest can be read across a room. */
const GROWN: Record<string, number> = { small: 0.75, large: 1.5, huge: 2.4 };

const PROBLEM = { failed: "tile.failed", hidden: "tile.hidden", deleted: "tile.deleted" } as const;

type Dated = Pick<TileData, "in_period" | "fixed" | "grain" | "from" | "to" | "mark" | "about" | "as_of" | "so_far" | "over" | "held" | "held_before">;

/** The stretch of time the figure is of. A year still running is named by the months it holds. */
const datesOf = (locale: Locale, tile: Dated): string | null | undefined =>
  tile.in_period || tile.fixed || tile.grain === "year"
    ? tile.from && tile.to && spanText(locale, tile.from, tile.to)
    : tile.mark && periodText(locale, tile.mark, tile.grain);

/** The time beside the figure: its dates and how far they have come, or the day it stands at. */
export function timeBeside(locale: Locale, tile: Dated, said: string[] = []): string | null | undefined {
  if (tile.about) return periodText(locale, tile.about[1], tile.about[0]);
  if (tile.held) return heldText(locale, tile);
  if (tile.as_of) return tr(locale, "report.as_of", { when: dateText(locale, tile.as_of) });
  const at = datesOf(locale, tile);
  if (!at) return at;
  const by = soFar(locale, at, tile.so_far);
  // "In total" is said once, of the names or of the months.
  const summed = tile.over === "sum" && said.some((s) => s.endsWith(tr(locale, "figure.sum")));
  return tile.over && !summed ? tr(locale, `figure.over_${tile.over}`, { when: by }) : by;
}

/** What the tile shows: its figure, its chart, or why there is none. */
export function TileBody({ tile, large = 0, rows = ROWS_LARGE, said, plain, fit, href }: { tile: TileData; large?: number; rows?: number; said?: string | null; plain?: boolean; fit?: boolean; href?: string | null }) {
  const { locale, t } = useCopy();
  const rowsOf = useContext(TileRows);
  const field = useField();
  const { form, problem } = tile;
  const name = tile.title;
  const narrow = useNarrow();
  const against = useMemo(() => (tile.deviates ? undefined : movedAt(locale, tile.points ?? [], tile.grain, tile.unit)), [locale, tile.deviates, tile.points, tile.grain, tile.unit]);
  const brief = narrow ? PLAIN_NARROW : PLAIN_WIDE;
  const most = large ? rows : plain && !tile.chosen?.rows ? brief : null;
  // Another number of rows was just chosen: what is here of them shows at once.
  const asked = tile.rows && !tile.bar_ends ? (tile.bars ?? []).slice(0, tile.rows) : (tile.bars ?? []);
  const { items: bars, ends } = few(asked, most, tile.bar_order, tile.bar_ends, !!large);
  // Asked before anything returns: a tile that goes empty with the period is still the same tile.
  const left = useLeftOut({ names: tile.bar_count ?? null, shown: bars.length, order: tile.bar_order ?? "desc", ends }, {
    total: tile.lead ? null : totalOfAll(tile.of, tile.value),
    drawn: bars.map((b) => b[1]),
    unit: tile.unit,
    word: wordOf(columnLabel(locale, tile.metric ?? "", tile.label), null, tile.type),
    amounts: tile.look?.amounts,
  });
  if (tile.image) return <img className="hv-image" src={tile.image.src} alt={tile.title} style={{ objectFit: tile.image.fit as "contain" }} />;
  if (tile.filter) return <PageFilter filter={tile.filter} />;
  if (form === "text") return <div className="sv-tile-text"><Note text={tile.text ?? ""} look={tile.note} /></div>;
  if (problem === "few") return <p className="sv-cap">{t("tile.few")}</p>;
  if (problem === "empty" && tile.empty_text) return <p className="sv-cap">{tile.empty_text}</p>;
  if (problem === "empty" && tile.yours) return <p className="sv-cap">{tile.yours}</p>;
  if (problem === "empty") return <p className="sv-cap">{t(tile.in_period ? "tile.empty" : "tile.empty_always")}</p>;
  if (problem === "hidden" && tile.hidden_by !== undefined) return <p className="sv-cap">{tile.hidden_by ? t("answer.shut", { who: tile.hidden_by }) : t("answer.shut_by_none")}</p>;
  if (problem)
    return (
      <p className="sv-line sv-message">
        <Mark tone={problem === "hidden" ? "wait" : "fail"} />
        <span>{t(PROBLEM[problem])}</span>
      </p>
    );
  if (tile.source === "sql")
    return (
      <>
        <SqlBody tile={tile} large={large} rows={rows} fit={fit} />
      </>
    );

  const figure = tile.value === null || tile.value === undefined ? null : figureOf(locale, tile.value, tile.of);
  // Somebody has said that the number is not to stand over the chart, and the names are what it is here.
  const opening = form === "figure" || tile.look?.showFigure !== false ? tile.opening : null;
  // A chart or a table of the names has their numbers on it: only what stands around them is said.
  const listed = !!opening && (form === "figure" || (form === "table" && !!plain));
  const has = !opening && (figure !== null || !!tile.lead) && (form === "figure" || tile.look?.showFigure !== false);
  const how = tile.look?.amounts;
  const say = (v: number, unit = tile.unit) => amountIn(locale, how, v, unit);
  const beside = has ? besideFigure(locale, tile.of, withWord(say(tile.value!), tile), tile.share, tile.lead) : "";
  const top = has ? largest(locale, tile, (v) => say(v)) : null;
  const inWords = (shape: string) => t(`form.${shape}` as StringId).toLowerCase();
  const at = timeBeside(locale, tile, top?.said);
  const text = large ? 20 * large : 12.5;
  const marked = tile.mark && (tile.in_period || tile.fixed) && tile.from && tile.to ? { start: tile.from.slice(0, 10), end: tile.to.slice(0, 10) } : null;
  // Another form was just chosen, and its numbers are on their way.
  const picture = tile.picture && (tile.picture.form === form || PICTURED[tile.picture.form]?.includes(form)) ? tile.picture : null;
  const bare = picture?.form === "bars" && picture.rest ? picture.rows.slice(0, -1) : (picture?.rows ?? []);
  const drawn = picture?.form === "bars" ? few(bare, most, picture.order, picture.ends, !!large) : null;
  // With fewer bars than there were, the rest is more than it says.
  const all = drawn?.items.length === bare.length;
  const own = ofOne(tile.look, tile.metric);
  const grown = (large || fit ? 1 : HEIGHT[tile.height ?? ""]) ?? 1;
  const height = large ? 120 * large : fit ? LEAST_FIT : (plain && narrow ? 160 : 200) * grown;
  // The number of a tile that is a number, as large as somebody has asked for.
  const grownBy = form === "figure" ? GROWN[tile.look?.textSize ?? ""] : undefined;
  const made = tile.made && tile.chart_type === tile.made.chart_type ? tile.made : null;
  const card = made?.widget_type === "kpi" && figure ? kpiText(figure.value, made.config as KpiConfig, locale, (v) => say(v, null)) : null;
  const chart = made?.widget_type === "chart" && made.rows.length ? made : null;
  const fill = fit || rows === 1 || !OWN_HEIGHT.includes(chart?.chart_type ?? "");
  // These say the number themselves.
  const meter = !!chart && METERS.includes(chart.chart_type ?? "");
  const wordFor = (c: string) => made?.labels?.[c] ?? (form === "table" || tile.metric === c ? columnLabel(locale, c) : c === "previous_period" ? nameOf(c, locale) : c);
  const lately = tile.grain === "day" && tile.fixed && tile.mark && isYesterday(tile.mark) ? t("figure.yesterday") : null;
  // The figure over the chart has its unit, and seldom its name.
  const counts = columnLabel(locale, tile.metric ?? "", tile.label);
  const measure = tile.metric ? measureOf({ label: counts, unit: tile.unit, title: name, unitSaid: has && picture?.form !== "bars" && !picture?.split }) : undefined;
  const when = lately ?? (at && at !== said && !saidAlready(top?.said ?? [], at) ? at : null);
  const span = top && [readOn(top.said.join(", "), when), top.among, at && ownTime(locale, tile) && t("period.whatever")].filter(Boolean).join(", ");
  // On a board the numbers stand on the bars, or beside the names, where that is all there is to show.
  const months = !!field && !chart && !picture && drawsMonths(tile);
  const names = !field || chart || (listed && plain) ? null : picture ? namesIn(picture, tile.look) : form === "bars" && drawsNames(tile.look, ends) ? bars : null;
  const fits = field && !tile.lead && top ? ({ "--len": top.text.length } as CSSProperties) : undefined;
  return (
    <>
      {has && !meter && field?.picked && (
        <p className="sv-tile-figure" style={fits}>
          {field.picked.text}
          <small>{field.picked.when}</small>
        </p>
      )}
      {has && !meter && !field?.picked && (
        <p
          className={`sv-tile-figure${tile.lead ? " sv-named" : ""}${grownBy ? " sv-tile-grown" : ""}`}
          style={grownBy ? ({ "--sv-grown": grownBy } as CSSProperties) : fits}
        >
          {tile.lead ? top!.text : card ? <span style={card.color ? { color: card.color } : undefined}>{card.text}</span> : top!.text}
          {span && <small>{span}</small>}
        </p>
      )}
      {opening && <Opening of={opening} label={name} bare={!listed} />}
      {meter && span && <p className="sv-tile-change">{span}</p>}
      {has && tile.left && <p className="sv-tile-change">{tile.left}</p>}
      {card && (made!.config as KpiConfig).kpiSubtitle && <p className="sv-tile-change">{(made!.config as KpiConfig).kpiSubtitle}</p>}
      {beside && <p className="sv-tile-change">{beside}</p>}
      {has && (tile.than_usual || tile.change || tile.year_change) && (
        <p className="sv-tile-change">{tile.than_usual || (plain ? [tile.change ?? tile.year_change] : [tile.change, tile.year_change]).filter((c) => !!c).map((c, i, all) => changeText(locale, t, c, tile, i > 0, all.some((x) => x.percent === null))).join(", ")}</p>
      )}
      {has && form !== "table" && !!tile.also?.length && (
        <p className="sv-tile-change">
          {(tile.also.length > 4 ? tile.also.slice(0, 1) : tile.also)
            .map((a) =>
              a.when
                ? t("figure.also_when", { label: a.label, when: a.when, value: say(a.value, a.unit), first: a.first!, own: say(a.own!) })
                : alsoText(locale, a, say(a.value, a.unit)),
            )
            .join(" ")}
        </p>
      )}
      {has && <Told of={tile.told} className="sv-tile-change" away={!href} />}
      <Caveat text={tile.caveat} short={plain || fit} />
      {picture && picture.form !== form && (
        <p className="sv-tile-apart">
          {form === "pie" ? t("tile.no_pie") : t("tile.other_form", { asked: inWords(form), drawn: inWords(picture.form) })}
        </p>
      )}
      {chart && picture && <NotAs of={picture} />}
      {chart && !(listed && plain) && (
        <WidgetChart
          type={chart.chart_type ?? "bar"}
          data={{ ...chart, label: counts, unit: chart.unit ?? tile.unit, above: has, labels: Object.fromEntries(chart.columns.map((c) => [c, wordFor(c)])) }}
          config={chart.config}
          name={name}
          locale={locale}
          height={fit ? LEAST_FIT : leastOf(chart.chart_type ?? "", large, fill) * grown}
          fill={fill}
          text={text}
          print={680}
        />
      )}
      {chart && picture && <LeftOut of={picture} />}
      {months && <Months points={tile.points!} grain={tile.grain} unit={tile.unit} marked={marked} name={name} column={tile.mark_column} say={(v) => say(v)} />}
      {names && names.length > 0 && <NameRows rows={names} unit={tile.unit} amounts={how} name={name} column={tile.mark_column} rest={picture?.rest} note={picture ? <LeftOut of={picture} /> : left} />}
      <Marked column={tile.mark_column}>
        {!chart && picture && !names && !(listed && plain) && (
          <Picture
            picture={drawn ? { ...picture, rows: all ? picture.rows : drawn.items, rest: picture.rest && all, left: all ? picture.left : null, shown: drawn.items.length, ends: drawn.ends } : picture}
            name={name}
            look={tile.look}
            marked={picture.split ? null : marked}
            measure={measure}
            height={height}
            fill={picture.form !== "bars"}
            text={text}
            total={tile.lead ? null : totalOfAll(tile.of, tile.value)}
          />
        )}
        {!months && !chart && !picture && (form === "line" || form === "column") && !!tile.points?.length && (
          <CountedIn.Provider value={wordOf(counts, tile.unit, tile.type)}>
            <TimeChart
              points={tile.points}
              form={form === "line" ? (tile.way === "area" ? "area" : "line") : "columns"}
              grain={tile.grain}
              unit={tile.unit}
              marked={marked}
              name={name}
              config={own}
              against={against}
              measure={measure}
              locale={locale}
              height={height}
              fill
              text={text}
            />
          </CountedIn.Provider>
        )}
        {!names && !chart && !picture && form === "bars" && bars.length > 0 && !(listed && plain) && (
          <Bars
            rows={bars}
            // Eight times "dager" says no more than once in the figure above.
            unit={unsaid(tile.unit)}
            name={name}
            color={Array.isArray(own?.palette) ? own.palette[0] : undefined}
            colors={tile.look?.seriesColors}
            scaled={tile.look?.valueColors}
            losses={tile.look?.losses}
            lines={tile.look?.referenceLines}
            textSize={tile.look?.textSize}
            amounts={how ?? "whole"}
            adds={tile.adds}
            whole={tile.whole}
            measure={tile.look?.xAxisLabel || measure}
            locale={locale}
            note={left}
          />
        )}
      </Marked>
      {!chart && form === "table" && tile.table && !(listed && (plain || tile.table.columns.length < 3)) && (
        <SmallTable table={tile.table} label={name} most={field && !field.open ? FIELD_LINES : most} measured={!!large} plain={plain} config={made?.config} amounts={how} of={tile.metric} onOpen={rowsOf ? (at) => rowsOf(tile, at) : undefined} />
      )}
      {(how === "thousand" || how === "million") && form !== "figure" && !(form === "table" && made?.config?.columnFormats) && <p className="sv-tile-note">{t(`tile.in_${how}s`)}</p>}
      {tile.left_out && <p className="sv-tile-note">{tile.left_out}</p>}
      {tile.unfinished && !(has && tile.so_far) && !["figure", "bars", "pie"].includes(form) && <p className="sv-tile-note">{unfinishedText(locale, tile.unfinished, tile.grain)}</p>}
    </>
  );
}

/** What the page can do with a filter that stands on it. Without it the tile says what is chosen. */
export const FilterContext = createContext<{ picked: Record<string, unknown>; set: (column: string, value: unknown) => void; load: (filter: string) => Promise<Choices>; clicks: Press[] } | null>(null);

function PageFilter({ filter }: { filter: NonNullable<TileData["filter"]> }) {
  const { locale } = useCopy();
  const page = useContext(FilterContext);
  const said = page && filter.column in page.picked;
  return (
    <Slicer
      filter={filter}
      // What was just chosen shows at once.
      value={said ? page.picked[filter.column] || null : filter.value}
      unseen={filter.unseen && !said}
      set={page ? (value) => page.set(filter.column, value) : undefined}
      load={page ? () => page.load(filter.id) : undefined}
      locale={locale}
      named={false}
    />
  );
}

/** What the number of a tile covers, and what the reader has chosen on the page that it does not follow. They stand under
 *  the chart, where a tile that is too low for all of it does not cut them off. */
export function TileNotes({ tile }: { tile: TileData }) {
  const { locale } = useCopy();
  if (tile.problem) return null;
  return (
    <>
      {tile.covers && <p className="sv-tile-note">{tile.covers}</p>}
      {!!tile.unfiltered?.length && <p className="sv-tile-note">{doesNotFollow(locale, tile.unfiltered, tile.why, readable)}</p>}
    </>
  );
}

/** Which of the names a chart shows, where it has not got all of them. */
function LeftOut({ of }: { of: PictureData }) {
  const note = useLeftOut(of);
  return note ? <p className="sv-tile-note">{note}</p> : null;
}

function SqlBody({ tile, large, rows: room, fit }: { tile: TileData; large: number; rows: number; fit?: boolean }) {
  const { locale } = useCopy();
  const field = useField();
  const { result } = tile;
  if (!result) return null;
  const { columns, rows } = result;
  // Nobody here reads `amount_ex_vat_sum`: a column without a name of its own gets readable words.
  const said = displayNames(columns, tile.config as SavedConfig | null, locale);
  const names = Object.fromEntries(columns.map((c, i) => [c, plainName(said[i])]));
  const config = { ...tile.config, _visual: { columnDisplayNames: names } };
  if (tile.form === "figure") {
    // Alone, the number stands the way every other figure here does.
    if (columns.length === 1 && !Object.keys(tile.config ?? {}).some((k) => k !== "_visual") && typeof rows[0]?.[0] === "number")
      return <p className="sv-tile-figure">{valueText(locale, rows[0][0])}</p>;
    return <Kpi columns={columns} rows={rows} config={config} locale={locale} />;
  }
  const fill = fit || room === 1 || !OWN_HEIGHT.includes(tile.chart_type ?? "");
  if (tile.form === "chart" && rows.length)
    return (
      <SavedChart
        type={tile.chart_type || "bar"}
        columns={columns}
        rows={rows}
        adds={tile.result?.adds}
        config={config}
        name={tile.title}
        locale={locale}
        height={fit ? LEAST_FIT : leastOf(tile.chart_type ?? "", large, fill)}
        fill={fill || !!large}
        still={!!large}
        text={large ? 20 * large : 12.5}
        print={680}
      />
    );
  return (
    <SmallTable
      label={tile.title}
      most={large ? room : field && !field.open ? FIELD_LINES : null}
      measured={!!large}
      config={tile.config}
      table={{
        columns: result.columns.map((name, i) => ({ name, type: result.column_types?.[i], label: names[name] })),
        rows: result.rows,
        row_count: result.row_count ?? result.rows.length,
        truncated: result.truncated,
        sums: result.sums,
        totals: result.totals,
        per: result.per,
        without: result.without,
      }}
    />
  );
}

/** Whether the name of a tile says which month its number is of. */
function namesTime(locale: Locale, tile: TileData): boolean {
  const day = tile.as_of ?? tile.about?.[1] ?? tile.from;
  const title = tile.title.toLowerCase();
  return !!day && periodText(locale, day, tile.about?.[0] === "year" ? "year" : "month").toLowerCase().split(" ").every((word) => title.includes(word));
}

/** Whether the number is of a time of its own, and nothing but the line beside it would say so. */
function ownTime(locale: Locale, tile: TileData): boolean {
  return !tile.in_period && !tile.followed && !tile.apart && tile.source !== "sql" && !tile.fixed && !namesTime(locale, tile);
}

/** Says so when the period above does not decide what this tile shows. */
export function PeriodNote({ tile }: { tile: TileData }) {
  const { locale, t } = useCopy();
  // Nothing here is for this reader, and the tile says so. What time it would have been of is no help.
  if (tile.problem === "empty" && tile.yours) return null;
  if (tile.in_period && tile.whole_only && tile.from && tile.to) {
    const span = spanText(locale, tile.from, tile.to);
    return <p className="sv-tile-apart">{t(`period.whole_${tile.whole_only}`, { period: tile.so_far ? soFar(locale, span, tile.so_far) : t("period.all_of", { period: span }) })}</p>;
  }
  if (tile.time || tile.in_period || tile.followed || tile.form === "text" || (tile.problem && tile.problem !== "empty" && tile.problem !== "few")) return null;
  // Somebody has chosen a time for the page, and this number is not of it.
  if (tile.apart && !tile.problem && !namesTime(locale, tile)) return <p className="sv-tile-apart">{t("period.apart")}</p>;
  // The line beside the figure has its day, and that the period does not change it.
  const beside = tile.opening || tile.lead || (typeof tile.value === "number" && figureOf(locale, tile.value, tile.of));
  if (beside && !tile.problem && tile.source !== "sql" && (tile.opening || timeBeside(locale, tile))) return null;
  if (tile.as_of) return <p className="sv-tile-apart">{t("period.as_of", { when: dateText(locale, tile.as_of) })}</p>;
  const at = !tile.problem && (tile.about ? periodText(locale, tile.about[1], tile.about[0]) : datesOf(locale, tile));
  return (
    <p className="sv-tile-apart">
      {at ? t("period.shows", { period: at }) : t(tile.timed || tile.source === "sql" ? "period.not_affected" : "period.no_time")}
    </p>
  );
}

/**
 * The dates the numbers of a tile made in the engineer view are of, beside its title as there. Null where the axis or
 * the page has said them.
 */
function datesBeside(locale: Locale, tile: TileData, said?: string | null): string | null {
  if (tile.source !== "sql" || !tile.in_period || !tile.from || !tile.to || tile.problem) return null;
  const { rows = [], column_types: types } = tile.result ?? {};
  if (rows.length > 1 && /^(DATE|TIMESTAMP)/i.test(types?.[0] ?? "")) return null;
  const dates = spanText(locale, tile.from, tile.to);
  return dates === said ? null : dates;
}

/** What the page offers for the marks of a tile, on the card that comes up at a press. */
/** Opens the rows behind a number in the table of a tile. Without it the numbers are only read. */
export const TileRows = createContext<((tile: TileData, at: { column: string; value: unknown; name: string; also?: { column: string; value: unknown }[] }) => void) | null>(null);
export const TileMarks = createContext<((tile: TileData) => MarkActions) | null>(null);

interface Props {
  tile: TileData;
  /** On a big screen: how many pixels one of a 1080 line page is. */
  large?: number;
  /** The period the page has in its heading already. */
  said?: string | null;
  /** Where a click leads; nowhere without it. */
  href?: string | null;
  /** The front page: a smaller chart, and the first rows of a table. */
  plain?: boolean;
  /** The page says once for all its tiles that they are checked. */
  quiet?: boolean;
  /** The tile has a height of its own: what it shows takes the room there is, and scrolls where that is not enough. */
  fit?: boolean;
  /** Told when there is not height enough on the big screen for what the tile shows. */
  cramped?: (tile: string) => void;
  /** Its colours on a board, where a tile is a field that grows when it is pressed. */
  tone?: string;
  children?: ReactNode;
}

/** How long a field that is closing leaves the page before something else is done to it. */
const CLOSED_MS = 120;

/** One tile as it is read. The title is the link; a click anywhere on the tile that is not on a control follows it too. */
export default function Tile({ tile, large, said, href, plain, quiet = plain, fit, cramped, tone, children }: Props) {
  const [body, rows] = useRoom(tile, large, cramped);
  const offered = useContext(TileMarks);
  const page = useContext(FilterContext);
  const here = useOnPage((page?.clicks ?? []).filter((c) => c.widget === tile.id).map((c) => c.value), !!page && (page.clicks.length > 0 || Object.values(page.picked).some(isSet)));
  const marks = useMemo(() => offered?.(tile) ?? null, [offered, tile]);
  const { locale } = useCopy();
  const state = useMemo(() => (href ? { ...pressedOf(locale, tile, timeBeside(locale, tile)), worn: wornBy(tile) } : null), [href, locale, tile]);
  const units = unitsNote(tile.made?.config ?? (tile.form === "table" ? null : (tile.config as ChartConfig | null)), tile.title, locale);
  const named = namesTime(locale, tile) ? tile.title : over(tile.title, tile.time);
  const dates = datesBeside(locale, tile, said);
  // On a board it is a field, which grows when it is pressed. What is only read, or used where it stands, does not.
  const inField = tone !== undefined;
  const grows = inField && tile.form !== "text" && !tile.image && !tile.filter && !tile.problem;
  const { press, grown, close } = useGrown(grows);
  // What changes the page closes the field first, so that the page is seen to change.
  const inside = useMemo<MarkActions | null>(
    () => marks && ((...at) => marks(...at).map((a, i) => (i ? { ...a, run: () => (close(), setTimeout(a.run, CLOSED_MS)) } : a))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [marks],
  );
  const beside = (
    <>
      {units && <span className="sv-small">{` ${units}`}</span>}
      {dates && <span className="sv-small sv-tile-dates">{` ${dates}`}</span>}
    </>
  );
  const shown = (acts: MarkActions | null) => (
    <OnPageContext.Provider value={here}>
      <MarkContext.Provider value={acts}>
        <TileBody tile={tile} large={large} rows={rows} said={said} plain={plain} fit={fit && !inField} href={href} />
      </MarkContext.Provider>
    </OnPageContext.Provider>
  );
  return (
    <>
      <FieldContext.Provider value={inField ? CLOSED : null}>
        <article className={`sv-tile${href || grows ? " sv-tile-open" : ""}${tile.note?.plain ? " sv-tile-bare" : ""}${tone ? ` ${tone}` : ""}`} style={surface(tile.background)} onClickCapture={press} onClick={openTile(href, state)}>
          {tile.title && <h2>{href ? <Link href={href} state={state}>{named}</Link> : named}{beside}</h2>}
          {children}
          {!plain && <PeriodNote tile={tile} />}
          <div ref={body} className="sv-tile-body">
            <ToAnswer href={href} state={state}>
              {shown(marks)}
            </ToAnswer>
          </div>
          <div className="sv-tile-foot">
            <TileNotes tile={tile} />
            {plain && <PeriodNote tile={tile} />}
            <TrustLine tile={tile} quiet={quiet} />
          </div>
        </article>
      </FieldContext.Provider>
      {grown({
        title: <>{named}{beside}</>,
        href,
        state,
        children: (
          <>
            <PeriodNote tile={tile} />
            <div className="sv-tile-body">{shown(inside)}</div>
            <div className="sv-tile-foot">
              <TileNotes tile={tile} />
              <TrustLine tile={tile} />
            </div>
          </>
        ),
      })}
    </>
  );
}
