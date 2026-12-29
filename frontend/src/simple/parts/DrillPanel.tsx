import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import { useCopy, useEngineerLink } from "../context";
import { amount, cell, when, whole } from "../format";
import { columnLabel } from "../strings";
import type { Drill, DrillParams, Locale } from "../types";
import Button from "./Button";
import DataTable from "./DataTable";
import Download from "./Download";
import Waiting from "../../Waiting";
import Mark from "./Mark";

export interface DrillAt {
  params: DrillParams;
  /** The metric the number is of, when it is not the first one. */
  of?: string;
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
  load: (params: DrillParams, skip?: number, of?: string) => Promise<Drill>;
  onClose: () => void;
}

/** The columns the panel's own heading already names say the same thing on every row. */
function without(table: Drill, names: string[]): Drill {
  const keep = table.columns.map((c, i) => (names.includes(c.name) ? -1 : i)).filter((i) => i >= 0);
  return { ...table, columns: keep.map((i) => table.columns[i]), rows: table.rows.map((r) => keep.map((i) => r[i])) };
}

/** The columns with one value on every row say it once, over the table: `[the table without them, "label: value" of each]`. */
function once(locale: Locale, table: Drill): [Drill, string] {
  const at = table.columns.map((c, i) => {
    const first = table.rows[0]?.[i];
    return table.rows.length > 2 && !c.adds && !c.hidden && first !== null && table.rows.every((r) => r[i] === first);
  });
  // Something has to be left to tell the rows apart by.
  if (!at.includes(true) || at.filter((same) => !same).length < 2) return [table, ""];
  const said = table.columns.flatMap((c, i) => (at[i] ? [`${columnLabel(locale, c.name, c.label)}: ${cell(locale, table.rows[0][i], c)}`] : []));
  return [without(table, table.columns.filter((_, i) => at[i]).map((c) => c.name)), said.join(", ")];
}

/** What a page can sort and look through without standing still. */
const MOST_ROWS = 10_000;

let sheets = 0;

export default function DrillPanel({ at, load, onClose }: Props) {
  const { locale, t, why } = useCopy();
  const engineer = useEngineerLink();
  const title = useId();
  const [got, setGot] = useState<Drill | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let stopped = false;
    setError(null);
    load(at.params, 0, at.of).then(
      (d) => !stopped && setGot(d),
      (e) => !stopped && setError(why(e)),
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

  const more = async () => {
    if (!got) return;
    const next = await load(at.params, got.rows.length, at.of);
    setGot({ ...got, rows: [...got.rows, ...next.rows], truncated: next.truncated });
  };

  const every = async (): Promise<Drill> => {
    if (!got) throw new Error("no rows");
    if (got.rows.length >= got.row_count) return got;
    const rows = [...got.rows];
    let last = got;
    while (rows.length < got.row_count && rows.length < MOST_ROWS) {
      last = await load(at.params, rows.length, at.of);
      if (!last.rows.length) break;
      rows.push(...last.rows);
    }
    const all = { ...got, rows, truncated: rows.length < got.row_count };
    setGot(all);
    return all;
  };

  const shown = amount(locale, at.value, at.type, at.places);
  const [table, everywhere] = got ? once(locale, without(got, Object.keys(at.params))) : [null, ""];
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
          <Waiting label={t("drill.loading")} />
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
            {got.opening && <p>{got.opening.text}</p>}
            {got.ages && <p>{got.ages}</p>}
            {!!got.parts?.length && (
              <dl className="sv-made-of" aria-label={t("drill.parts")}>
                {got.parts.map((p, i) => (
                  <div key={i}>
                    <dt>{p.rest ? t("drill.parts_rest", { count: p.rest }) : p.name ? columnLabel(locale, p.name, p.label ?? undefined) : p.label}</dt>
                    <dd>{whole(locale, p.value)}</dd>
                  </div>
                ))}
                <div>
                  <dt>{t("drill.parts_sum")}</dt>
                  <dd>{whole(locale, at.value)}</dd>
                </div>
              </dl>
            )}
            {sum === null && got.truncated && <p className="sv-small">{t("drill.not_added")}</p>}
            {everywhere && <p className="sv-small">{t("drill.every", { values: everywhere })}</p>}
            <DataTable
              inFull
              table={table!}
              label={t("drill.title", { value: shown })}
              asked={got.opening ? { top: got.opening.rows } : null}
              onMore={got.rows.length < got.row_count ? more : undefined}
              onAll={async () => void (await every())}
            />
            <Download
              title={[t("drill.title", { value: shown }), at.where].filter(Boolean).join(", ")}
              table={without(got, Object.keys(at.params))}
              about={[got.opening?.text, got.ages]}
              all={async () => without(await every(), Object.keys(at.params))}
            />
            {got.chain.length > 0 && (
              <section className="sv-section">
                <h3>{t("drill.chain")}</h3>
                <ol className="sv-rows sv-chain">
                  {[...got.chain].reverse().map((n) => (
                    <li key={n.name}>
                      <span>{n.words ?? n.label}</span>
                      <span className="sv-small">
                        {[
                          (engineer || !n.words) && n.name,
                          n.row_count !== null && t("drill.chain_rows", { rows: whole(locale, n.row_count) }),
                          n.last_built_at && when(locale, n.last_built_at),
                        ]
                          .filter(Boolean)
                          .join(", ")}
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
