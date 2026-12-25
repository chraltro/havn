import type { MouseEvent, ReactNode } from "react";
import Bars from "../../charts/Bars";
import Kpi from "../../charts/Kpi";
import SavedChart from "../../charts/SavedChart";
import TimeChart from "../../charts/TimeChart";
import { number, periodText, spanText, TAG, valueText } from "../../charts/format";
import { useCopy } from "../context";
import type { Tile as TileData, TileChange } from "../dashboards";
import { cell, isNumeric, when, whole } from "../format";
import { navigate } from "../route";
import { columnLabel } from "../strings";
import { checksLine } from "../summary";
import type { Locale, Table } from "../types";
import Link from "./Link";
import Mark from "./Mark";

/** A table tile is a glance; the answer's own page has the rest. */
const ROWS = 8;
const ROWS_LARGE = 5;
const BARS = 6;
const BARS_LARGE = 4;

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

function lastMonth(locale: Locale, end: string): string {
  const d = new Date(Date.parse(`${end.slice(0, 10)}T00:00:00Z`) - 86_400_000);
  return new Intl.DateTimeFormat(TAG[locale], { month: "long", timeZone: "UTC" }).format(d);
}

function SmallTable({ table, label, large }: { table: Table; label: string; large?: number }) {
  const { locale, t } = useCopy();
  if (!table.rows.length) return <p className="sv-small">{t("table.empty")}</p>;
  const most = large ? ROWS_LARGE : ROWS;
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
            {table.rows.slice(0, most).map((row, i) => (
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
      {table.row_count > most && (
        <p className="sv-small sv-tile-note">
          {t("table.shown", { shown: most, total: whole(locale, table.row_count) })}
        </p>
      )}
    </>
  );
}

/** Whether the figure is checked, and how old it is. It is on every tile, whatever it says. */
export function TrustLine({ tile }: { tile: TileData }) {
  const { locale, t } = useCopy();
  if (tile.form === "text") return null;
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
        <Mark tone={line.tone} />
        <span>{line.text}</span>
      </p>
      <p className={refresh.failed && !refresh.running ? "sv-line sv-tile-bad" : "sv-tile-age"}>
        {refresh.failed && !refresh.running && <Mark tone="fail" />}
        <span>
          {refresh.running ? `${t("tile.refreshing")} ` : refresh.failed ? `${t("tile.refresh_failed")} ` : ""}
          {t("tile.updated", { when: when(locale, updated_at) })}
        </span>
      </p>
    </div>
  );
}

const PROBLEM = { failed: "tile.failed", hidden: "tile.hidden", deleted: "tile.deleted" } as const;

/** What the tile shows: its figure, its chart, or why there is none. */
export function TileBody({ tile, large = 0, said }: { tile: TileData; large?: number; said?: string | null }) {
  const { locale, t } = useCopy();
  const { form, problem } = tile;
  const name = tile.title;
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

  const at = tile.in_period
    ? tile.from && tile.to && spanText(locale, tile.from, tile.to)
    : tile.mark && periodText(locale, tile.mark, tile.grain);
  const has = tile.value !== null && tile.value !== undefined;
  const text = large ? 20 * large : 12.5;
  const bars = (tile.bars ?? []).slice(0, large ? BARS_LARGE : BARS);
  return (
    <>
      {has && (
        <p className="sv-tile-figure">
          {valueText(locale, tile.value!, tile.unit)}
          {at && at !== said && <small>{at}</small>}
        </p>
      )}
      {has && tile.change && <p className="sv-tile-change">{changeText(locale, t, tile.change, tile)}</p>}
      {(form === "line" || form === "column") && !!tile.points?.length && (
        <TimeChart
          points={tile.points}
          form={form === "line" ? "line" : "columns"}
          grain={tile.grain}
          unit={tile.unit}
          marked={tile.mark && tile.in_period && tile.from && tile.to ? { start: tile.from.slice(0, 10), end: tile.to.slice(0, 10) } : null}
          name={name}
          locale={locale}
          height={large ? 120 * large : 200}
          fill
          text={text}
        />
      )}
      {form === "bars" && bars.length > 0 && (
        <Bars
          rows={bars}
          // Eight times "dager" says no more than once in the figure above.
          unit={tile.unit === "%" ? "%" : null}
          name={name}
          locale={locale}
          note={
            (tile.bar_count ?? 0) > bars.length
              ? t("tile.top", { shown: bars.length, total: whole(locale, tile.bar_count!) })
              : undefined
          }
        />
      )}
      {form === "table" && tile.table && <SmallTable table={tile.table} label={name} large={large} />}
    </>
  );
}

function SqlBody({ tile, large }: { tile: TileData; large: number }) {
  const { locale } = useCopy();
  const { result } = tile;
  if (!result) return null;
  const { columns, rows } = result;
  if (tile.form === "figure") {
    // Alone, the number stands the way every other figure here does.
    if (columns.length === 1 && !Object.keys(tile.config ?? {}).length && typeof rows[0]?.[0] === "number")
      return <p className="sv-tile-figure">{valueText(locale, rows[0][0])}</p>;
    return <Kpi columns={columns} rows={rows} config={tile.config} locale={locale} />;
  }
  if (tile.form === "chart" && rows.length)
    return (
      <SavedChart
        type={tile.chart_type || "bar"}
        columns={columns}
        rows={rows}
        config={tile.config}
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
      large={large}
      table={{
        columns: result.columns.map((name, i) => ({ name, type: result.column_types?.[i] })),
        rows: result.rows,
        row_count: result.rows.length,
        truncated: result.truncated,
      }}
    />
  );
}

/** Says so when the period above does not decide what this tile shows. */
export function PeriodNote({ tile }: { tile: TileData }) {
  const { t } = useCopy();
  if (tile.in_period || tile.form === "text" || (tile.problem && tile.problem !== "empty")) return null;
  return <p className="sv-tile-note">{t(tile.timed || tile.source === "sql" ? "period.not_affected" : "period.no_time")}</p>;
}

interface Props {
  tile: TileData;
  /** On a big screen: how many pixels one of a 1080 line page is. */
  large?: number;
  /** The period the page has in its heading already. */
  said?: string | null;
  /** Where a click leads; nowhere without it. */
  href?: string | null;
  /** The front page leaves out what only means something beside a period control. */
  plain?: boolean;
  children?: ReactNode;
}

/** One tile as it is read. The title is the link; a click anywhere on the tile that is not on a control follows it too. */
export default function Tile({ tile, large, said, href, plain, children }: Props) {
  const open = (e: MouseEvent<HTMLElement>) => {
    if (!href || e.defaultPrevented || e.metaKey || e.ctrlKey) return;
    if ((e.target as HTMLElement).closest("a, button, input, select, .sv-table-scroll")) return;
    if (window.getSelection?.()?.toString()) return;
    navigate(href);
    window.scrollTo?.(0, 0);
  };
  return (
    <article className={`sv-tile${href ? " sv-tile-open" : ""}`} onClick={open}>
      <h2>{href ? <Link href={href}>{tile.title}</Link> : tile.title}</h2>
      {children}
      <div className="sv-tile-body">
        <TileBody tile={tile} large={large} said={said} />
      </div>
      <div className="sv-tile-foot">
        {!plain && <PeriodNote tile={tile} />}
        <TrustLine tile={tile} />
      </div>
    </article>
  );
}
