import { useCallback, useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import Waiting from "../../Waiting";
import { simple } from "../api";
import { useCopy } from "../context";
import { cell, dateText, headingOf, whole } from "../format";
import type { Finding } from "../../judge/why";
import type { Drill, FoundVouchers, HeldAgainst as Beside } from "../types";
import { useNarrow } from "../motion";
import { useBackCloses } from "../useBackCloses";
import { useLocked } from "../useLocked";
import Button from "./Button";
import DataTable from "./DataTable";
import Disclosure from "./Disclosure";
import HeldAgainst from "./HeldAgainst";
import Mark from "./Mark";
import Statement from "./Statement";
import VoucherPair, { factsOf, withoutEmpty } from "./VoucherPair";

export interface VoucherAt {
  /** The column that was pressed: a voucher's own number or an invoice's. */
  by: string;
  value: string;
}

type Found = FoundVouchers["vouchers"][number];

/** So many lines are not searched through without the table. */
const MANY = 10;
/** The most vouchers of one thing that are opened at a time. */
const MOST = 6;

/** One voucher, both sides of it, and the way to the document where it is kept. */
function Voucher({ of, source, named, lines }: { of: Found; source: string | null; named: boolean; /** The accounts that something was found on. */ lines?: [number, number][] }) {
  const { locale, t } = useCopy();
  const narrow = useNarrow();
  const name = t("voucher.title", { number: of.number });
  const rows = withoutEmpty(of);
  const listed = (narrow || !!lines) && rows.columns.some((c) => c.name === "account_name");
  const account = rows.columns.findIndex((c) => c.name === "account_number");
  const facts = listed ? factsOf(of) : [];
  // What is the same on every line is said once over them, and then the lines are all there is.
  const more = rows.columns.some((c) => !c.hidden && !c.adds && !["account_name", "account_number"].includes(c.name) && !facts.some((f) => f.column.name === c.name));
  const table = <DataTable inFull table={rows} label={name} />;
  return (
    <section className={named ? "sv-section" : undefined}>
      {named && <h3>{of.day ? `${name}, ${dateText(locale, of.day)}` : name}</h3>}
      {facts.length > 0 && (
        <dl className="sv-facts">
          {facts.map(({ column, text }) => (
            <div key={column.name}>
              <dt>{headingOf(locale, column)}</dt>
              <dd>{cell(locale, text, column)}</dd>
            </div>
          ))}
        </dl>
      )}
      {listed && <Statement table={rows as Drill} places={2} by="account_name" also={["account_number"]} marked={(row) => (lines?.some(([from, to]) => Number(row[account]) >= from && Number(row[account]) <= to) ? t("voucher.this_line") : null)} />}
      {!listed ? table : (more || rows.rows.length > MANY) && <Disclosure label={t("drill.all_columns")}>{table}</Disclosure>}
      {of.table.truncated && <p className="sv-small">{t("voucher.cut")}</p>}
      {of.address && source && (
        <p className="sv-voucher-link">
          <a className="sv-textlink" href={of.address} target="_blank" rel="noopener noreferrer">
            {t("voucher.open", { source })}
          </a>
          <span className="sv-small">{t("voucher.login", { source })}</span>
        </p>
      )}
    </section>
  );
}

/** The whole voucher behind a number in the rows. It comes up over them, and they stand as they were when it is closed. */
export default function VoucherSheet({ at, of, onClose }: { /** Null when what was found is that there is no voucher. */ at: VoucherAt | null; /** What was found that it is a part of. */ of?: Finding; onClose: () => void }) {
  const { locale, t, why } = useCopy();
  const title = useId();
  const invoice = at?.by === "invoice_number";
  const [got, setGot] = useState<FoundVouchers | null>(null);
  const [beside, setBeside] = useState<Beside | null | undefined>(of ? undefined : null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    if (!at) return Promise.resolve<FoundVouchers>({ more: false, source: null, vouchers: [] });
    if (!of || of.numbers.length < 2) return simple.vouchers(at.by, at.value, locale);
    const numbers = of.numbers.slice(0, MOST);
    return Promise.all(numbers.map((n) => simple.vouchers(at.by, n, locale))).then((all): FoundVouchers => ({ more: numbers.length < of.numbers.length, source: all[0].source, vouchers: all.flatMap((x) => x.vouchers) }));
  }, [at, of, locale]);
  useEffect(() => {
    let stopped = false;
    load().then(
      (d) => !stopped && setGot(d),
      (e) => !stopped && setError(why(e)),
    );
    return () => {
      stopped = true;
    };
  }, [load, why]);
  useEffect(() => {
    let stopped = false;
    // The voucher and the reason stand without it.
    if (of) simple.beside(of.flags, of.numbers[of.numbers.length - 1], locale).catch(() => null).then((d) => !stopped && setBeside(d));
    return () => {
      stopped = true;
    };
  }, [of, locale]);
  useBackCloses(true, onClose);
  useLocked();
  const several = !!of && (got?.vouchers.length ?? 0) > 1;
  const pair = several && got!.vouchers.length === 2 ? ([got!.vouchers[0], got!.vouchers[1]] as [Found, Found]) : null;
  return createPortal(
    <div className="sv sv-shade" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{of ? of.title : t(invoice ? "voucher.of_invoice" : "voucher.title", { number: at!.value })}</h2>
            {!invoice && !of && got?.vouchers[0]?.day && <p>{dateText(locale, got.vouchers[0].day)}</p>}
          </div>
          <Button small onClick={onClose}>
            {t("action.close")}
          </Button>
        </header>
        {of?.why.map((text) => <p key={text} className="sv-found">{text}</p>)}
        {error !== null ? (
          <div className="sv-line" role="alert">
            <Mark tone="fail" />
            <span>
              {t("voucher.failed")} {error}
            </span>
            <Button small onClick={() => load().then(setGot, (e) => setError(why(e)))}>
              {t("action.retry")}
            </Button>
          </div>
        ) : !got || beside === undefined ? (
          <Waiting label={t("voucher.loading")} />
        ) : at && !got.vouchers.length ? (
          <p>{t("voucher.none")}</p>
        ) : (
          <>
            {beside && <HeldAgainst beside={beside} numbers={of!.numbers} />}
            {pair ? <VoucherPair pair={pair} source={got.source} /> : got.vouchers.map((v) => <Voucher key={v.number} of={v} source={got.source} named={invoice || !!of} lines={beside?.lines} />)}
            {got.more && <p className="sv-small">{t("voucher.more", { count: whole(locale, got.vouchers.length) })}</p>}
          </>
        )}
        {of?.judge && (
          <div className="sv-found-acts">
            {(["fine", "wrong"] as const).map((answer) => (
              <Button
                key={answer}
                onClick={() => {
                  onClose();
                  // The sheet gives the place back to the line it was opened from, and then the answer is written there.
                  setTimeout(() => of.judge!(answer), 150);
                }}
              >
                {t(`judge.${answer}`)}
              </Button>
            ))}
          </div>
        )}
      </FocusTrap>
    </div>,
    document.body,
  );
}
