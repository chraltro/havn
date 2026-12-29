import { Fragment, useMemo, useState, type ReactNode } from "react";
import { useCopy } from "../context";
import { cell, decimals, isNumeric, whole } from "../format";
import { found, grouping, groups, pressed, sorted, totalOf, type Order } from "../rowsOf";
import { columnLabel, type StringId } from "../strings";
import type { Chart, Table } from "../types";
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
  /** How many the question named from each end: those are shown first, and the rest on request. */
  asked?: Pick<Chart, "top" | "bottom"> | null;
  /** Loads the rows after those in `table`, when there are more of them. */
  onMore?: () => Promise<void>;
  /** Loads all of them, or as many as a page can hold: an order or a sum of some is wrong. */
  onAll?: () => Promise<void>;
  /** On paper and in a preview: no sorting and no filter. */
  still?: boolean;
  /** Every row that is here goes on paper, however many the screen shows. */
  printed?: boolean;
  /** Amounts with every decimal: the rows a number is made of, and a source as it is. */
  inFull?: boolean;
  /** A last column of the page's own: what is written beside each line. */
  beside?: { label: string; cell: (row: number) => ReactNode };
}

/** What `asked` leaves of `total` rows, from the start and from the end; null when that is all of them. */
function endsOf(asked: Props["asked"], total: number, own?: [number, number]): [number, number] | null {
  const [first, last] = own ?? [asked?.top ?? asked?.bottom ?? 0, asked?.bottom ?? 0];
  return first + last > 0 && first + last < total ? [first, last] : null;
}

export default function DataTable({ table, label, hiddenWords = "table.hidden", openColumn, canOpen, onOpen, asked, onMore, onAll, still = false, printed = false, inFull = false, beside }: Props) {
  const { locale, t, why } = useCopy();
  const [limit, setLimit] = useState(PAGE);
  const [all, setAll] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [order, setOrder] = useState<Order>(null);
  const [words, setWords] = useState("");
  const [by, setBy] = useState<number | null>(null);
  const { columns, row_count: total, truncated } = table;
  const places = useMemo(() => columns.map((c, j) => decimals(table.rows.map((r) => r[j]), c.type, !inFull)), [table, columns, inFull]);
  const rows = useMemo(() => sorted(locale, table, found(locale, table, table.rows, places, words), order), [locale, table, places, words, order]);
  const held = table.rows.length;
  if (!held) return <p>{t("table.empty")}</p>;
  const own = !order && !words.trim();
  const pair = endsOf(asked, rows.length, table.ends);
  const ends = all || !own ? null : table.at ? table.at.map((i) => rows[i]) : pair && [...rows.slice(0, pair[0]), ...(pair[1] ? rows.slice(-pair[1]) : [])];
  const parts = groups(table, rows, by);
  const shown = parts ? parts.flatMap((g) => g.rows) : (ends ?? rows.slice(0, limit));
  // Nobody can press "show all" on paper.
  const onPaper = (printed || (ends && still)) && shown.length < rows.length ? new Set(shown) : null;
  // The number a narrow screen keeps in view while the rest scrolls. A table that opens nothing has no such number.
  const kept = columns.findIndex((c) => c.name === openColumn);
  const long = columns.map((c, j) => !isNumeric(c.type) && shown.some((r) => typeof r[j] === "string" && r[j].length > SENTENCE && r[j].includes(" ")));
  const classOf = (type: string | undefined, i: number) =>
    isNumeric(type) ? (i === kept ? "sv-num sv-kept" : "sv-num") : long[i] ? "sv-words" : undefined;
  const complete = held >= total && !truncated;
  const more = Math.min(PAGE, (onMore && own ? total : rows.length) - shown.length);
  const sums = complete && rows.length > 1 && columns.some((c) => c.adds);
  const divided = !still && sums ? grouping(table) : [];
  // What every row says is said once, over the table.
  const alike = inFull || !complete || held < ALIKE ? [] : columns.flatMap((c, j) => (!c.hidden && !isNumeric(c.type) && table.rows[0][j] !== null && table.rows.every((r) => r[j] === table.rows[0][j]) ? [j] : []));
  const same = columns.length - alike.length > 1 ? alike : [];
  const named = columns.findIndex((c, j) => !c.adds && !same.includes(j));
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
  return (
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
      {same.length > 0 && (
        <p className="sv-small">{t("table.same", { what: same.map((j) => `${columnLabel(locale, columns[j].name, columns[j].label)}: ${cell(locale, table.rows[0][j], columns[j], 0)}`).join(", ") })}</p>
      )}
      <TableScroll label={label} columns={columns.length - same.length + (beside ? 1 : 0)} tall={!still && shown.length > (inFull ? SIGHT : PAGE)}>
        <table className="sv-table">
          <thead>
            <tr>
              {columns.map((c, j) => !same.includes(j) && (
                <th key={c.name} scope="col" className={classOf(c.type, j)} aria-sort={order?.at === j ? (order.down ? "descending" : "ascending") : undefined}>
                  {still || held < 2 ? (
                    columnLabel(locale, c.name, c.label)
                  ) : (
                    <button type="button" className="sv-sort" disabled={loading} onClick={() => change(() => setOrder(pressed(table, order, j)))}>
                      {columnLabel(locale, c.name, c.label)}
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
              return (
                <Fragment key={i}>
                <tr className={onPaper && !onPaper.has(row) ? "sv-printonly" : undefined}>
                  {columns.map((c, j) => {
                    if (same.includes(j)) return null;
                    const text = cell(locale, row[j], c, places[j]);
                    return (
                      <td key={c.name} className={classOf(c.type, j)}>
                        {text === "" && (row[j] === null || row[j] === undefined) ? (
                          // A name that is missing is said, and else what is empty is empty.
                          <span className={j === named ? "sv-none" : "sv-sr"}>{t("value.none")}</span>
                        ) : onOpen && canOpen?.(row, c.name) ? (
                          <button
                            type="button"
                            className="sv-cell"
                            aria-label={t("table.open", { value: text })}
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
                {group && (
                  <tr className="sv-subtotal">
                    {columns.map((c, j) => !same.includes(j) && (
                      <td key={c.name} className={classOf(c.type, j)}>
                        {c.adds ? cell(locale, totalOf(group.rows, j), c, places[j]) : j === named && t("table.sum_in", { group: cell(locale, group.rows[0][by!], columns[by!], 0) || t("value.none") })}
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
                    {c.adds
                      ? cell(locale, totalOf(rows, j), c, places[j])
                      : j === named && (shown.length < rows.length ? t("table.sum_of", { count: whole(locale, rows.length) }) : t("table.sum"))}
                  </td>
                ))}
                {beside && <td />}
              </tr>
            </tfoot>
          )}
        </table>
      </TableScroll>
      {ends && !parts && (
        <div className={still ? "sv-table-foot sv-noprint" : "sv-table-foot"}>
          <span>{t("table.shown", { shown: whole(locale, shown.length), total: whole(locale, total) })}</span>
          <button type="button" className="sv-btn sv-btn-secondary sv-btn-row" onClick={() => {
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
        <div className="sv-table-foot">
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
