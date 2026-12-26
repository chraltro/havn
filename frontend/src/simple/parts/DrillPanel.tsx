import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import { useCopy } from "../context";
import { amount, when, whole } from "../format";
import type { Drill, DrillParams } from "../types";
import Button from "./Button";
import DataTable from "./DataTable";
import Delayed from "./Delayed";
import Mark from "./Mark";

export interface DrillAt {
  params: DrillParams;
  value: number;
  /** The number's column type: a count has no decimals. */
  type?: string;
  /** The decimals it has in the table it was pressed in. */
  places?: number;
  /** The parameters in words: "november 2026, Aasen Landskap AS". */
  where: string;
}

interface Props {
  at: DrillAt;
  load: (params: DrillParams) => Promise<Drill>;
  onClose: () => void;
}

/** The columns the panel's own heading already names say the same thing on every row. */
function without(table: Drill, names: string[]): Drill {
  const keep = table.columns.map((c, i) => (names.includes(c.name) ? -1 : i)).filter((i) => i >= 0);
  return { ...table, columns: keep.map((i) => table.columns[i]), rows: table.rows.map((r) => keep.map((i) => r[i])) };
}

let sheets = 0;

export default function DrillPanel({ at, load, onClose }: Props) {
  const { locale, t } = useCopy();
  const title = useId();
  const [got, setGot] = useState<Drill | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let stopped = false;
    setError(null);
    load(at.params).then(
      (d) => !stopped && setGot(d),
      (e) => !stopped && setError(e.message || ""),
    );
    return () => {
      stopped = true;
    };
  }, [at, attempt, load]);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("sv-locked");
    return () => root.classList.remove("sv-locked");
  }, []);

  // The phone's Back closes the sheet, as it closes anything that came up over a page.
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const back = () => close.current();
    sheets += 1;
    if (!window.history.state?.sheet) window.history.pushState({ sheet: true }, "");
    window.addEventListener("popstate", back);
    return () => {
      sheets -= 1;
      window.removeEventListener("popstate", back);
      setTimeout(() => !sheets && window.history.state?.sheet && window.history.back(), 0);
    };
  }, []);

  const shown = amount(locale, at.value, at.type, at.places);
  const sum = got?.aggregate_value ?? null;
  const same = sum !== null && Math.abs(sum - at.value) < 0.005;
  return createPortal(
    <div className="sv sv-shade" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose} style={undefined} onClick={undefined}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{t("drill.title", { value: shown })}</h2>
            {at.where && <p>{at.where}</p>}
          </div>
          <Button small onClick={onClose}>
            {t("action.close")}
          </Button>
        </header>
        {error !== null ? (
          <div className="sv-line" role="alert">
            <Mark tone="fail" />
            <span>
              {t("drill.failed")} {error}
            </span>
            <Button small onClick={() => setAttempt((n) => n + 1)}>
              {t("action.retry")}
            </Button>
          </div>
        ) : !got ? (
          <Delayed>
            <p role="status">{t("drill.loading")}</p>
          </Delayed>
        ) : (
          <>
            {sum !== null && (
              <p className="sv-line">
                <Mark tone={same ? "pass" : "fail"} />
                <span>
                  {t(same ? "drill.sum_same" : "drill.sum_differs", {
                    value: amount(locale, sum, at.type, at.places),
                    shown,
                  })}
                </span>
              </p>
            )}
            <DataTable table={without(got, Object.keys(at.params))} label={t("drill.title", { value: shown })} />
            {got.chain.length > 0 && (
              <section className="sv-section">
                <h3>{t("drill.chain")}</h3>
                <ol className="sv-rows sv-chain">
                  {[...got.chain].reverse().map((n) => (
                    <li key={n.name}>
                      <span>{n.label}</span>
                      <span className="sv-small">
                        {n.name}
                        {n.row_count !== null && `, ${t("drill.chain_rows", { rows: whole(locale, n.row_count) })}`}
                        {n.last_built_at && `, ${when(locale, n.last_built_at)}`}
                      </span>
                    </li>
                  ))}
                </ol>
              </section>
            )}
          </>
        )}
      </FocusTrap>
    </div>,
    document.body,
  );
}
