import type { ReactNode } from "react";
import Bars from "../../charts/Bars";
import Kpi from "../../charts/Kpi";
import SavedChart, { type SavedConfig } from "../../charts/SavedChart";
import { builtLabel, readable } from "../../charts/columns";
import TimeChart from "../../charts/TimeChart";
import { number, periodText, spanText, TAG, valueText } from "../../charts/format";
import { useCopy } from "../context";
import type { Form, Tile as TileData, TileChange } from "../dashboards";
import { cell, isNumeric, lastMonth, when, whole } from "../format";
import { ofOne } from "../chartLook";
import { columnLabel, type StringId } from "../strings";
import { besideFigure, checksLine, figureOf, trustLine, unfinishedText } from "../summary";
import type { Locale, Picture as PictureData, Table } from "../types";
import Link from "./Link";
import Mark from "./Mark";
import Picture, { useLeftOut } from "./Picture";
import { openTile } from "./openTile";
import TileCaveat from "./TileCaveat";
import { useNarrow } from "../motion";

/** How many rows there is room for on a big screen and on the front page. The server has cut the list for a dashboard. */
const ROWS_LARGE = 5;
const BARS_LARGE = 4;
/** The front page: three on a phone, where it should fit in one look, and what fills the tile beside a chart on a wide screen. */
const PLAIN_NARROW = 3;
const PLAIN_WIDE = 6;

/** `items` where there is room for `most`, as `few` in engine/dashboards/forms.py: never one or two left out, nor half a week. */
function few<T>(items: T[], most: number | null, order?: PictureData["order"], ends?: [number, number] | null): { items: T[]; ends?: [number, number] | null } {
  if (most === null || items.length <= most + 2 || (order === "own" && items.length <= 12)) return { items, ends };
  if (!ends) return { items: items.slice(0, most) };
  const last = Math.floor(most / 2);
  return { items: [...items.slice(0, most - last), ...items.slice(-last)], ends: [most - last, last] };
}

function changeText(locale: Locale, t: ReturnType<typeof useCopy>["t"], c: TileChange, tile: TileData): string {
  const sign = { signDisplay: "exceptZero", maximumFractionDigits: 1 } as const;
  const unit = tile.unit;
  const amount =
    c.difference === 0
      ? t("tile.same")
      : unit === "%"
        ? t("tile.points", { value: number(locale, c.difference, sign) })
        : c.percent !== null
          ? new Intl.NumberFormat(TAG[locale], { ...sign, style: "percent" }).format(c.percent / 100)
          : `${c.difference > 0 ? "+" : ""}${valueText(locale, c.difference, unit)}`;
  const then =
    c.kind === "last12"
      ? t("tile.last12_before")
      : c.kind === "before"
        ? periodText(locale, c.then[0]!, tile.grain)
        : spanText(locale, c.then[0]!, c.then[1]!);
  // The newest month is still running, so the change is about the whole ones before it.
  const shorter = c.now[1] && tile.to && c.kind !== "before" && c.now[1] < tile.to.slice(0, 10);
  if (!shorter) return t("tile.change", { change: amount, period: then });
  return t("tile.change_until", { change: amount, month: lastMonth(locale, c.now[1]!), period: then });
}

function SmallTable({ table, label, most }: { table: Table; label: string; most: number | null }) {
  const { locale, t } = useCopy();
  if (!table.rows.length) return <p className="sv-small">{t("table.empty")}</p>;
  const shown = few(table.rows, most).items;
  return (
    <>
      <div className="sv-table-scroll" role="region" aria-label={label} tabIndex={0}>
        <table className="sv-table">
          <thead>
            <tr>
              {table.columns.map((c) => (
                <th key={c.name} scope="col" className={isNumeric(c.type) ? "sv-num" : undefined}>
                  {columnLabel(locale, c.name, c.label)}
                  {c.hidden && <span className="sv-th-note">{t("table.hidden")}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={i}>
                {table.columns.map((c, j) => (
                  <td key={c.name} className={isNumeric(c.type) ? "sv-num" : undefined}>
                    {cell(locale, row[j], c) || <span className="sv-none">{t("value.none")}</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {table.row_count > shown.length && (
        <p className="sv-small sv-tile-note">
          {t("table.shown", { shown: shown.length, total: whole(locale, table.row_count) })}
        </p>
      )}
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

/**
 * Whether the figure is checked, and how old it is. It is on every tile, whatever it says. With `quiet`, a page
 * that says it once for all its tiles leaves it out where everything passed.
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

const PROBLEM = { failed: "tile.failed", hidden: "tile.hidden", deleted: "tile.deleted" } as const;

/** The stretch of time the figure is of. A year still running is named by the months it holds. */
const datesOf = (locale: Locale, tile: TileData): string | null | undefined =>
  tile.in_period || tile.grain === "year"
    ? tile.from && tile.to && spanText(locale, tile.from, tile.to)
    : tile.mark && periodText(locale, tile.mark, tile.grain);

/** What the tile shows: its figure, its chart, or why there is none. */
export function TileBody({ tile, large = 0, said, plain, href }: { tile: TileData; large?: number; said?: string | null; plain?: boolean; href?: string | null }) {
  const { locale, t } = useCopy();
  const { form, problem } = tile;
  const name = tile.title;
  const brief = useNarrow() ? PLAIN_NARROW : PLAIN_WIDE;
  const most = large ? BARS_LARGE : plain ? brief : null;
  // Another number of rows was just chosen: what is here of them shows at once.
  const asked = tile.rows && !tile.bar_ends ? (tile.bars ?? []).slice(0, tile.rows) : (tile.bars ?? []);
  const { items: bars, ends } = few(asked, most, tile.bar_order, tile.bar_ends);
  // Asked before anything returns: a tile that goes empty with the period is still the same tile.
  const left = useLeftOut({ names: tile.bar_count ?? null, shown: bars.length, order: tile.bar_order ?? "desc", ends });
  if (form === "text") return <p className="sv-tile-text">{tile.text}</p>;
  if (problem === "empty") return <p className="sv-cap">{t(tile.in_period ? "tile.empty" : "tile.empty_always")}</p>;
  if (problem)
    return (
      <p className="sv-line sv-message">
        <Mark tone={problem === "hidden" ? "wait" : "fail"} />
        <span>{t(PROBLEM[problem])}</span>
      </p>
    );
  if (tile.source === "sql") return <SqlBody tile={tile} large={large} />;

  const at = datesOf(locale, tile);
  const figure = tile.value === null || tile.value === undefined ? null : figureOf(locale, tile.value, tile.of);
  const has = figure !== null;
  const beside = has ? besideFigure(locale, tile.of, valueText(locale, tile.value!, tile.unit), tile.share) : "";
  const text = large ? 20 * large : 12.5;
  const marked = tile.mark && tile.in_period && tile.from && tile.to ? { start: tile.from.slice(0, 10), end: tile.to.slice(0, 10) } : null;
  // Another form was just chosen, and its numbers are on their way.
  const picture = tile.picture && (tile.picture.form === form || PICTURED[tile.picture.form]?.includes(form)) ? tile.picture : null;
  const drawn = picture?.form === "bars" ? few(picture.rows, most, picture.order, picture.ends) : null;
  const own = ofOne(tile.look, tile.metric);
  const height = large ? 120 * large : plain ? 130 : 200;
  return (
    <>
      {has && (
        <p className="sv-tile-figure">
          {valueText(locale, figure.value, tile.unit)}
          {(figure.said || (at && at !== said)) && <small>{[figure.said, at !== said && at].filter(Boolean).join(", ")}</small>}
        </p>
      )}
      {beside && <p className="sv-tile-change">{beside}</p>}
      {has && tile.change && <p className="sv-tile-change">{changeText(locale, t, tile.change, tile)}</p>}
      {has && form !== "table" && !!tile.also?.length && (
        <p className="sv-tile-change">
          {tile.also.map((a) => t("figure.also_alone", { label: a.label, value: valueText(locale, a.value, a.unit) })).join(" ")}
        </p>
      )}
      <TileCaveat text={tile.caveat} href={href} />
      {picture && picture.form !== form && (
        <p className="sv-tile-apart">
          {form === "pie" ? t("tile.no_pie") : t("tile.other_form", { asked: t(`form.${form}` as StringId), drawn: t(`form.${picture.form}` as StringId) })}
        </p>
      )}
      {picture && (
        <Picture
          picture={drawn ? { ...picture, rows: drawn.items, shown: drawn.items.length, ends: drawn.ends } : picture}
          name={name}
          look={tile.look}
          marked={picture.split ? null : marked}
          height={height}
          fill={picture.form !== "bars"}
          text={text}
        />
      )}
      {!picture && (form === "line" || form === "column") && !!tile.points?.length && (
        <TimeChart
          points={tile.points}
          form={form === "line" ? "line" : "columns"}
          grain={tile.grain}
          unit={tile.unit}
          marked={marked}
          name={name}
          config={own}
          locale={locale}
          height={height}
          fill
          text={text}
        />
      )}
      {!picture && form === "bars" && bars.length > 0 && (
        <Bars
          rows={bars}
          // Eight times "dager" says no more than once in the figure above.
          unit={tile.unit === "%" ? "%" : null}
          name={name}
          color={Array.isArray(own?.palette) ? own.palette[0] : undefined}
          colors={tile.look?.seriesColors}
          lines={tile.look?.referenceLines}
          textSize={tile.look?.textSize}
          locale={locale}
          note={left}
        />
      )}
      {form === "table" && tile.table && (
        <SmallTable table={tile.table} label={name} most={large ? ROWS_LARGE : plain ? brief : null} />
      )}
      {tile.left_out && <p className="sv-tile-note">{tile.left_out}</p>}
      {tile.covers && <p className="sv-tile-note">{tile.covers}</p>}
      {tile.unfinished && !tile.covers && !["figure", "bars", "pie"].includes(form) && <p className="sv-tile-note">{unfinishedText(locale, tile.unfinished, tile.grain)}</p>}
    </>
  );
}

function SqlBody({ tile, large }: { tile: TileData; large: number }) {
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
  if (tile.form === "chart" && rows.length)
    return (
      <SavedChart
        type={tile.chart_type || "bar"}
        columns={columns}
        rows={rows}
        config={config}
        name={tile.title}
        locale={locale}
        height={large ? 220 * large : 240}
        fill
        text={large ? 20 * large : 12.5}
        print={680}
      />
    );
  return (
    <SmallTable
      label={tile.title}
      most={large ? ROWS_LARGE : null}
      table={{
        columns: result.columns.map((name, i) => ({ name, type: result.column_types?.[i], label: names[name] })),
        rows: result.rows,
        row_count: result.rows.length,
        truncated: result.truncated,
      }}
    />
  );
}

/** Says so when the period above does not decide what this tile shows. */
export function PeriodNote({ tile }: { tile: TileData }) {
  const { locale, t } = useCopy();
  if (tile.in_period || tile.form === "text" || (tile.problem && tile.problem !== "empty")) return null;
  const at = !tile.problem && datesOf(locale, tile);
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
  children?: ReactNode;
}

/** One tile as it is read. The title is the link; a click anywhere on the tile that is not on a control follows it too. */
export default function Tile({ tile, large, said, href, plain, children }: Props) {
  return (
    <article className={`sv-tile${href ? " sv-tile-open" : ""}`} onClick={openTile(href)}>
      <h2>{href ? <Link href={href}>{tile.title}</Link> : tile.title}</h2>
      {children}
      {!plain && <PeriodNote tile={tile} />}
      <div className="sv-tile-body">
        <TileBody tile={tile} large={large} said={said} plain={plain} href={href} />
      </div>
      <div className="sv-tile-foot">
        {plain && <PeriodNote tile={tile} />}
        <TrustLine tile={tile} quiet={plain} />
      </div>
    </article>
  );
}
