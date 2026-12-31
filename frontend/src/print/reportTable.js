import { $locale } from "../words";
import { tr } from "../simple/strings";
import { cellWriter, headingNote } from "../charts/cellFormat";
import { ruleStyle } from "../charts/rules";
import { tableLook } from "../charts/tableLook";
import { grainOfName } from "../plainName";
import { cellLocale, compareValues, formatCell, formatNumber, missingText, reportStyle } from "../table/cells";
import { dbTypeToCategory, inferColumnType, TYPE_NUMBER } from "../table/columnTypes";
import { together, withSums } from "../table/subtotals";
import { ofTable, withoutText } from "../table/differences";
import { isCode, totalOf } from "../table/totals";

/** A table of the engineer view as SortableTable writes it for a report, every cell in words. `sort` is how the reader has it on the screen. */
export function writtenReport({ columns, labels, rows, columnTypes, columnFormats, currency, showSummary, totals, without, conditionalRules, count, sort = [], look: asked, per, hiddenColumns, named, locale = "en" }) {
  const look = tableLook(asked, columns, rows);
  const values = columns.map((_, i) => rows.map((r) => r[i]));
  const types = columns.map((_, i) => (columnTypes?.[i] && dbTypeToCategory(columnTypes[i])) || inferColumnType(rows, i));
  const numeric = columns.map((c, i) => types[i] === TYPE_NUMBER && !isCode(c, values[i]));
  const kinds = types.map((type, i) => (numeric[i] || type !== TYPE_NUMBER ? type : "text"));
  const styles = columns.map((c, i) => {
    const style = reportStyle(values[i], kinds[i], grainOfName(c));
    const write = cellWriter(columnFormats?.[c], cellLocale, currency);
    return write ? { ...style, write } : style;
  });
  const said = (v, i) => formatCell(v, kinds[i], styles[i]) ?? (hiddenColumns?.[columns[i]] ? tr(cellLocale, "table.hidden") : missingText(kinds, i, named));
  const ordered = sort.length
    ? [...rows].sort((a, b) => {
        for (const { colIndex, dir } of sort) {
          const by = compareValues(a[colIndex], b[colIndex]);
          if (by) return dir === "desc" ? -by : by;
        }
        return 0;
      })
    : rows;
  const sorted = together(columns, ordered, per);
  const lines = withSums(columns, sorted, per) ?? sorted.map((row, i) => ({ row, i }));
  const summed = (s) => columns.map((_, i) => (i === s.at ? `Total ${said(s.of, i)}` : s.values[i] === null ? "" : formatNumber(s.values[i], styles[i])));
  const cut = count > rows.length;
  const own = showSummary && !totals && ofTable(columns, labels, rows, numeric, columns.map((c, i) => (numeric[i] ? totalOf(c, values[i]) : null)));
  const sumsOf = totals || own?.totals;
  return {
    head: labels.map((l, i) => {
      const note = headingNote(columnFormats?.[columns[i]], l, $locale());
      return note ? `${l} (${note})` : l;
    }),
    numeric,
    rows: lines.map(({ row, sum }) => (sum ? summed(sum) : row.map(said))),
    sums: lines.flatMap(({ sum }, i) => (sum ? [i] : [])),
    styles: conditionalRules?.length || look || per ? lines.map(({ row, i: at, sum }) => (row ?? columns).map((v, i) => (sum ? { fontWeight: 600 } : { ...look?.cell(v, i, at), ...ruleStyle(conditionalRules, [columns[i], labels[i]], v) }))) : undefined,
    headStyles: look ? columns.map((_, i) => look.head(i)) : undefined,
    size: look?.table?.fontSize,
    total: showSummary
      ? columns.map((c, i) => {
          const sum = sumsOf[i];
          return sum !== null ? formatNumber(sum, styles[i]) : i === 0 ? (cut && !totals ? `Total of the first ${formatNumber(rows.length)} rows` : "Total") : "";
        })
      : null,
    note: (showSummary || per) && withoutText(totals || per ? without : own.without, locale, (c) => labels[columns.indexOf(c)], (c, v) => said(v, columns.indexOf(c))),
    count: count ?? rows.length,
  };
}
