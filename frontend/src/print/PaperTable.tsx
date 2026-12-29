import { useContext, useLayoutEffect, useRef, useState } from "react";
import { tr, type StringId } from "../simple/strings";
import { number, type Locale } from "../charts/format";
import { PaperCell, PaperContext, rowsIn, type WrittenTable } from "./onPaper";

/** More than this never stand in a card; the rest is not worth drawing to find out. */
const IN_A_CARD = 80;

/** How many lines stand under the last of the rows. */
export const under = (table: WrittenTable): number => (table.total ? 1 : 0) + (table.note ? 1 : 0);

interface Drawn {
  table: WrittenTable;
  rows: [number, number];
  /** Which columns, and how wide each is; all of them, as wide as they like, without it. */
  columns?: number[];
  widths?: number[];
  /** The total stands under the last of all the rows. */
  total?: boolean;
}

/** Some rows of a table, with its headings. */
export function Rows({ table, rows: [from, to], columns = table.head.map((_, i) => i), widths, total }: Drawn) {
  const num = (c: number) => (table.numeric[c] ? "hv-paper-num" : undefined);
  return (
    <table className="hv-paper-rows" style={{ ...(table.size && { fontSize: table.size }), ...(widths && { width: widths.reduce((a, b) => a + b, 0), tableLayout: "fixed" }) }}>
      {widths && <colgroup>{widths.map((w, i) => <col key={i} style={{ width: w }} />)}</colgroup>}
      <thead>
        <tr>{columns.map((c) => <th key={c} scope="col" className={num(c)} style={widths ? { ...table.headStyles?.[c], width: undefined, minWidth: undefined, maxWidth: undefined } : table.headStyles?.[c]}>{table.head[c]}</th>)}</tr>
      </thead>
      <tbody>
        {table.rows.slice(from, to).map((row, i) => (
          <tr key={from + i}>{columns.map((c) => <td key={c} className={num(c)} style={table.styles?.[from + i]?.[c]}>{row[c]}</td>)}</tr>
        ))}
        {total && table.total && (
          <tr className="hv-paper-total">{columns.map((c) => <td key={c} className={num(c)}>{table.total![c]}</td>)}</tr>
        )}
        {total && table.note && (
          <tr className="hv-paper-under"><td colSpan={columns.length}><div>{table.note}</div></td></tr>
        )}
      </tbody>
    </table>
  );
}

const say = (locale: Locale, id: string, values: Record<string, string | number>) => tr(locale, id as StringId, values);

/** A table in its card on paper: the rows and columns there is room for, and where the rest is. */
export default function PaperTable({ table, title }: { table: WrittenTable; title: string }) {
  const paper = useContext(PaperContext)!;
  const cell = useContext(PaperCell);
  const box = useRef<HTMLDivElement>(null);
  const [fits, setFits] = useState<{ size: string; table: WrittenTable; rows: number; columns: number } | null>(null);
  const measured = fits?.size === paper.size && fits.table === table ? fits : null;
  const { cut } = paper;
  useLayoutEffect(() => {
    if (measured || !box.current) return;
    const room = box.current;
    const [head, ...trs] = [...room.querySelectorAll("tr")];
    if (!room.clientHeight || !head) return;
    const total = trs.splice(trs.length - under(table)).reduce((sum, r) => sum + r.offsetHeight, 0);
    const heights = trs.map((r) => r.offsetHeight);
    const all = heights.reduce((a, b) => a + b, 0);
    let [rows, columns] = [heights.length, table.head.length];
    if (table.rows.length > heights.length || head.offsetHeight + all + total > room.clientHeight) {
      let left = room.clientHeight - head.offsetHeight - NOTE;
      rows = heights.findIndex((h) => (left -= h) < 0);
      if (rows < 0) rows = heights.length;
    }
    const wide = [...head.children].map((th) => (th as HTMLElement).offsetWidth);
    if (wide.reduce((a, b) => a + b, 0) > room.clientWidth + 1) {
      let left = room.clientWidth;
      columns = Math.max(1, wide.findIndex((w) => (left -= w) < 0));
    }
    setFits({ size: paper.size, table, rows, columns });
    if (rows < table.rows.length || columns < table.head.length) cut(cell, { title, table });
  }, [measured, table, paper.size, cut, cell, title]);
  const all = table.rows.length;
  const shown = measured?.rows ?? Math.min(IN_A_CARD, all);
  const columns = measured && measured.columns < table.head.length ? table.head.slice(0, measured.columns).map((_, i) => i) : undefined;
  const { locale } = paper;
  const whole = (n: number) => number(locale, n);
  const sheet = paper.sheetOf[cell];
  const notes = measured && [
    shown < all && say(locale, "print.rows", { shown: whole(rowsIn(table, shown)), total: whole(table.count) }),
    columns && say(locale, "print.columns", { shown: columns.length, total: table.head.length }),
    (shown < all || columns) && paper.full && !!sheet && say(locale, "print.all_on", { page: sheet }),
  ].filter(Boolean);
  return (
    <div ref={box} className="hv-paper-table">
      <Rows table={table} rows={[0, shown]} columns={columns} total={!measured || shown === all} />
      {!!notes?.length && <p className="hv-paper-note">{notes.join(" ")}</p>}
    </div>
  );
}

/** The line under a table that was cut. */
const NOTE = 24;
