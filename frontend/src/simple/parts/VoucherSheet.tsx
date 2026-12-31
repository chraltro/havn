import { useCallback, useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import Waiting from "../../Waiting";
import { simple } from "../api";
import { useCopy } from "../context";
import { dateText, whole } from "../format";
import type { Drill, FoundVouchers, Table } from "../types";
import { useNarrow } from "../motion";
import { useBackCloses } from "../useBackCloses";
import Button from "./Button";
import DataTable from "./DataTable";
import Disclosure from "./Disclosure";
import Mark from "./Mark";
import Statement from "./Statement";

export interface VoucherAt {
  /** The column that was pressed: a voucher's own number or an invoice's. */
  by: string;
  value: string;
}

type Found = FoundVouchers["vouchers"][number];

/** The postings without what is empty on all of them, and without the day when it is the one over them. */
function withoutEmpty(of: Found): Table {
  const { columns, rows } = of.table;
  const keep = columns.map((c, i) => (c.hidden || rows.some((r) => r[i] !== null && r[i] !== "" && !(c.name === "posting_date" && r[i] === of.day)) ? i : -1)).filter((i) => i >= 0);
  return { ...of.table, columns: keep.map((i) => columns[i]), rows: rows.map((r) => keep.map((i) => r[i])) };
}

/** One voucher, both sides of it, and the way to the document where it is kept. */
function Voucher({ of, source, named }: { of: Found; source: string | null; named: boolean }) {
  const { locale, t } = useCopy();
  const narrow = useNarrow();
  const name = t("voucher.title", { number: of.number });
  const rows = withoutEmpty(of);
  const listed = narrow && rows.columns.some((c) => c.name === "account_name");
  const table = <DataTable inFull table={rows} label={name} />;
  return (
    <section className={named ? "sv-section" : undefined}>
      {named && <h3>{of.day ? `${name}, ${dateText(locale, of.day)}` : name}</h3>}
      {listed && <Statement table={rows as Drill} places={2} by="account_name" />}
      {listed ? <Disclosure label={t("drill.all_columns")}>{table}</Disclosure> : table}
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
export default function VoucherSheet({ at, onClose }: { at: VoucherAt; onClose: () => void }) {
  const { locale, t, why } = useCopy();
  const title = useId();
  const invoice = at.by === "invoice_number";
  const [got, setGot] = useState<FoundVouchers | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    return simple.vouchers(at.by, at.value, locale);
  }, [at, locale]);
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
  useBackCloses(true, onClose);
  return createPortal(
    <div className="sv sv-shade" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose} style={undefined} onClick={undefined}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{t(invoice ? "voucher.of_invoice" : "voucher.title", { number: at.value })}</h2>
            {!invoice && got?.vouchers[0]?.day && <p>{dateText(locale, got.vouchers[0].day)}</p>}
          </div>
          <Button small onClick={onClose}>
            {t("action.close")}
          </Button>
        </header>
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
        ) : !got ? (
          <Waiting label={t("voucher.loading")} />
        ) : !got.vouchers.length ? (
          <p>{t("voucher.none")}</p>
        ) : (
          <>
            {got.vouchers.map((v) => (
              <Voucher key={v.number} of={v} source={got.source} named={invoice} />
            ))}
            {got.more && <p className="sv-small">{t("voucher.more", { count: whole(locale, got.vouchers.length) })}</p>}
          </>
        )}
      </FocusTrap>
    </div>,
    document.body,
  );
}
