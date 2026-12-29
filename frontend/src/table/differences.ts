/*
 * The total of a column that is the difference of two others.
 *
 * December has a budget and no actual, and so no variance. The sum of the variances is then not the sum of the actuals
 * less that of the budgets: it covers only the rows that have both, and a line under the table says which ones it is
 * without. Where the page cannot tell which two columns one is the difference of, its total is left out rather than
 * shown beside two it does not follow from.
 *
 * engine/differences.py is the same rule for tables that are read on the server, and tests/differences.json holds
 * what the tests of both read.
 */
import { isShare } from "./totals";

type Numbers = (number | null)[];

/** The rows that have a number in one column and none in the other, and so are not in the total of the third. */
export interface Gap {
  of: number;
  has: number;
  lacks: number;
  rows: number[];
}

/** The same as it comes with a table: the columns by name, and the first of the rows by what stands in `by`. */
export interface Without {
  of: string;
  has: string;
  lacks: string;
  by: string[];
  names: unknown[][];
  count: number;
}

const SAYS = /(?:^|[^a-zæøå])(?:varian[cs]e|differen[cs]e|differans|diff(?![a-zæøå])|deviation|change|gap|delta|avvik|endring|forskjell)/i;
const ALL = /(?:^|[^a-zæøå])(?:total|sum|i alt)/i;
/** What a rounded amount may be off by. */
const OFF = 0.006;
/** A table for people has no more columns of one kind to hold against each other. */
const MOST = 12;
/** How many rows are named; the others are counted. */
const NAMED = 3;

/** The two columns `d` is the difference of: on every row that has them, and it is empty on one that lacks either. */
function pairOf(d: number, amounts: number[], numbers: (Numbers | null)[], says: boolean, called: string[]): [number, number] | null {
  for (const a of amounts)
    for (const b of amounts) {
      if (a === b || a === d || b === d || (!says && (d < Math.max(a, b) || ALL.test(called[a])))) continue;
      let seen = 0;
      const fits = numbers[d]!.every((z, i) => {
        const [x, y] = [numbers[a]![i], numbers[b]![i]];
        if (z !== null && x && y) seen++;
        return z === null || Math.abs((x ?? 0) - (y ?? 0) - z) <= OFF + 1e-9 * Math.abs(x ?? 0);
      });
      if (fits && (seen > 1 || (seen === 1 && says))) return [a, b];
    }
  return null;
}

const bare = (v: number) => Number(v.toPrecision(15));

/** `share` for the rows that have both, where it is `d` divided by one of `bases`. */
function again(share: Numbers, d: Numbers, total: number, bases: Numbers[]): number | null {
  let best: [number, number] | null = null;
  for (const base of bases) {
    const under = base.reduce<number>((n, b, i) => n + (d[i] === null ? 0 : (b ?? 0)), 0);
    for (const [times, off] of [[100, 0.051], [1, 0.00051]]) {
      const held = share.flatMap((s, i) => (s === null || d[i] === null || !base[i] ? [] : [Math.abs(s - (times * d[i]!) / Math.abs(base[i]!))]));
      const apart = held.length ? Math.max(...held) : Infinity;
      if (apart <= off && under && (!best || apart < best[0])) best = [apart, (times * total) / Math.abs(under)];
    }
  }
  return best && bare(best[1]);
}

/**
 * `totals` as they can stand beside each other. `called` is what each column is called, its name and heading together,
 * and `numbers` has the cells of all the rows, with null for a column of words or codes. `hows` says which are a sum.
 * `dropped` are the columns that got no total because it would follow from nothing.
 */
export function settled(called: string[], numbers: (Numbers | null)[], totals: (number | null)[], hows?: (string | undefined)[]): { totals: (number | null)[]; gaps: Gap[]; dropped: number[] } {
  const out = [...totals];
  const gaps: Gap[] = [];
  const dropped: number[] = [];
  const shares = numbers.flatMap((n, i) => (n && called[i].split("\n").some(isShare) ? [i] : []));
  const amounts = numbers.flatMap((n, i) => (n && !shares.includes(i) && n.some((v) => v !== null) ? [i] : [])).slice(0, MOST);
  for (const d of amounts) {
    const own = numbers[d]!;
    if (totals[d] === null || (hows && hows[d] !== "sum") || !own.includes(null)) continue;
    const says = SAYS.test(called[d]);
    const pair = pairOf(d, amounts, numbers, says, called);
    if (!pair) {
      if (says && own.some((z, i) => z === null && amounts.some((j) => j !== d && numbers[j]![i])))
        for (const i of [d, ...shares.filter((s) => totals[s] !== null && SAYS.test(called[s]))]) if (!dropped.includes(i)) dropped.push(i);
      continue;
    }
    // Worked out from the two and not added up, it is their difference already.
    const [ofX, ofY] = pair.map((i) => totals[i]);
    if (ofX !== null && ofY !== null && Math.abs(ofX - ofY - totals[d]!) <= OFF + 1e-9 * Math.abs(ofX)) continue;
    const [x, y] = pair.map((i) => numbers[i]!);
    if (own.some((z, i) => z === null && x[i] !== null && y[i] !== null && x[i] !== y[i])) {
      dropped.push(d);
      continue;
    }
    const without = ([[pair[0], pair[1]], [pair[1], pair[0]]] as const)
      .map(([has, lacks]) => ({ of: d, has, lacks, rows: own.flatMap((z, i) => (z === null && numbers[has]![i] && numbers[lacks]![i] === null ? [i] : [])) }))
      .filter((g) => g.rows.length);
    if (!without.length) continue;
    gaps.push(...without);
    for (const s of shares) {
      if (totals[s] === null) continue;
      const worked = again(numbers[s]!, own, totals[d]!, [x, y]);
      if (worked !== null) out[s] = worked;
      else if (SAYS.test(called[s])) dropped.push(s);
    }
  }
  for (const i of dropped) out[i] = null;
  return { totals: out, gaps, dropped };
}

/** The cells of a column as numbers. A decimal comes as text. */
export const numbersIn = (rows: any[][], at: number): Numbers => rows.map((r) => (r[at] === null || r[at] === undefined || r[at] === "" || !Number.isFinite(Number(r[at])) ? null : Number(r[at])));

/**
 * `gaps` with names for the columns and the rows, as the server sends them. `naming` are the columns that say what a row
 * is. Where all the rows of a month are left out it is the month that is named, once.
 */
export const told = (gaps: Gap[], columns: string[], rows: any[][], naming: number[]): Without[] =>
  gaps.map((g) => {
    let by = naming.slice(0, NAMED);
    let names: unknown[][] = by.length ? g.rows.map((at) => by.map((i) => rows[at][i])) : [];
    for (const i of by) {
      const own = new Map(g.rows.map((at) => [String(rows[at][i]), [rows[at][i]]]));
      const known = [...own.values()].every(([v]) => v !== null && v !== undefined);
      if (known && own.size <= names.length && (own.size < names.length || by.length > 1) && rows.filter((row) => own.has(String(row[i]))).length === g.rows.length) [by, names] = [[i], [...own.values()]];
    }
    return { of: columns[g.of], has: columns[g.has], lacks: columns[g.lacks], by: by.map((i) => columns[i]), names: names.slice(0, NAMED), count: names.length || g.rows.length };
  });

const low = (name: string) => (/^.\p{Ll}/u.test(name) ? name.charAt(0).toLowerCase() + name.slice(1) : name);

/** What stands under the table: "December has budget but no actual, and is not in the total of variance." */
export function withoutText(gaps: Without[] | null | undefined, locale: "nb" | "en", label: (column: string) => string, cell: (column: string, value: unknown) => string | null | undefined): string {
  const nb = locale === "nb";
  return (gaps ?? [])
    .map(({ of, has, lacks, by, names, count }) => {
      let rows = names.map((row) => row.map((v, i) => cell(by[i], v)).filter(Boolean).join(" / ")).filter(Boolean);
      const more = count - rows.length;
      if (!rows.length) rows = [`${count} ${nb ? (count === 1 ? "rad" : "rader") : count === 1 ? "row" : "rows"}`];
      else if (more > 0) rows.push(more > 1 ? `${more} ${nb ? "andre" : "more"}` : nb ? "én til" : "one more");
      const all = rows.length === 1 ? rows[0] : `${rows.slice(0, -1).join(", ")} ${nb ? "og" : "and"} ${rows[rows.length - 1]}`;
      const [a, b, c] = [has, lacks, of].map((x) => low(label(x)));
      const line = nb
        ? `${all} har ${a}, men ikke ${b}, og er ikke med i summen av ${c}.`
        : `${all} ${count === 1 ? "has" : "have"} ${a} but no ${b}, and ${count === 1 ? "is" : "are"} not in the total of ${c}.`;
      return line.charAt(0).toUpperCase() + line.slice(1);
    })
    .join(" ");
}

/** `settled` for a table as a page has it: `numeric` are the columns that hold amounts, and the first of the others say what a row is. */
export function ofTable(columns: string[], labels: (string | null | undefined)[], rows: any[][], numeric: boolean[], totals: (number | null)[], hows?: (string | undefined)[]): { totals: (number | null)[]; without: Without[] } {
  const got = settled(columns.map((c, i) => `${c}\n${labels[i] ?? ""}`), columns.map((_, i) => (numeric[i] ? numbersIn(rows, i) : null)), totals, hows);
  return { totals: got.totals, without: told(got.gaps, columns, rows, numeric.flatMap((n, i) => (n ? [] : [i]))) };
}
