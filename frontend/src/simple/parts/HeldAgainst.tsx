import { Months } from "../boards/Bars";
import { useCopy } from "../context";
import { cell, dateText, withUnit } from "../format";
import type { HeldAgainst as Beside, Table } from "../types";

const WITHIN_MS = 32 * 86_400_000;

/** What is beside the one that is odd: the other months of its account, or the other bills and payments, with that one standing out. */
export default function HeldAgainst({ beside, numbers }: { beside: Beside; numbers: string[] }) {
  const { locale, t } = useCopy();
  const { months, others } = beside;
  if (months) {
    const name = t("beside.months", { account: months.account });
    const last = months.at[months.at.length - 1];
    // The first day of the month after: any day in it is before that.
    const end = `${new Date(Date.parse(last) + WITHIN_MS).toISOString().slice(0, 7)}-01`;
    return (
      <section className="sv-section sv-beside">
        <h3>{name}</h3>
        <Months points={months.rows} grain="month" unit={months.unit} marked={{ start: months.at[0], end }} name={name} say={(v) => withUnit(locale, String(v), months.unit)} />
      </section>
    );
  }
  if (!others) return null;
  return (
    <section className="sv-section sv-beside">
      <h3>{t(`beside.${others.about}`)}</h3>
      <Others table={others.table} numbers={numbers} owed={others.about === "customer"} />
    </section>
  );
}

function Others({ table, numbers, owed }: { table: Table; numbers: string[]; owed: boolean }) {
  const { locale, t } = useCopy();
  const at = (name: string) => table.columns.findIndex((c) => c.name === name);
  const [day, number, account, text, amount, balance, vat] = ["posting_date", "voucher_number", "account_name", "description", "amount", "balance", "vat_percent"].map(at);
  const money = (row: unknown[], i: number, places: number, size = (v: number) => v) => withUnit(locale, cell(locale, size(Number(row[i])), table.columns[i], places), table.columns[i].unit);
  const code = at("account_number");
  // The same account on all of them tells nothing of the one that is odd.
  const accounts = new Set(table.rows.map((r) => r[code])).size > 1;
  const left = (row: unknown[]) => {
    const v = Number(row[balance]);
    if (!owed) return t("beside.standing", { amount: money(row, balance, 0) });
    return Math.abs(v) < 0.005 ? t("beside.settled") : t(v > 0 ? "beside.owes" : "beside.credit", { amount: money(row, balance, 0, Math.abs) });
  };
  return (
    <ul className="sv-statement">
      {table.rows.map((row, i) => {
        const it = numbers.includes(String(row[number]));
        const under = [dateText(locale, String(row[day])), String(row[number]), accounts && `${row[code]} ${cell(locale, row[account], table.columns[account])}`, vat >= 0 && row[vat] !== null && t("beside.vat", { percent: cell(locale, row[vat], table.columns[vat], 0) })];
        return (
          <li key={i} data-marked={it ? "" : undefined}>
            <span>
              {String(row[text] ?? row[number])}
              <span className="sv-small sv-below">{under.filter(Boolean).join(", ")}</span>
              {it && <span className="sv-sr">{t("voucher.this_one")}</span>}
            </span>
            <span className="sv-amount">
              {money(row, amount, 2)}
              {balance >= 0 && <span className="sv-small sv-below">{left(row)}</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
