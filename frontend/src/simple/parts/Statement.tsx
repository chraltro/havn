import { useState } from "react";
import { useCopy } from "../context";
import { cell, isNumeric, numbered, whole, withUnit } from "../format";
import type { Drill } from "../types";

const FIRST = 10;
const WHO = [/customer|kunde/i, /supplier|leverand/i, /employee|ansatt/i, /account_name|description|text|tekst/i, /name|navn/i, /product|vare/i];
const isDate = (type?: string) => /^(DATE|TIMESTAMP)/i.test(type ?? "");

/** The columns a row is told by: who, when, which one and how much. Null where the rows have no amount or nothing to know them by. */
export function told(table: Drill): { who: number; day: number; mark: number; sum: number } | null {
  const at = table.columns;
  const sum = at.findIndex((c) => c.adds);
  if (sum < 0) return null;
  const day = at.findIndex((c) => isDate(c.type));
  const words = at.map((c, i) => (i === sum || c.hidden || isDate(c.type) || isNumeric(c.type) || table.rows.every((r) => r[i] === null || r[i] === "") ? -1 : i)).filter((i) => i >= 0);
  const mark = words.find((i) => /number|nummer|_no$|_id$/i.test(at[i].name)) ?? -1;
  const who = WHO.map((w) => words.find((i) => i !== mark && w.test(at[i].name))).find((i) => i !== undefined) ?? words.find((i) => i !== mark) ?? mark;
  return who < 0 && day < 0 ? null : { who, day, mark: mark === who ? -1 : mark, sum };
}

/** The rows as a bank shows them on a phone: who, the date under it, and the amount at the right. */
export default function Statement({ table, places, onMore }: { table: Drill; places?: number; onMore?: () => Promise<void> }) {
  const { locale, t } = useCopy();
  const [most, setMost] = useState(FIRST);
  const [busy, setBusy] = useState(false);
  const by = told(table);
  if (!by) return null;
  const say = (row: unknown[], i: number) => (i < 0 ? "" : cell(locale, row[i], table.columns[i]));
  const more = async () => {
    if (most + 2 * FIRST > table.rows.length && onMore) {
      setBusy(true);
      await onMore().catch(() => null);
      setBusy(false);
    }
    setMost(most + 2 * FIRST);
  };
  return (
    <>
      <ul className="sv-statement">
        {table.rows.slice(0, most).map((row, n) => {
          const [name, ...under] = [by.who < 0 ? "" : numbered(locale, say(row, by.who), table.columns[by.who]), say(row, by.day), by.mark < 0 ? "" : numbered(locale, say(row, by.mark), table.columns[by.mark])].filter(Boolean);
          return (
            <li key={n}>
              <span>
                {name}
                {under.length > 0 && <span className="sv-small sv-below">{under.join(", ")}</span>}
              </span>
              <span className="sv-amount">{withUnit(locale, cell(locale, row[by.sum], table.columns[by.sum], places), table.columns[by.sum].unit)}</span>
            </li>
          );
        })}
      </ul>
      {most < Math.max(table.rows.length, onMore ? table.row_count : 0) && (
        <button type="button" className="sv-textlink sv-small" disabled={busy} onClick={more}>
          {t("table.more", { count: whole(locale, Math.min(2 * FIRST, (table.row_count || table.rows.length) - most)) })}
        </button>
      )}
    </>
  );
}
