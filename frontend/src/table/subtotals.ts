/** The sums the server has worked out for each value of one column of a table. */
export interface Per {
  by: string;
  sums: [unknown, (number | null)[]][];
}

export interface Sum {
  /** The value the sum is for. */
  of: unknown;
  /** Its column. */
  at: number;
  values: (number | null)[];
}

/** One line of a table: a row with its place among `rows`, or the sum under the last row of a group. */
export type Line = { row: any[]; i: number; sum?: undefined } | { sum: Sum; row?: undefined; i: number };

/** `rows`, whose groups stand together, with the sum of each under it. Null when there are none. */
export function withSums(columns: string[], rows: any[][], per: Per | null | undefined): Line[] | null {
  const at = per ? columns.indexOf(per.by) : -1;
  if (at < 0) return null;
  const sums = new Map(per!.sums.map(([v, values]) => [String(v), { of: v, at, values }]));
  return rows.flatMap((row, i): Line[] => {
    const sum = i + 1 < rows.length && String(rows[i + 1][at]) === String(row[at]) ? undefined : sums.get(String(row[at]));
    return sum ? [{ row, i }, { sum, i }] : [{ row, i }];
  });
}

/** `rows` with those of a group together, each group where the first of it stands: what is left after somebody has sorted them. */
export function together(columns: string[], rows: any[][], per: Per | null | undefined): any[][] {
  const at = per ? columns.indexOf(per.by) : -1;
  if (at < 0) return rows;
  const groups = new Map<string, any[][]>();
  for (const row of rows) {
    const key = String(row[at]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }
  return [...groups.values()].flat();
}
