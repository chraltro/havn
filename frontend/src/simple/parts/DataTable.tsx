import { Fragment, useMemo, useState, type ReactNode } from "react";
import { useCopy } from "../context";
import { cell, decimals, headingOf, isNumeric, isTime, whole } from "../format";
import { found, grouping, groups, pressed, sorted, sumsOf, totalOf, type Order } from "../rowsOf";
import { roundsApart } from "../roundingNote";
import { columnLabel, noName, type StringId } from "../strings";
import type { ChartConfig } from "../../charts/types";
import { usePrinting } from "../../charts/usePrinting";
import type { Chart, Locale, Table } from "../types";
import { cellSize, cellWriter } from "../../charts/cellFormat";
import { dateWriter } from "../../charts/columns";
import { displayNames, type SavedConfig } from "../../charts/SavedChart";
import { numbers } from "../../charts/style";
import { grainOfName, plainName } from "../../plainName";
import { periodText } from "../../charts/format";
import { counted } from "../../table/cellSum";
import { withoutText } from "../../table/differences";
import { isCode } from "../../table/totals";
import Disclosure from "./Disclosure";
import TableScroll from "./TableScroll";

const PAGE = 50;
/** From this many of the rows behind a number the headings scroll out of sight. */
const SIGHT = 12;
/** Fewer rows than this are read through at a glance. */
const SEARCHED = 30;
/** From this many rows a column that says the same on all of them only takes room. */
const ALIKE = 4;
/** From this many letters a value is a sentence: it breaks over lines rather than push the table off the screen. */
const SENTENCE = 32;

interface Props {
  table: Table;
  /** What the table is, for a reader who cannot see the heading above it. */
  label: string;
  /** Why a hidden column is hidden: from this reader, or from the language model. */
  hiddenWords?: StringId;
  /** The column a narrow screen keeps in view: the table's first number that opens the rows behind it. */
  openColumn?: string | null;
  /** Whether the number in the column named opens the rows behind it. */
  canOpen?: (row: any[], column: string) => boolean;
  onOpen?: (row: any[], column: string) => void;
  /** What a press on a value does, for a reader who cannot see it. */
  opensWords?: StringId;
  /** How many the question named from each end: those are shown first, and the rest on request. */
  asked?: Pick<Chart, "top" | "bottom"> | null;
  /** Loads the rows after those in `table`, when there are more of them. */
  onMore?: () => Promise<void>;
  /** Loads all of them, or as many as a page can hold: an order or a sum of some is wrong. */
  onAll?: () => Promise<void>;
  /** On paper and in a preview: no sorting and no filter. */
  still?: boolean;
  /** With `still`: the headings put the rows in another order on the screen, and the paper keeps the one they have. */
  sortable?: boolean;
  /** Every row that is here goes on paper, however many the screen shows. False for only those on the screen. */
  printed?: boolean;
  /** Amounts with every decimal: the rows a number is made of, and a source as it is. */
  inFull?: boolean;
  /** What searches and adds up stands behind one line, with the page's own `tools` beside it. */
  tools?: ReactNode;
  /** With `inFull`: amounts from a hundred up are whole all the same. */
  rounded?: boolean;
  /** How the page was asked to write its amounts. */
  amounts?: ChartConfig["amounts"];
  /** A last column of the page's own: what is written beside each line. */
  beside?: { label: string; cell: (row: number) => ReactNode; said?: (row: number) => boolean };
}

/** What `asked` leaves of `total` rows, from the start and from the end; null when that is all of them. */
function endsOf(asked: Props["asked"], total: number, own?: [number, number]): [number, number] | null {
  const [first, last] = own ?? [asked?.top ?? asked?.bottom ?? 0, asked?.bottom ?? 0];
  return first + last > 0 && first + last < total ? [first, last] : null;
}

/** From this many rows of nothing but zeros a line says how many there are, and paper is saved. */
const ZEROS = 3;

function zeros({ columns, rows }: Table): any[][] {
  const counted = columns.flatMap((c, j) => (isNumeric(c.type) && !isCode(c.name, rows.map((r) => r[j])) ? [j] : []));
  const none = counted.length ? rows.filter((r) => counted.every((j) => Number(r[j] ?? 0) === 0) && counted.some((j) => r[j] !== null)) : [];
  return none.length >= ZEROS && none.length < rows.length ? none : [];
}

/** The way each column is written where the numbers belong to a chart: the way the chart writes them. */
function writersOf(locale: Locale, { columns, rows, written }: Table): ((v: unknown) => string | null)[] | null {
  if (!written) return null;
  const { numberFormat, decimalPrecision, displayUnits, dateFormat, columnFormats, currency } = written;
  const asked = (!!numberFormat && numberFormat !== "auto") || decimalPrecision != null || !!displayUnits;
  const { value } = numbers(locale, written);
  const day = dateWriter(locale, dateFormat);
  return columns.map((c, j) => {
    const own = cellWriter(columnFormats?.[c.name], locale, currency);
    if (own) return own;
    const grain = /^(DATE|TIMESTAMP)/i.test(c.type ?? "") ? grainOfName(c.name) : null;
    if (day && /^(DATE|TIMESTAMP)/i.test(c.type ?? "")) return (v) => day(v as string);
    if (grain) return (v) => (v ? periodText(locale, String(v).slice(0, 10), grain) : null);
    const counts = asked && isNumeric(c.type) && !isCode(c.name, rows.map((r) => r[j]));
    return (v) => (counts && v !== null && v !== "" && Number.isFinite(Number(v)) ? value(Number(v)) : null);
  });
}

export default function DataTable({ table: given, label, hiddenWords = "table.hidden", openColumn, canOpen, onOpen, opensWords = "table.open", asked, onMore, onAll, still = false, sortable = !still, printed, inFull: every = false, rounded = false, amounts, tools, beside }: Props) {
  const { locale, t, why } = useCopy();
  const [limit, setLimit] = useState(PAGE);
  const [all, setAll] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setOrder] = useState<Order>(null);
  const printing = usePrinting();
  const order = still && printing ? null : chosen;
  const [words, setWords] = useState("");
  const [asGroups, setBy] = useState<number | null>();
  const [ore, setOre] = useState<boolean | null>(null);
  const inOre = ore ?? amounts === "ore";
  const inFull = every || inOre;
  const table = useMemo(() => {
    if (!given.written) return given;
    const names = displayNames(given.columns.map((c) => c.name), given.written as SavedConfig, locale);
    return { ...given, columns: given.columns.map((c, i) => ({ ...c, label: c.label ?? plainName(names[i]) })) };
  }, [given, locale]);
  const { columns, row_count: total, truncated } = table;
  const places = useMemo(() => columns.map((c, j) => decimals(table.rows.map((r) => r[j]), c, !inFull || rounded, inFull ? 100 : undefined)), [table, columns, inFull, rounded]);
  const hides = useMemo(() => !still && !every && !table.written && columns.some((c, j) => decimals(table.rows.map((r) => r[j]), c) > decimals(table.rows.map((r) => r[j]), c, true)), [table, columns, still, every]);
  const bare = useMemo(() => new Set(printed && !table.at && !table.ends ? zeros(table).filter((r) => !beside?.said?.(table.rows.indexOf(r))) : []), [printed, table, beside]);
  const ways = useMemo(() => writersOf(locale, table), [locale, table]);
  const say = (v: any, j: number) => ways?.[j](v) || cell(locale, v, columns[j], places[j]);
  const codes = useMemo(() => columns.map((c, j) => isCode(c.name, table.rows.map((r) => r[j]))), [columns, table]);
  const rows = useMemo(() => sorted(locale, table, found(locale, table, table.rows, places, words), order), [locale, table, places, words, order]);
  const held = table.rows.length;
  if (!held) return <p>{t("table.empty")}</p>;
  const own = !order && !words.trim();
  const pair = endsOf(asked, rows.length, table.ends);
  const ends = all || !own ? null : table.at ? table.at.map((i) => rows[i]) : pair && [...rows.slice(0, pair[0]), ...(pair[1] ? rows.slice(-pair[1]) : [])];
  const from = table.by && !(still && ends) ? columns.findIndex((c) => c.name === table.by && !c.hidden) : -1;
  const by = asGroups !== undefined ? asGroups : from >= 0 && held >= total && !truncated && grouping(table).includes(from) ? from : null;
  const parts = groups(table, rows, by);
  const shown = parts ? parts.flatMap((g) => g.rows) : (ends ?? rows.slice(0, limit));
  // Nobody can press "show all" on paper.
  const onPaper = (printed ?? (ends && still)) && shown.length < rows.length ? new Set(shown) : null;
  // The number a narrow screen keeps in view while the rest scrolls. A table that opens nothing has no such number.
  const kept = columns.findIndex((c) => c.name === openColumn);
  // The names stay in sight while the rest is dragged, and a number further in does too.
  const byName = !isNumeric(columns[0].type);
  const long = columns.map((c, j) => !isNumeric(c.type) && shown.some((r) => typeof r[j] === "string" && r[j].length > SENTENCE && r[j].includes(" ")));
  // A grade from 1 to 5 that the rows are split by is a name: it stands before the first number that is added up.
  const adding = columns.findIndex((c) => c.adds);
  const names = (j: number) => j < adding;
  const classOf = (type: string | undefined, i: number) =>
    isNumeric(type) && !(i === 0 && names(i)) ? (i === kept && (!byName || kept > 1) ? "sv-num sv-kept" : "sv-num") : long[i] ? "sv-words" : /^DATE/i.test(type ?? "") ? "sv-one-line" : undefined;
  const heading = (c: Table["columns"][number]) => headingOf(locale, c);
  const complete = held >= total && !truncated;
  const more = Math.min(PAGE, (onMore && own ? total : rows.length) - shown.length);
  // What somebody has worked out for all the rows holds also when only some of them are here.
  const worked = table.totals;
  const sums = worked ? worked.some((v) => v !== null) : complete && rows.length > 1 && columns.some((c) => c.adds);
  const divided = !still && complete && sums ? grouping(table) : [];
  // What every row says is said once, over the table.
  const alike = every || !complete || held < ALIKE ? [] : columns.flatMap((c, j) => (!c.hidden && !isNumeric(c.type) && table.rows[0][j] !== null && table.rows.every((r) => r[j] === table.rows[0][j]) ? [j] : []));
  const same = columns.length - alike.length > 1 ? alike : [];
  const named = columns.findIndex((c, j) => !c.adds && (worked?.[j] ?? null) === null && typeof c.total !== "number" && !same.includes(j));
  // What stands in the last line. A share of all the rows is none of the ones somebody has searched out.
  const last = !sums ? null : worked ? { totals: worked, without: table.without, parts: undefined } : sumsOf(table, rows, !words.trim());
  /** The sum of some of the rows. A row with no budget counts here too, as in the last line. */
  const sumIn = (some: any[][], j: number) => {
    const each = last?.parts?.[j];
    return each ? some.reduce((n, row) => n + (each[rows.indexOf(row)] ?? 0), 0) : totalOf(some, j);
  };
  const column = (name: string) => columns.findIndex((c) => c.name === name);
  const left = last && withoutText(last.without, locale, (c) => columnLabel(locale, c, columns[column(c)].label), (c, v) => say(v, column(c)));
  // Another order, or some of the rows, has no sums on the way down.
  const stops = own && sums && !parts && shown.length === rows.length ? (table.stops ?? []) : [];
  const stopAt = (after: number) => stops.find((s) => s.after === after)?.name;
  const adds = (j: number) => !!columns[j].adds && !(last && !worked && last.totals[j] === null);
  const apart = roundsApart(columns, rows, places, sums) || (!!parts && parts.some((g) => roundsApart(columns, g.rows, places, true)));
  /** Another order or some of the rows: of all there are, so the rest is loaded first. */
  const change = async (then: () => void) => {
    setError(null);
    if (onAll && held < total) {
      setLoading(true);
      try {
        await onAll();
      } catch (e) {
        return setError(why(e));
      } finally {
        setLoading(false);
      }
    }
    then();
    setLimit(PAGE);
  };
  const showMore = async () => {
    setError(null);
    if (onMore && held < total && limit + PAGE > held) {
      setLoading(true);
      try {
        await onMore();
      } catch (e) {
        setError(why(e));
        return;
      } finally {
        setLoading(false);
      }
    }
    setLimit(limit + PAGE);
  };
  const search = (
    <>
      {!still && total >= SEARCHED && (
        <input
          type="search"
          className="sv-table-find sv-noprint"
          aria-label={t("table.find")}
          placeholder={t("table.find")}
          value={words}
          maxLength={100}
          onChange={(e) => {
            const wanted = e.target.value;
            setWords(wanted);
            if (wanted.trim() && held < total) void change(() => {});
            else setLimit(PAGE);
          }}
        />
      )}
      {divided.length > 0 && (
        <select className="sv-table-by sv-noprint" aria-label={t("table.sums")} value={by ?? ""} onChange={(e) => setBy(e.target.value === "" ? null : Number(e.target.value))}>
          <option value="">{t("table.one_sum")}</option>
          {divided.map((j) => (
            <option key={j} value={j}>
              {t("table.sum_per", { name: columnLabel(locale, columns[j].name, columns[j].label).toLowerCase() })}
            </option>
          ))}
        </select>
      )}
      {tools}
    </>
  );
  return (
    <>
      {tools ? <Disclosure label={t("table.tools")}>{search}</Disclosure> : search}
      {same.length > 0 && (
        <p className="sv-small">{t("table.same", { what: same.map((j) => `${columnLabel(locale, columns[j].name, columns[j].label)}: ${cell(locale, table.rows[0][j], columns[j], 0)}`).join(", ") })}</p>
      )}
      <TableScroll label={label} columns={columns.length - same.length + (beside ? 1 : 0)} tall={!still && shown.length > (every ? SIGHT : PAGE)}>
        <table className={byName ? "sv-table sv-by-name" : "sv-table"}>
          <thead>
            <tr>
              {columns.map((c, j) => !same.includes(j) && (
                <th key={c.name} scope="col" className={classOf(c.type, j)} aria-sort={order?.at === j ? (order.down ? "descending" : "ascending") : undefined}>
                  {!sortable || held < 2 || (still && printing) ? (
                    heading(c)
                  ) : (
                    <button type="button" className="sv-sort" disabled={loading} onClick={() => change(() => setOrder(pressed(table, order, j)))}>
                      {heading(c)}
                      {order?.at === j && <span aria-hidden="true"> {order.down ? "\u2193" : "\u2191"}</span>}
                    </button>
                  )}
                  {c.hidden && <span className="sv-th-note">{t(hiddenWords)}</span>}
                </th>
              ))}
              {beside && (
                <th scope="col" className="sv-words">
                  {beside.label}
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {(onPaper ? rows : shown).map((row, i) => {
              const group = parts?.find((g) => g.rows[g.rows.length - 1] === row);
              const stop = i + 1 < rows.length ? stopAt(i + 1) : undefined;
              return (
                <Fragment key={i}>
                <tr className={bare.has(row) ? "sv-noprint" : onPaper && !onPaper.has(row) ? "sv-printonly" : undefined} aria-current={table.marked === row || undefined}>
                  {columns.map((c, j) => {
                    if (same.includes(j)) return null;
                    const text = say(row[j], j);
                    // Who presses a name wants the number beside it.
                    const byIt = !isNumeric(c.type) && c.name !== openColumn && !!onOpen && !!openColumn && canOpen?.(row, openColumn);
                    return (
                      <td
                        key={c.name}
                        data-opens={byIt ? "" : undefined}
                        onClick={byIt ? () => onOpen(row, openColumn) : undefined}
                        className={isNumeric(c.type) && Number(row[j]) < 0 && !stops.length && !isTime(c) ? `${classOf(c.type, j)} sv-minus` : classOf(c.type, j)}
                        {...counted(c.name, isNumeric(c.type), row[j], codes[j], table.written ? cellSize(table.written.columnFormats?.[c.name] ?? { format: table.written.numberFormat, units: table.written.displayUnits }) : 1)}
                      >
                        {text === "" && (row[j] === null || row[j] === undefined) ? (
                          // A name that is missing is said, and else what is empty is empty.
                          <span className={j === named || names(j) ? "sv-none" : "sv-sr"}>{(j === named || names(j)) && !isTime(c) ? noName(locale, c.name, c.label) : t("value.none")}</span>
                        ) : onOpen && canOpen?.(row, c.name) ? (
                          <button
                            type="button"
                            className="sv-cell"
                            aria-label={t(opensWords, { value: text })}
                            onClick={() => onOpen(row, c.name)}
                          >
                            {text}
                          </button>
                        ) : (
                          text
                        )}
                      </td>
                    );
                  })}
                  {beside && <td className="sv-words">{beside.cell(table.rows.indexOf(row))}</td>}
                </tr>
                {stop && (
                  <tr className="sv-subtotal">
                    {columns.map((c, j) => !same.includes(j) && (
                      <td key={c.name} className={adds(j) && sumIn(rows.slice(0, i + 1), j) < 0 ? `${classOf(c.type, j)} sv-minus` : classOf(c.type, j)}>
                        {adds(j) ? say(sumIn(rows.slice(0, i + 1), j), j) : j === named && stop}
                      </td>
                    ))}
                  </tr>
                )}
                {group && (
                  <tr className="sv-subtotal">
                    {columns.map((c, j) => !same.includes(j) && (
                      <td key={c.name} className={classOf(c.type, j)}>
                        {adds(j) ? say(sumIn(group.rows, j), j) : j === named && t("table.sum_in", { group: cell(locale, group.rows[0][by!], columns[by!], 0) || noName(locale, columns[by!].name, columns[by!].label) })}
                      </td>
                    ))}
                  </tr>
                )}
                </Fragment>
              );
            })}
          </tbody>
          {sums && (
            <tfoot>
              <tr>
                {columns.map((c, j) => !same.includes(j) && (
                  <td key={c.name} className={classOf(c.type, j)}>
                    {last!.totals[j] !== null
                      ? say(last!.totals[j], j)
                      : j === named && stopAt(rows.length) ? stopAt(rows.length) : j === named && (worked || (/^(DATE|TIMESTAMP)/i.test(c.type ?? "") && shown.length === rows.length) || rows.length < table.rows.length ? t("table.sum") : t("table.sum_of", { count: whole(locale, rows.length) }))}
                  </td>
                ))}
                {beside && <td />}
              </tr>
            </tfoot>
          )}
        </table>
      </TableScroll>
      {left && <p className="sv-small sv-hint">{left}</p>}
      {apart && <p className="sv-small sv-hint">{t("table.rounded")}</p>}
      {hides && (
        <label className="sv-check sv-small sv-noprint">
          <input type="checkbox" checked={inOre} onChange={(e) => setOre(e.target.checked)} /> {t("table.ore")}
        </label>
      )}
      {bare.size > 0 && <p className="sv-small sv-printonly">{t("report.zeros", { count: String(bare.size) })}</p>}
      {ends && !parts && (
        <div className={still && onPaper ? "sv-table-foot sv-noprint" : "sv-table-foot"}>
          <span>{t("table.shown", { shown: whole(locale, shown.length), total: whole(locale, total) })}</span>
          <button type="button" className="sv-btn sv-btn-secondary sv-btn-row sv-noprint" onClick={() => {
              setAll(true);
              setLimit(Math.max(PAGE, shown.length));
            }}
          >
            {t("table.all", { total: whole(locale, onMore ? total : rows.length) })}
          </button>
        </div>
      )}
      {!rows.length && <p className="sv-small">{t("table.none_found")}</p>}
      {!ends && !parts && rows.length > 0 && (more > 0 || truncated || shown.length < (own ? total : rows.length)) && (
        // On paper every row that is here is there already.
        <div className={printed && !truncated && held >= total ? "sv-table-foot sv-noprint" : "sv-table-foot"}>
          <span>{t("table.shown", { shown: whole(locale, shown.length), total: whole(locale, words.trim() ? rows.length : total) })}</span>
          {more > 0 ? (
            <button type="button" className="sv-btn sv-btn-secondary sv-btn-row" disabled={loading} onClick={showMore}>
              {t("table.more", { count: more })}
            </button>
          ) : (
            truncated && <span>{t("table.truncated", { total: whole(locale, held) })}</span>
          )}
          {error && <span role="alert">{error}</span>}
        </div>
      )}
    </>
  );
}
