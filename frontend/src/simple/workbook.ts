import { withoutText } from "../table/differences";
import { isCode } from "../table/totals";
import { cell, isNumeric, period } from "./format";
import { sumsOf } from "./rowsOf";
import { columnLabel, tr } from "./strings";
import type { Column, Locale, Table } from "./types";

export const EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

const escaped = (text: string) =>
  text
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g, "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");

const HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
const LINKS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const PACKED = "http://schemas.openxmlformats.org/package/2006";
const DOCUMENT = "application/vnd.openxmlformats-officedocument.spreadsheetml";

/** The looks a cell can have, by their place in `cellXfs` below. */
const STYLE = { text: 0, bold: 1, date: 2, month: 3, whole: 4, parts: 5, wholeSum: 6, partsSum: 7, moment: 8 } as const;
const STYLES =
  `${HEAD}<styleSheet xmlns="${MAIN}"><numFmts count="1"><numFmt numFmtId="164" formatCode="mmmm\\ yyyy"/></numFmts>` +
  '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>' +
  '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>' +
  "<borders count=\"2\"><border/><border><left/><right/><top style=\"thin\"/><bottom/><diagonal/></border></borders>" +
  '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
  `<cellXfs count="9">${[
    [0, 0, 0],
    [0, 1, 0],
    [14, 0, 0],
    [164, 0, 0],
    [3, 0, 0],
    [4, 0, 0],
    [3, 1, 1],
    [4, 1, 1],
    [22, 0, 0],
  ]
    .map(([format, font, border]) => `<xf numFmtId="${format}" fontId="${font}" fillId="0" borderId="${border}" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>`)
    .join("")}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`;

const letters = (i: number): string => (i < 26 ? "" : letters(Math.floor(i / 26) - 1)) + String.fromCharCode(65 + (i % 26));

const words = (ref: string, text: string, style: number = STYLE.text) =>
  text === "" ? "" : `<c r="${ref}" s="${style}" t="inlineStr"><is><t xml:space="preserve">${escaped(text.slice(0, 32767))}</t></is></c>`;

/** A day as a spreadsheet counts them, or null when `v` is no date. */
function dayOf(v: string): number | null {
  const m = /^(\d{4})-(\d\d)-(\d\d)(?:[ T](\d\d):(\d\d)(?::(\d\d))?)?/.exec(v);
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0), +(m[6] ?? 0)) / 86_400_000 + 25569 : null;
}

const numberOf = (v: unknown, column: Column): number | null => {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  // Longer than a number here can hold: the text has every digit.
  return typeof v === "string" && isNumeric(column.type) && v.trim() && v.length < 17 && Number.isFinite(Number(v)) ? Number(v) : null;
};

function value(locale: Locale, ref: string, v: unknown, column: Column, parts: boolean): string {
  if (v === null || v === undefined) return "";
  const number = numberOf(v, column);
  if (number !== null) return `<c r="${ref}" s="${isCode(column.name, [number]) ? STYLE.text : parts ? STYLE.parts : STYLE.whole}"><v>${number}</v></c>`;
  if (typeof v === "string" && /^(DATE|TIMESTAMP)/i.test(column.type ?? "")) {
    const name = column.name.toLowerCase();
    if (["quarter", "year", "week"].includes(name)) return words(ref, period(locale, v, name));
    const day = dayOf(v);
    if (day !== null) return `<c r="${ref}" s="${name === "month" ? STYLE.month : day % 1 ? STYLE.moment : STYLE.date}"><v>${day}</v></c>`;
  }
  return words(ref, cell(locale, v, column));
}

/** One sheet: what the numbers are, the names of the columns, the rows, and a sum that a spreadsheet works out itself. */
function sheet(locale: Locale, table: Table, about: string[]): string {
  const at = table.columns.flatMap((c, i) => (c.hidden ? [] : [i]));
  const lines: string[] = about.map((text, i) => `<row r="${i + 1}">${words(`A${i + 1}`, text, i ? STYLE.text : STYLE.bold)}</row>`);
  const head = about.length ? about.length + 2 : 1;
  const names = at.map((i) => columnLabel(locale, table.columns[i].name, table.columns[i].label));
  lines.push(`<row r="${head}">${names.map((name, k) => words(`${letters(k)}${head}`, name, STYLE.bold)).join("")}</row>`);
  const parts = at.map((i) => /^DECIMAL/i.test(table.columns[i].type ?? "") || table.rows.some((r) => (numberOf(r[i], table.columns[i]) ?? 0) % 1 !== 0));
  const sum = !table.truncated && table.rows.length > 1 && at.some((i) => table.columns[i].adds);
  const stops = sum ? (table.stops ?? []) : [];
  const between = stops.filter((s) => s.after < table.rows.length);
  /** The rows of the sheet the first `n` rows of the table are on, without the sums between them. */
  const cells = (n: number) => {
    const breaks = [0, ...between.map((s) => s.after).filter((x) => x < n), n];
    return (column: string) => breaks.slice(1).map((to, i) => `${column}${head + 1 + breaks[i] + i}:${column}${head + to + i}`).join(",");
  };
  const summed = (ref: string, column: string, i: number, k: number, n: number) => {
    const total = table.rows.slice(0, n).reduce((so_far, r) => so_far + (numberOf(r[i], table.columns[i]) ?? 0), 0);
    return `<c r="${ref}" s="${parts[k] ? STYLE.partsSum : STYLE.wholeSum}"><f>SUM(${cells(n)(column)})</f><v>${Math.round(total * 1e6) / 1e6}</v></c>`;
  };
  const nameAt = at.findIndex((i) => !table.columns[i].adds);
  table.rows.forEach((row, n) => {
    const over = between.filter((s) => s.after <= n).length;
    const r = head + 1 + n + over;
    lines.push(`<row r="${r}">${at.map((i, k) => value(locale, `${letters(k)}${r}`, row[i], table.columns[i], parts[k])).join("")}</row>`);
    const stop = between.find((s) => s.after === n + 1);
    if (stop) lines.push(`<row r="${r + 1}">${at.map((i, k) => (table.columns[i].adds ? summed(`${letters(k)}${r + 1}`, letters(k), i, k, n + 1) : k === nameAt ? words(`${letters(k)}${r + 1}`, stop.name, STYLE.bold) : "")).join("")}</row>`);
  });
  const last = head + table.rows.length + between.length;
  if (sum) {
    const whole = stops.find((s) => s.after === table.rows.length)?.name ?? tr(locale, "table.sum");
    const { totals, without, parts: apart } = sumsOf(table, table.rows);
    const sums = at.map((i, k) => {
      const ref = `${letters(k)}${last + 1}`;
      // A share of all the rows, and a difference that some rows have only one side of, are not the sum of the cells above.
      if ((apart[i] || !table.columns[i].adds) && totals[i] !== null) return `<c r="${ref}" s="${parts[k] ? STYLE.partsSum : STYLE.wholeSum}"><v>${Math.round(totals[i]! * 1e6) / 1e6}</v></c>`;
      if (!table.columns[i].adds) return k === nameAt ? words(ref, whole, STYLE.bold) : "";
      return summed(ref, letters(k), i, k, table.rows.length);
    });
    lines.push(`<row r="${last + 1}">${sums.join("")}</row>`);
    const column = (name: string) => table.columns.find((c) => c.name === name)!;
    const left = withoutText(without, locale, (c) => columnLabel(locale, c, column(c).label), (c, v) => cell(locale, v, column(c)));
    if (left) lines.push(`<row r="${last + 2}">${words(`A${last + 2}`, left)}</row>`);
  }
  const widths = at.map((i, k) => Math.min(48, Math.max(11, names[k].length + 2, ...table.rows.slice(0, 500).map((r) => cell(locale, r[i], table.columns[i]).length + 2))));
  return (
    `${HEAD}<worksheet xmlns="${MAIN}"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView workbookViewId="0"><pane ySplit="${head}" topLeftCell="A${head + 1}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>` +
    `<cols>${widths.map((w, k) => `<col min="${k + 1}" max="${k + 1}" width="${w}" customWidth="1"/>`).join("")}</cols><sheetData>${lines.join("")}</sheetData>` +
    (table.rows.length && !between.length ? `<autoFilter ref="A${head}:${letters(at.length - 1)}${last}"/>` : "") +
    '<pageSetup paperSize="9" orientation="landscape" fitToHeight="0"/></worksheet>'
  );
}

const CRC = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function checksum(data: Uint8Array): number {
  let c = 0xffffffff;
  for (const byte of data) c = CRC[(c ^ byte) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** The files in one, as they are: a workbook is a zip file, and nothing in it has to be packed smaller. */
function zipped(files: [name: string, text: string][]): Uint8Array<ArrayBuffer> {
  const encoder = new TextEncoder();
  const pieces: Uint8Array[] = [];
  const index: Uint8Array[] = [];
  let offset = 0;
  const numbers = (list: [number, 2 | 4][]) => {
    const out = new Uint8Array(list.reduce((n, [, size]) => n + size, 0));
    let i = 0;
    for (const [v, size] of list) for (let k = 0; k < size; k++) out[i++] = (v >>> (8 * k)) & 255;
    return out;
  };
  for (const [name, text] of files) {
    const [title, data] = [encoder.encode(name), encoder.encode(text)];
    // Version, flags, method, time, date (1 January 1980), checksum, size twice, length of the name, no more.
    const same: [number, 2 | 4][] = [[20, 2], [0x800, 2], [0, 2], [0, 2], [33, 2], [checksum(data), 4], [data.length, 4], [data.length, 4], [title.length, 2], [0, 2]];
    const local = numbers([[0x04034b50, 4], ...same]);
    index.push(numbers([[0x02014b50, 4], [20, 2], ...same, [0, 2], [0, 2], [0, 2], [0, 4], [offset, 4]]), title);
    pieces.push(local, title, data);
    offset += local.length + title.length + data.length;
  }
  const length = index.reduce((n, p) => n + p.length, 0);
  pieces.push(...index, numbers([[0x06054b50, 4], [0, 2], [0, 2], [files.length, 2], [files.length, 2], [length, 4], [offset, 4], [0, 2]]));
  const out = new Uint8Array(pieces.reduce((n, p) => n + p.length, 0));
  let i = 0;
  for (const p of pieces) {
    out.set(p, i);
    i += p.length;
  }
  return out;
}

/** A table as an Excel file, without the columns this reader may not see. `about` stands over it, the first line in bold. */
export function workbook(locale: Locale, table: Table, about: string[]): Uint8Array<ArrayBuffer> {
  const rel = (id: string, kind: string, target: string) => `<Relationship Id="${id}" Type="${LINKS}/${kind}" Target="${target}"/>`;
  return zipped([
    [
      "[Content_Types].xml",
      `${HEAD}<Types xmlns="${PACKED}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>` +
        `<Override PartName="/xl/workbook.xml" ContentType="${DOCUMENT}.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="${DOCUMENT}.worksheet+xml"/>` +
        `<Override PartName="/xl/styles.xml" ContentType="${DOCUMENT}.styles+xml"/></Types>`,
    ],
    ["_rels/.rels", `${HEAD}<Relationships xmlns="${PACKED}/relationships">${rel("rId1", "officeDocument", "xl/workbook.xml")}</Relationships>`],
    ["xl/workbook.xml", `${HEAD}<workbook xmlns="${MAIN}" xmlns:r="${LINKS}"><sheets><sheet name="${tr(locale, "file.sheet")}" sheetId="1" r:id="rId1"/></sheets></workbook>`],
    ["xl/_rels/workbook.xml.rels", `${HEAD}<Relationships xmlns="${PACKED}/relationships">${rel("rId1", "worksheet", "worksheets/sheet1.xml")}${rel("rId2", "styles", "styles.xml")}</Relationships>`],
    ["xl/styles.xml", STYLES],
    ["xl/worksheets/sheet1.xml", sheet(locale, table, about)],
  ]);
}
