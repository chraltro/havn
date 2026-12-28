import { useEffect, useRef, useState, type RefObject } from "react";
import { useCopy } from "../context";
import { cell, decimals, isNumeric, whole } from "../format";
import { columnLabel, type StringId } from "../strings";
import type { Chart, Table } from "../types";

const PAGE = 50;
/** From this many letters a value is a sentence: it breaks over lines rather than push the table off the screen. */
const SENTENCE = 32;

interface Props {
  table: Table;
  /** What the table is, for a reader who cannot see the heading above it. */
  label: string;
  /** Why a hidden column is hidden: from this reader, or from the language model. */
  hiddenWords?: StringId;
  /** The column whose numbers open the rows behind them. */
  openColumn?: string | null;
  canOpen?: (row: any[]) => boolean;
  onOpen?: (row: any[]) => void;
  /** How many the question named from each end: those are shown first, and the rest on request. */
  asked?: Pick<Chart, "top" | "bottom"> | null;
}

/** What `asked` leaves of `total` rows, from the start and from the end; null when that is all of them. */
function endsOf(asked: Props["asked"], total: number): [number, number] | null {
  const [first, last] = [asked?.top ?? asked?.bottom ?? 0, asked?.bottom ?? 0];
  return first + last > 0 && first + last < total ? [first, last] : null;
}

/** Whether the table goes on past the right edge, which a phone shows no other sign of. */
function useWider(): [RefObject<HTMLDivElement | null>, boolean] {
  const at = useRef<HTMLDivElement>(null);
  const [wider, setWider] = useState(false);
  useEffect(() => {
    const el = at.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const look = () => setWider(el.scrollWidth > el.clientWidth + 1);
    const seen = new ResizeObserver(look);
    seen.observe(el);
    look();
    return () => seen.disconnect();
  }, []);
  return [at, wider];
}

export default function DataTable({ table, label, hiddenWords = "table.hidden", openColumn, canOpen, onOpen, asked }: Props) {
  const { locale, t } = useCopy();
  const [limit, setLimit] = useState(PAGE);
  const [all, setAll] = useState(false);
  const [scroll, wider] = useWider();
  const { columns, rows, row_count: total, truncated } = table;
  if (!rows.length) return <p>{t("table.empty")}</p>;
  const ends = all ? null : endsOf(asked, rows.length);
  const shown = ends ? [...rows.slice(0, ends[0]), ...(ends[1] ? rows.slice(-ends[1]) : [])] : rows.slice(0, limit);
  const places = columns.map((c, j) => decimals(rows.map((r) => r[j]), c.type));
  // The number a narrow screen keeps in view while the rest scrolls. A table that opens nothing has no such number.
  const kept = columns.findIndex((c) => c.name === openColumn);
  const words = columns.map((c, j) => !isNumeric(c.type) && shown.some((r) => typeof r[j] === "string" && r[j].length > SENTENCE && r[j].includes(" ")));
  const classOf = (type: string | undefined, i: number) =>
    isNumeric(type) ? (i === kept ? "sv-num sv-kept" : "sv-num") : words[i] ? "sv-words" : undefined;
  const more = Math.min(PAGE, rows.length - shown.length);
  return (
    <>
      {wider && <p className="sv-small sv-wider">{t("table.wider", { count: columns.length })}</p>}
      <div ref={scroll} className="sv-table-scroll" role="region" aria-label={label} tabIndex={0}>
        <table className="sv-table">
          <thead>
            <tr>
              {columns.map((c, j) => (
                <th key={c.name} scope="col" className={classOf(c.type, j)}>
                  {columnLabel(locale, c.name, c.label)}
                  {c.hidden && <span className="sv-th-note">{t(hiddenWords)}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => {
              const opens = onOpen && canOpen?.(row);
              return (
                <tr key={i}>
                  {columns.map((c, j) => {
                    const text = cell(locale, row[j], c, places[j]);
                    return (
                      <td key={c.name} className={classOf(c.type, j)}>
                        {text === "" && (row[j] === null || row[j] === undefined) ? (
                          <span className="sv-none">{t("value.none")}</span>
                        ) : opens && c.name === openColumn ? (
                          <button
                            type="button"
                            className="sv-cell"
                            aria-label={t("table.open", { value: text })}
                            onClick={() => onOpen(row)}
                          >
                            {text}
                          </button>
                        ) : (
                          text
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {ends && (
        <div className="sv-table-foot">
          <span>{t("table.shown", { shown: whole(locale, shown.length), total: whole(locale, total) })}</span>
          <button type="button" className="sv-btn sv-btn-secondary sv-btn-row" onClick={() => setAll(true)}>
            {t("table.all", { total: whole(locale, rows.length) })}
          </button>
        </div>
      )}
      {!ends && (more > 0 || truncated || rows.length < total) && (
        <div className="sv-table-foot">
          <span>{t("table.shown", { shown: whole(locale, shown.length), total: whole(locale, total) })}</span>
          {more > 0 ? (
            <button type="button" className="sv-btn sv-btn-secondary sv-btn-row" onClick={() => setLimit(limit + PAGE)}>
              {t("table.more", { count: more })}
            </button>
          ) : (
            truncated && <span>{t("table.truncated", { total: whole(locale, rows.length) })}</span>
          )}
        </div>
      )}
    </>
  );
}
