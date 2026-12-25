import { useState } from "react";
import { useCopy } from "../context";
import { cell, decimals, isNumeric, whole } from "../format";
import { columnLabel, type StringId } from "../strings";
import type { Table } from "../types";

const PAGE = 50;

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
}

export default function DataTable({ table, label, hiddenWords = "table.hidden", openColumn, canOpen, onOpen }: Props) {
  const { locale, t } = useCopy();
  const [limit, setLimit] = useState(PAGE);
  const { columns, rows, row_count: total, truncated } = table;
  if (!rows.length) return <p>{t("table.empty")}</p>;
  const shown = rows.slice(0, limit);
  const places = columns.map((c, j) => decimals(rows.map((r) => r[j]), c.type));
  // The number a narrow screen keeps in view while the rest scrolls.
  const kept = columns.findIndex((c) => c.name === openColumn);
  const numberClass = (type: string | undefined, i: number) =>
    isNumeric(type) ? (i === (kept < 0 ? columns.length - 1 : kept) ? "sv-num sv-kept" : "sv-num") : undefined;
  const more = Math.min(PAGE, rows.length - shown.length);
  return (
    <>
      <div className="sv-table-scroll" role="region" aria-label={label} tabIndex={0}>
        <table className="sv-table">
          <thead>
            <tr>
              {columns.map((c, j) => (
                <th key={c.name} scope="col" className={numberClass(c.type, j)}>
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
                      <td key={c.name} className={numberClass(c.type, j)}>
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
      {(more > 0 || truncated || rows.length < total) && (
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
