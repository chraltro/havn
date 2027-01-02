import { useId } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import { useCopy } from "../context";
import { useNarrow } from "../motion";
import type { CashWeek, MatchRows } from "../sourceTypes";
import { dateText } from "../format";
import type { Drill, Locale } from "../types";
import { useBackCloses } from "../useBackCloses";
import { useLocked } from "../useLocked";
import Button from "./Button";
import DataTable from "./DataTable";
import Statement from "./Statement";

/** Invoices as a table, and on a phone as a bank shows them. */
export function Invoices({ of, label }: { of: MatchRows; label: string }) {
  const { locale } = useCopy();
  const narrow = useNarrow();
  return narrow ? (
    <Statement table={withDueSaid(of, locale)} places={2} by={namedBy(of)} also={["due"]} />
  ) : (
    <DataTable inFull table={of} label={label} />
  );
}

/** On a phone the due date stands in a line without a heading, and says itself what it is. */
function withDueSaid(of: MatchRows, locale: Locale): Drill {
  const at = of.columns.findIndex((c) => c.name === "due");
  return {
    ...of,
    columns: of.columns.map((c, i) => (i === at ? { ...c, type: "VARCHAR" } : c)),
    rows: of.rows.map((r) =>
      r.map((v, i) => (i === at && v ? `${of.columns[at].label}: ${dateText(locale, String(v))}` : v)),
    ),
  } as unknown as Drill;
}

const namedBy = (of: MatchRows) =>
  ["customer_name", "invoice_number"].find((name) => of.columns.some((c) => c.name === name)) ?? "due";

interface Props {
  of: CashWeek;
  name: string;
  say: (value: number) => string;
  onClose: () => void;
}

/** What one week is taken to be made of, and how each part was counted. */
export default function WeekSheet({ of, name, say, onClose }: Props) {
  const { t } = useCopy();
  const title = useId();
  useBackCloses(true, onClose);
  useLocked();
  return createPortal(
    <div className="sv sv-shade" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{name}</h2>
            <p>{t("cash.in_out", { in: say(of.in), out: say(-of.out) })}</p>
          </div>
          <Button small onClick={onClose}>
            {t("action.close")}
          </Button>
        </header>
        {of.lines.length === 0 ? (
          <p>{t("cash.nothing")}</p>
        ) : (
          <ul className="sv-statement">
            {of.lines.map((x) => (
              <li key={`${x.label} ${x.how}`}>
                <span>
                  {x.label}
                  <span className="sv-small sv-below">{x.how}</span>
                </span>
                <span className="sv-amount">{say(x.amount)}</span>
              </li>
            ))}
            <li>
              <strong>{t("cash.balance")}</strong>
              <strong className="sv-amount">{say(of.balance)}</strong>
            </li>
          </ul>
        )}
        {of.invoices.rows.length > 0 && (
          <section className="sv-section">
            <h3>{t("cash.invoices")}</h3>
            <Invoices of={of.invoices} label={t("cash.invoices")} />
          </section>
        )}
      </FocusTrap>
    </div>,
    document.body,
  );
}
