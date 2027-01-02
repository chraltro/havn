import { useCallback, useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import Waiting from "../../Waiting";
import { simple } from "../api";
import { useCopy } from "../context";
import { amount, whole, withUnit } from "../format";
import { useNarrow } from "../motion";
import type { Drill, MovedBy } from "../types";
import { useBackCloses } from "../useBackCloses";
import { useLocked } from "../useLocked";
import Button from "./Button";
import DataTable from "./DataTable";
import Disclosure from "./Disclosure";
import Mark from "./Mark";
import Statement from "./Statement";
import VoucherSheet, { type VoucherAt } from "./VoucherSheet";

/** The vouchers that made one figure another, each with its amount before and now. */
function Part({ title, of, onVoucher }: { title: string; of: MovedBy; onVoucher: (at: VoucherAt) => void }) {
  const { locale, t } = useCopy();
  const narrow = useNarrow();
  const at = (name: string) => of.columns.findIndex((c) => c.name === name);
  const unit = of.columns[at("amount_change")].unit;
  const say = (v: number) => withUnit(locale, amount(locale, v, "DECIMAL", 2), unit);
  const lead = of.leads.find((name) => at(name) >= 0);
  const opens = (row: any[]) => {
    const value = lead && row[at(lead)];
    return lead && value ? () => onVoucher({ by: lead.toLowerCase(), value: String(value) }) : null;
  };
  const rows = of.rows.length > 0;
  const table = (
    <DataTable
      inFull
      table={of}
      label={title}
      canOpen={(row, column) => column === lead && !!opens(row)}
      onOpen={(row) => opens(row)?.()}
      opensWords="voucher.show"
    />
  );
  return (
    <section className="sv-section">
      <h3>{title}</h3>
      {rows && !narrow && table}
      {rows && narrow && <Statement table={of as unknown as Drill} places={2} also={of.split} opens={opens} />}
      {rows && narrow && <Disclosure label={t("drill.all_columns")}>{table}</Disclosure>}
      {of.truncated && (
        <p className="sv-small">
          {t("moved_by.cut", { shown: whole(locale, of.rows.length), count: whole(locale, of.row_count) })}
        </p>
      )}
      {!!of.rest && <p className="sv-small">{t(rows ? "moved_by.rest" : "moved_by.only_rest", { value: say(of.rest) })}</p>}
    </section>
  );
}

interface Props {
  report: string;
  /** The version that is held against `until`, or against the numbers of today. */
  since: number;
  until?: number;
  parts: { slug: string; title: string }[];
  onClose: () => void;
}

/** Why the figures of a report are others than before, voucher by voucher. */
export default function MovedSheet({ report, since, until, parts, onClose }: Props) {
  const { locale, t, why } = useCopy();
  const title = useId();
  const [got, setGot] = useState<Record<string, MovedBy> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [voucher, setVoucher] = useState<VoucherAt | null>(null);
  const load = useCallback(() => {
    setError(null);
    return simple.movedBy(report, locale, since, until).then((r) => r.sections);
  }, [report, locale, since, until]);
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
  useLocked();
  const moved = got ? parts.filter((p) => got[p.slug]) : [];
  return createPortal(
    <div className="sv sv-shade sv-shade-page" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{t("moved_by.title")}</h2>
            {moved.length > 0 && <p>{t(until ? "moved_by.between" : "moved_by.today")}</p>}
          </div>
          <Button small onClick={onClose}>
            {t("action.close")}
          </Button>
        </header>
        {error !== null ? (
          <div className="sv-line" role="alert">
            <Mark tone="fail" />
            <span>
              {t("moved_by.failed")} {error}
            </span>
            <Button small onClick={() => load().then(setGot, (e) => setError(why(e)))}>
              {t("action.retry")}
            </Button>
          </div>
        ) : !got ? (
          <Waiting label={t("moved_by.loading")} />
        ) : moved.length ? (
          moved.map((p) => <Part key={p.slug} title={p.title} of={got[p.slug]} onVoucher={setVoucher} />)
        ) : (
          <p>{t("moved_by.none")}</p>
        )}
        {voucher && <VoucherSheet at={voucher} onClose={() => setVoucher(null)} />}
      </FocusTrap>
    </div>,
    document.body,
  );
}
