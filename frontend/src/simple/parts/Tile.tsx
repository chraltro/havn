import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import Bars from "../../charts/Bars";
import Kpi, { kpiText, type KpiConfig } from "../../charts/Kpi";
import Note from "../../charts/Note";
import SavedChart, { type SavedConfig } from "../../charts/SavedChart";
import WidgetChart from "../../charts/WidgetChart";
import { cellWriter, headingNote, type ColumnFormat } from "../../charts/cellFormat";
import { ruleStyle, type CellRule } from "../../charts/rules";
import { surface, unitsNote } from "../../charts/style";
import { builtLabel, nameOf, readable } from "../../charts/columns";
import TimeChart from "../../charts/TimeChart";
import { periodText, spanText, valueText } from "../../charts/format";
import { totalOf } from "../../table/totals";
import { useCopy } from "../context";
import type { Form, Tile as TileData, TileChange } from "../dashboards";
import { isYesterday, cellUnit, amountIn, cell, dateText, decimals, difference, headingOf, isNumeric, monthsIn, over, percent, sentence, when, whole } from "../format";
import { ofOne } from "../chartLook";
import { roundsApart } from "../roundingNote";
import { columnLabel, tr, type StringId } from "../strings";
import { alsoText, heldText, saidAlready, besideFigure, checksLine, figureOf, largest, movedAt, soFar, trustLine, unfinishedText } from "../summary";
import type { ChartConfig } from "../../charts/types";
import type { Column, Locale, Picture as PictureData, Table } from "../types";
import { Caveat } from "./Basis";
import Link from "./Link";
import Mark from "./Mark";
import Opening from "./Opening";
import Picture, { totalOfAll, useLeftOut } from "./Picture";
import { openTile } from "./openTile";
import { pressedOf, wornBy } from "./pressed";
import TableScroll from "./TableScroll";
import ToAnswer from "./ToAnswer";
import { useNarrow } from "../motion";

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

export function changeText(locale: Locale, t: ReturnType<typeof useCopy>["t"], c: TileChange, tile: Pick<TileData, "unit" | "grain" | "to" | "look">, next = false): string {
  const unit = tile.unit;
  const amount =
    c.difference === 0
      ? t("tile.same")
      : unit === "%"
        ? t("tile.points", { value: difference(locale, c.difference, [c.difference], "points") })
        : c.percent !== null
          ? percent(locale, c.percent)
          : `${c.difference > 0 ? "+" : ""}${amountIn(locale, tile.look?.amounts, c.difference, unit)}`;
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
  return { ...table, columns: move(table.columns), rows: table.rows.map(move), ...(table.sums ? { sums: move(table.sums) } : {}) };
}

function SmallTable({ table: given, label, most, measured, plain, config, amounts, of }: { table: Table; label: string; most: number | null; measured?: boolean; plain?: boolean; config?: Record<string, unknown> | null; amounts?: ChartConfig["amounts"]; of?: string }) {
  const { locale, t } = useCopy();
  const table = useMemo(() => nearer(given, of), [given, of]);
  // Only the number the tile is about is known to be an amount in kroner.
  const thousands = (c: Column) => amounts === "thousand" && c.name === of;
  const rules = config?.conditionalRules as CellRule[] | undefined;
  if (!table.rows.length) return <p className="sv-small">{t("table.empty")}</p>;
  // Written the way somebody has asked for in the engineer view.
  const asked = table.columns.map((c) => (config?.columnFormats as Record<string, ColumnFormat> | undefined)?.[c.name]);
  const ways = asked.map((a) => cellWriter(a, locale, config?.currency as string | undefined));
  const heads = table.columns.map((c, j) => [asked[j] || thousands(c) ? columnLabel(locale, c.name, c.label) : headingOf(locale, c), headingNote(asked[j], c.label ?? c.name, locale)] as const);
  const shown = few(table.rows, most, undefined, null, measured).items;
  const places = table.columns.map((c, j) => (thousands(c) ? 0 : decimals(table.rows.map((row) => row[j]), c, amounts !== "ore")));
  // The sum of some of the rows is not the total.
  const complete = table.rows.length >= (table.row_count ?? 0);
  const totals = table.sums ?? table.columns.map((c, j) => (complete && isNumeric(c.type) ? totalOf(c.name, table.rows.map((row) => row[j])) : null));
  const first = totals.findIndex((v) => v === null);
  const cutRows = table.row_count > shown.length && [t("table.shown", { shown: shown.length, total: whole(locale, table.row_count) }), table.truncated && t("table.truncated", { total: whole(locale, table.row_count) })].filter(Boolean).join(" ");
  const summed = !!config?.showSummary || (!!table.sums && !plain);
  // In thousands, and written another way, a number is not what the rule for amounts says of it.
  const apart = summed && complete && table.columns.every((c, j) => !asked[j] && !thousands(c)) && roundsApart(table.columns, table.rows, places, true);
  return (
    <>
      <TableScroll label={label} columns={table.columns.length} small fit={measured} note={cutRows}>
        <table className="sv-table">
          <thead>
            <tr>
              {table.columns.map((c, j) => (
                <th key={c.name} scope="col" className={isNumeric(c.type) ? "sv-num" : undefined} data-main={c.name === of ? "" : undefined}>
                  {heads[j][0]}
                  {heads[j][1] && ` (${heads[j][1]})`}
                  {c.hidden && <span className="sv-th-note">{t("table.hidden")}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={i}>
                {table.columns.map((c, j) => (
                  <td key={c.name} className={isNumeric(c.type) ? (Number(row[j]) < 0 ? "sv-num sv-minus" : "sv-num") : undefined} style={ruleStyle(rules, [c.name, c.label ?? undefined], row[j])}>
                    {ways[j]?.(row[j]) || cell(locale, row[j], c, places[j], thousands(c)) || <span className={j === 0 ? "sv-none" : "sv-sr"}>{t("value.none")}</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
          {summed && (
            <tfoot>
              <tr>
                {table.columns.map((c, j) => (
                  <td key={c.name} className={isNumeric(c.type) ? "sv-num" : undefined} data-said={j === first ? "" : undefined}>
                    {totals[j] !== null ? ways[j]?.(totals[j]) || cell(locale, totals[j], c, places[j], thousands(c)) : j === first ? t("table.sum_of", { count: whole(locale, table.row_count) }) : null}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </TableScroll>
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
export function useAllChecked(): (tiles: TileData[], others?: { fine: (string | null)[]; figures: number }) => string | null {
  const { locale, t } = useCopy();
  return (tiles, others) => {
    const fine = [...tiles.filter((x) => settled(locale, x)).map((x) => x.trust!.updated_at), ...(others?.fine ?? [])];
    const figures = tiles.filter((x) => x.form !== "text").length + (others?.figures ?? 0);
    if (!fine.length) return null;
    const oldest = fine.filter(Boolean).sort()[0];
    return oldest ? t(fine.length === figures ? "front.all_checked" : "front.rest_checked", { when: when(locale, oldest) }) : t("trust.checked_only");
  };
}

/**
 * Whether the figure is checked, and how old it is. With `quiet`, a page that says it once for all its tiles
 * leaves it out where everything passed.
 */
export function TrustLine({ tile, quiet }: { tile: TileData; quiet?: boolean }) {
  const { locale, t } = useCopy();
  if (tile.form === "text") return null;
  if (quiet && settled(locale, tile)) return null;
  if (!tile.trust) {
    if (tile.source === "answer") return null;
    return (
      <p className="sv-line sv-tile-trust">
        <Mark tone="wait" />
        <span>{t(tile.source === "metric" ? "tile.unchecked_metric" : "tile.unchecked_sql")}</span>
      </p>
    );
  }
  const { checks, stale, updated_at, refresh } = tile.trust;
  const line = checksLine(locale, checks, stale ? "stale" : "ok", false);
  return (
    <div className="sv-tile-trust">
      <p className="sv-line">
        {line.tone !== "pass" && <Mark tone={line.tone} />}
        <span>
          {trustLine(locale, line, when(locale, updated_at))}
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
export function timeBeside(locale: Locale, tile: Dated): string | null | undefined {
  if (tile.about) return periodText(locale, tile.about[1], tile.about[0]);
  if (tile.held) return heldText(locale, tile);
  if (tile.as_of) return tr(locale, "report.as_of", { when: dateText(locale, tile.as_of) });
  const at = datesOf(locale, tile);
  if (!at) return at;
  const by = soFar(locale, at, tile.so_far);
  return tile.over ? tr(locale, `figure.over_${tile.over}`, { when: by }) : by;
}

/** What the tile shows: its figure, its chart, or why there is none. */
export function TileBody({ tile, large = 0, rows = ROWS_LARGE, said, plain, href }: { tile: TileData; large?: number; rows?: number; said?: string | null; plain?: boolean; href?: string | null }) {
  const { locale, t } = useCopy();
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
    amounts: tile.look?.amounts,
  });
  if (tile.image) return <img className="hv-image" src={tile.image.src} alt={tile.title} style={{ objectFit: tile.image.fit as "contain" }} />;
  if (form === "text") return <div className="sv-tile-text"><Note text={tile.text ?? ""} look={tile.note} /></div>;
  if (problem === "few") return <p className="sv-cap">{t("tile.few")}</p>;
  if (problem === "empty" && tile.empty_text) return <p className="sv-cap">{tile.empty_text}</p>;
  if (problem === "empty") return <p className="sv-cap">{t(tile.in_period ? "tile.empty" : "tile.empty_always")}</p>;
  if (problem)
    return (
      <p className="sv-line sv-message">
        <Mark tone={problem === "hidden" ? "wait" : "fail"} />
        <span>{t(PROBLEM[problem])}</span>
      </p>
    );
  if (tile.source === "sql") return <SqlBody tile={tile} large={large} rows={rows} />;

  const at = timeBeside(locale, tile);
  const figure = tile.value === null || tile.value === undefined ? null : figureOf(locale, tile.value, tile.of);
  const opening = tile.opening;
  // A chart or a table of the names has their numbers on it: only what stands around them is said.
  const listed = !!opening && (form === "figure" || !!opening.said || (form === "table" && !!plain));
  const has = !opening && (figure !== null || !!tile.lead);
  const how = tile.look?.amounts;
  const say = (v: number, unit = tile.unit) => amountIn(locale, how, v, unit);
  // Whether to drop a product says more than the sums of its numbers do.
  const beside = has ? besideFigure(locale, tile.of, say(tile.value!), tile.share, tile.lead) : "";
  const top = has ? largest(locale, tile, (v) => say(v)) : null;
  const text = large ? 20 * large : 12.5;
  const marked = tile.mark && (tile.in_period || tile.fixed) && tile.from && tile.to ? { start: tile.from.slice(0, 10), end: tile.to.slice(0, 10) } : null;
  // Another form was just chosen, and its numbers are on their way.
  const picture = tile.picture && (tile.picture.form === form || PICTURED[tile.picture.form]?.includes(form)) ? tile.picture : null;
  const bare = picture?.form === "bars" && picture.rest ? picture.rows.slice(0, -1) : (picture?.rows ?? []);
  const drawn = picture?.form === "bars" ? few(bare, most, picture.order, picture.ends, !!large) : null;
  // With fewer bars than there were, the rest is more than it says.
  const all = drawn?.items.length === bare.length;
  const own = ofOne(tile.look, tile.metric);
  const grown = (large ? 1 : HEIGHT[tile.height ?? ""]) ?? 1;
  const height = large ? 120 * large : (plain && narrow ? 160 : 200) * grown;
  // The number of a tile that is a number, as large as somebody has asked for.
  const grownBy = form === "figure" ? GROWN[tile.look?.textSize ?? ""] : undefined;
  const made = tile.made && tile.chart_type === tile.made.chart_type ? tile.made : null;
  const card = made?.widget_type === "kpi" && figure ? kpiText(figure.value, made.config as KpiConfig, locale, (v) => say(v, null)) : null;
  const chart = made?.widget_type === "chart" && made.rows.length ? made : null;
  const fill = rows === 1 || !OWN_HEIGHT.includes(chart?.chart_type ?? "");
  // These say the number themselves.
  const meter = !!chart && METERS.includes(chart.chart_type ?? "");
  const wordFor = (c: string) => made?.labels?.[c] ?? (form === "table" || tile.metric === c ? columnLabel(locale, c) : c === "previous_period" ? nameOf(c, locale) : c);
  const lately = tile.grain === "day" && tile.fixed && tile.mark && isYesterday(tile.mark) ? t("figure.yesterday") : null;
  const span = top && [...top.said, lately, at !== said && at && !saidAlready(top.said, at) && at, top.among, at && ownTime(locale, tile) && t("period.whatever")].filter(Boolean).join(", ");
  return (
    <>
      {has && !meter && (
        <p
          className={`sv-tile-figure${tile.lead ? " sv-named" : ""}${grownBy ? " sv-tile-grown" : ""}`}
          style={grownBy ? ({ "--sv-grown": grownBy } as CSSProperties) : undefined}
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
        <p className="sv-tile-change">{tile.than_usual || (plain ? [tile.change ?? tile.year_change] : [tile.change, tile.year_change]).filter((c) => !!c).map((c, i) => changeText(locale, t, c, tile, i > 0)).join(", ")}</p>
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
      {!opening?.said && <Caveat text={tile.caveat} short={plain} />}
      {picture && picture.form !== form && (
        <p className="sv-tile-apart">
          {form === "pie" ? t("tile.no_pie") : t("tile.other_form", { asked: t(`form.${form}` as StringId), drawn: t(`form.${picture.form}` as StringId) })}
        </p>
      )}
      {chart && !(listed && plain) && (
        <WidgetChart
          type={chart.chart_type ?? "bar"}
          data={{ ...chart, labels: Object.fromEntries(chart.columns.map((c) => [c, wordFor(c)])) }}
          config={chart.config}
          name={name}
          locale={locale}
          height={leastOf(chart.chart_type ?? "", large, fill) * grown}
          fill={fill}
          text={text}
          print={680}
        />
      )}
      {chart && picture && <LeftOut of={picture} />}
      {!chart && picture && !(listed && plain) && (
        <Picture
          picture={drawn ? { ...picture, rows: all ? picture.rows : drawn.items, rest: picture.rest && all, left: all ? picture.left : null, shown: drawn.items.length, ends: drawn.ends } : picture}
          name={name}
          look={tile.look}
          marked={picture.split ? null : marked}
          height={height}
          fill={picture.form !== "bars"}
          text={text}
          total={tile.lead ? null : totalOfAll(tile.of, tile.value)}
        />
      )}
      {!chart && !picture && (form === "line" || form === "column") && !!tile.points?.length && (
        <TimeChart
          points={tile.points}
          form={form === "line" ? "line" : "columns"}
          grain={tile.grain}
          unit={tile.unit}
          marked={marked}
          name={name}
          config={own}
          against={against}
          locale={locale}
          height={height}
          fill
          text={text}
        />
      )}
      {!chart && !picture && form === "bars" && bars.length > 0 && !(listed && plain) && (
        <Bars
          rows={bars}
          // Eight times "dager" says no more than once in the figure above.
          unit={tile.unit === "%" ? "%" : null}
          name={name}
          color={Array.isArray(own?.palette) ? own.palette[0] : undefined}
          colors={tile.look?.seriesColors}
          losses={tile.look?.losses}
          lines={tile.look?.referenceLines}
          textSize={tile.look?.textSize}
          amounts={how ?? "whole"}
          adds={tile.adds}
          whole={tile.whole}
          locale={locale}
          note={left}
        />
      )}
      {!chart && form === "table" && tile.table && !(listed && (plain || tile.table.columns.length < 3)) && (
        <SmallTable table={tile.table} label={name} most={most} measured={!!large} plain={plain} config={made?.config} amounts={how} of={tile.metric} />
      )}
      {how === "thousand" && form !== "figure" && <p className="sv-tile-note">{t("tile.in_thousands")}</p>}
      {tile.left_out && <p className="sv-tile-note">{tile.left_out}</p>}
      {tile.covers && <p className="sv-tile-note">{tile.covers}</p>}
      {tile.unfinished && !(has && tile.so_far) && !["figure", "bars", "pie"].includes(form) && <p className="sv-tile-note">{unfinishedText(locale, tile.unfinished, tile.grain)}</p>}
    </>
  );
}

/** Which of the names a chart shows, where it has not got all of them. */
function LeftOut({ of }: { of: PictureData }) {
  const note = useLeftOut(of);
  return note ? <p className="sv-tile-note">{note}</p> : null;
}

function SqlBody({ tile, large, rows: room }: { tile: TileData; large: number; rows: number }) {
  const { locale } = useCopy();
  const { result } = tile;
  if (!result) return null;
  const { columns, rows } = result;
  // Nobody here reads `amount_ex_vat_sum`: a column without a name of its own gets readable words.
  const saved = (tile.config as SavedConfig | null)?._visual;
  const names = Object.fromEntries(
    columns.map((c) => [c, saved?.columnDisplayNames?.[c] || (saved?.table ? builtLabel(c, locale) : readable(c))]),
  );
  const config = { ...tile.config, _visual: { columnDisplayNames: names } };
  if (tile.form === "figure") {
    // Alone, the number stands the way every other figure here does.
    if (columns.length === 1 && !Object.keys(tile.config ?? {}).some((k) => k !== "_visual") && typeof rows[0]?.[0] === "number")
      return <p className="sv-tile-figure">{valueText(locale, rows[0][0])}</p>;
    return <Kpi columns={columns} rows={rows} config={config} locale={locale} />;
  }
  const fill = room === 1 || !OWN_HEIGHT.includes(tile.chart_type ?? "");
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
        height={leastOf(tile.chart_type ?? "", large, fill)}
        fill={fill || !!large}
        still={!!large}
        text={large ? 20 * large : 12.5}
        print={680}
      />
    );
  return (
    <SmallTable
      label={tile.title}
      most={large ? room : null}
      measured={!!large}
      config={tile.config}
      table={{
        columns: result.columns.map((name, i) => ({ name, type: result.column_types?.[i], label: names[name] })),
        rows: result.rows,
        row_count: result.row_count ?? result.rows.length,
        truncated: result.truncated,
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
  if (tile.in_period && tile.whole_only && tile.from && tile.to)
    return <p className="sv-tile-apart">{t(`period.whole_${tile.whole_only}`, { period: spanText(locale, tile.from, tile.to) })}</p>;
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
  /** Told when there is not height enough on the big screen for what the tile shows. */
  cramped?: (tile: string) => void;
  children?: ReactNode;
}

/** One tile as it is read. The title is the link; a click anywhere on the tile that is not on a control follows it too. */
export default function Tile({ tile, large, said, href, plain, quiet = plain, cramped, children }: Props) {
  const [body, rows] = useRoom(tile, large, cramped);
  const { locale } = useCopy();
  const state = useMemo(() => (href ? { ...pressedOf(locale, tile, timeBeside(locale, tile)), worn: wornBy(tile) } : null), [href, locale, tile]);
  const units = unitsNote(tile.made?.config, tile.title, locale);
  const named = namesTime(locale, tile) ? tile.title : over(tile.title, tile.time);
  return (
    <article className={`sv-tile${href ? " sv-tile-open" : ""}${tile.note?.plain ? " sv-tile-bare" : ""}`} style={surface(tile.background)} onClick={openTile(href, state)}>
      {tile.title && <h2>{href ? <Link href={href} state={state}>{named}</Link> : named}{units && <span className="sv-small">{` ${units}`}</span>}</h2>}
      {children}
      {!plain && <PeriodNote tile={tile} />}
      <div ref={body} className="sv-tile-body">
        <ToAnswer href={href} state={state}>
          <TileBody tile={tile} large={large} rows={rows} said={said} plain={plain} href={href} />
        </ToAnswer>
      </div>
      <div className="sv-tile-foot">
        {plain && <PeriodNote tile={tile} />}
        <TrustLine tile={tile} quiet={quiet} />
      </div>
    </article>
  );
}
