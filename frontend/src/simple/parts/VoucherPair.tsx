import { useCopy } from "../context";
import { cell, dateText, headingOf, withUnit } from "../format";
import type { Column, Drill, FoundVouchers, Table } from "../types";
import Statement from "./Statement";

type Found = FoundVouchers["vouchers"][number];

const DAY_MS = 86_400_000;
/** What is said of each line, and not of the voucher. */
const OF_LINES = ["posting_date", "account_number", "account_name"];

/** What all the lines of a voucher have the same: what is written on it, and who it is about. */
export function factsOf(of: Found): { column: Column; text: unknown }[] {
  return of.table.columns.flatMap((column, i) => {
    if (column.hidden || column.adds || OF_LINES.includes(column.name)) return [];
    const said = [...new Set(of.table.rows.map((r) => r[i]).filter((v) => v !== null && v !== ""))];
    return said.length === 1 ? [{ column, text: said[0] }] : [];
  });
}

/** The postings without what is empty on all of them, and without the day when it is the one over them. */
export function withoutEmpty(of: Found): Table {
  const { columns, rows } = of.table;
  const keep = columns.map((c, i) => (c.hidden || rows.some((r) => r[i] !== null && r[i] !== "" && !(c.name === "posting_date" && r[i] === of.day)) ? i : -1)).filter((i) => i >= 0);
  return { ...of.table, columns: keep.map((i) => columns[i]), rows: rows.map((r) => keep.map((i) => r[i])) };
}

const sumAt = (of: Found) => of.table.columns.findIndex((c) => c.adds);
/** One side of it: a voucher comes to nothing with both. */
const oneSide = (of: Found) => of.table.rows.reduce((all, r) => all + Math.max(0, Number(r[sumAt(of)]) || 0), 0);
const linesOf = (of: Found) => {
  const account = of.table.columns.findIndex((c) => c.name === "account_number");
  return of.table.rows.map((r) => `${r[account]} ${r[sumAt(of)]}`).sort().join("|");
};

/** Two vouchers that may be the same one twice, side by side, with what they do not have alike standing out. */
export default function VoucherPair({ pair, source }: { pair: [Found, Found]; source: string | null }) {
  const { locale, t } = useCopy();
  const [a, b] = pair;
  const facts = pair.map(factsOf);
  const sum = a.table.columns[sumAt(a)];
  const lines: [string, string, string][] = [[t("voucher.day"), ...(pair.map((v) => (v.day ? dateText(locale, v.day) : "")) as [string, string])]];
  for (const column of a.table.columns) {
    const said = facts.map((f) => f.find((x) => x.column.name === column.name)).map((f) => (f ? cell(locale, f.text, f.column) : ""));
    if (said.some(Boolean)) lines.push([headingOf(locale, column), said[0], said[1]]);
  }
  if (sum) lines.push([t("voucher.sum"), ...(pair.map((v) => withUnit(locale, cell(locale, oneSide(v), sum, 2), sum.unit)) as [string, string])]);
  const days = a.day && b.day ? Math.round(Math.abs(Date.parse(b.day) - Date.parse(a.day)) / DAY_MS) : null;
  const alike = !a.table.truncated && !b.table.truncated && linesOf(a) === linesOf(b);
  return (
    <>
      {days !== null && <p>{days ? t("voucher.apart", { days }) : t("voucher.same_day")}</p>}
      <table className="sv-pair">
        <thead>
          <tr>
            <td />
            {pair.map((v) => <th key={v.number} scope="col">{v.number}</th>)}
          </tr>
        </thead>
        <tbody>
          {lines.map(([name, one, other]) => (
            <tr key={name} data-other={one === other ? undefined : ""}>
              <th scope="row">{name}</th>
              <td>{one}</td>
              <td>{other}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {source && pair.some((v) => v.address) && (
        <p className="sv-pair-links">
          {pair.map((v) => v.address && <a key={v.number} className="sv-textlink" href={v.address} target="_blank" rel="noopener noreferrer">{t("voucher.open_number", { number: v.number, source })}</a>)}
        </p>
      )}
      {(alike ? [a] : pair).map((v) => (
        <section key={v.number} className="sv-section">
          <h3>{alike ? t("voucher.same_lines") : t("voucher.title", { number: v.number })}</h3>
          <Statement table={withoutEmpty(v) as Drill} places={2} by="account_name" also={["account_number"]} />
        </section>
      ))}
    </>
  );
}
