import { useEffect, useId, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import { copyText } from "../../clipboard";
import { usePrinting } from "../../charts/usePrinting";
import { useCopy } from "../context";
import { amount, cell, dateText, decimals, isNumeric, when, whole, withUnit } from "../format";
import { columnLabel } from "../strings";
import type { Check, Drill, DrillParams, Locale } from "../types";
import { useNarrow } from "../motion";
import { useBackCloses } from "../useBackCloses";
import Button from "./Button";
import DataTable from "./DataTable";
import Download from "./Download";
import Waiting from "../../Waiting";
import Disclosure from "./Disclosure";
import Link from "./Link";
import Mark from "./Mark";
import { Lines } from "./Method";
import Statement, { told } from "./Statement";
import VoucherSheet, { type VoucherAt } from "./VoucherSheet";
import Way from "./Way";

export interface DrillAt {
  params: DrillParams;
  /** The metric the number is of, when it is not the first one. */
  of?: string;
  value: number;
  /** The number's column type: a count has no decimals. */
  type?: string;
  /** What it counts: its unit, or the word for it where it has none. */
  unit?: string | null;
  word?: string | null;
  /** The decimals it has in the table it was pressed in. */
  places?: number;
  /** The parameters in words: "november 2026, Aasen Landskap AS". */
  where: string;
}

interface Props {
  at: DrillAt;
  load: (params: DrillParams, skip?: number, of?: string) => Promise<Drill>;
  onClose: () => void;
  /** Where this very number opens again, for a link to it. */
  address?: string;
}

/** The columns the panel's own heading already names say the same thing on every row. */
function without(table: Drill, names: string[]): Drill {
  const keep = table.columns.map((c, i) => (names.includes(c.name) ? -1 : i)).filter((i) => i >= 0);
  return { ...table, columns: keep.map((i) => table.columns[i]), rows: table.rows.map((r) => keep.map((i) => r[i])) };
}

/** The columns with one value on every row say it once, and one of nothing but zeros is another number's and says nothing, over the table: `[the table without them, "label: value" of each]`. */
function once(locale: Locale, table: Drill): [Drill, string] {
  const at = table.columns.map((c, i) => {
    const first = table.rows[0]?.[i];
    return table.rows.length > 2 && !c.adds && !c.hidden && !table.leads?.includes(c.name) && first !== null && table.rows.every((r) => r[i] === first);
  });
  // Something has to be left to tell the rows apart by.
  if (!at.includes(true) || at.filter((same) => !same).length < 2) return [table, ""];
  const said = table.columns.flatMap((c, i) => (at[i] && !(isNumeric(c.type) && Number(table.rows[0][i]) === 0) ? [`${columnLabel(locale, c.name, c.label)}: ${cell(locale, table.rows[0][i], c)}`] : []));
  return [without(table, table.columns.filter((_, i) => at[i]).map((c) => c.name)), said.join(", ")];
}

/** On a phone the column the number is made of stands beside the first one, and not past the edge. */
function amountNext(table: Drill): Drill {
  const from = table.columns.findIndex((c) => (table.made?.column ? c.name === table.made.column : c.adds));
  if (from < 2) return table;
  const move = <T,>(row: T[]): T[] => [row[0], row[from], ...row.slice(1, from), ...row.slice(from + 1)];
  return { ...table, columns: move(table.columns), rows: table.rows.map(move) };
}

/** What the other answers say of the name that was pressed, and the names that may be the same one. */
function About({ of }: { of: NonNullable<Drill["about"]> }) {
  const { locale, t } = useCopy();
  return (
    <section className="sv-about">
      <h3>{t("drill.about", { name: of.name })}</h3>
      {of.like.map((l) => (
        <p key={l.name} className="sv-small">
          {l.value !== null && of.column ? t("drill.like_value", { name: l.name, value: withUnit(locale, cell(locale, l.value, of.column), of.column.unit) }) : t("drill.like", { name: l.name })}
        </p>
      ))}
      {of.numbers.map((n) => (
        <dl key={n.slug} className="sv-made-of">
          {n.columns.map((c, i) => n.row[i] !== null && (
            <div key={c.name}>
              <dt>{columnLabel(locale, c.name, c.label)}</dt>
              <dd>{withUnit(locale, cell(locale, n.row[i], c), c.unit)}</dd>
            </div>
          ))}
          <div className="sv-about-from">
            <dt>
              <Link href={`/simple/answers/${encodeURIComponent(n.slug)}`}>{n.as_of ? t("drill.about_day", { title: n.title, date: dateText(locale, n.as_of) }) : n.title}</Link>
            </dt>
          </div>
        </dl>
      ))}
    </section>
  );
}

/** What a page can sort and look through without standing still. */
const MOST_ROWS = 10_000;
/** What is loaded for the paper, where the screen has fewer. */
const PRINTED = 1000;

export default function DrillPanel({ at, load, onClose, address }: Props) {
  const { locale, t, why } = useCopy();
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
  }, [at, attempt, load, why]);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("sv-locked");
    return () => root.classList.remove("sv-locked");
  }, []);

  // The phone's Back closes the sheet, as it closes anything that came up over a page.
  useBackCloses(true, onClose);
  // The place in the history that the sheet was given has its address, so that the browser's own ways to send a page work too.
  useEffect(() => {
    if (address) window.history.replaceState(window.history.state, "", address);
  }, [address]);
  const printing = usePrinting();
  const [voucher, setVoucher] = useState<VoucherAt | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);

  const more = async () => {
    if (!got) return;
    const next = await load(at.params, got.rows.length, at.of);
    setGot({ ...got, rows: [...got.rows, ...next.rows], truncated: next.truncated });
  };

  const every = async (): Promise<Drill> => {
    if (!got) throw new Error("no rows");
    if (got.rows.length >= got.row_count) return got;
    const rows = [...got.rows];
    while (rows.length < got.row_count && rows.length < MOST_ROWS) {
      const last = await load(at.params, rows.length, at.of);
      if (!last.rows.length) break;
      rows.push(...last.rows);
    }
    const all = { ...got, rows, truncated: rows.length < got.row_count };
    setGot(all);
    return all;
  };

  const print = async () => {
    // A thousand rows are some twenty pages. The paper says how many of them it has.
    if (got && got.rows.length < got.row_count && got.row_count <= PRINTED) await every().catch(() => null);
    setTimeout(() => window.print(), 0);
  };

  const [cents, setCents] = useState(false);
  // In full only where the difference would not be seen otherwise, or on request.
  const sum = got?.aggregate_value ?? null;
  // A share that was rounded in its own table is the same as the one the rows give when both are written alike.
  const same = sum !== null && (Math.abs(sum - at.value) < 0.005 || (at.places !== 0 && amount(locale, sum, at.type, at.places) === amount(locale, at.value, at.type, at.places)));
  const places = cents || (sum !== null && !same) ? decimals([at.value], at.type) : at.places;
  const say = (v: number, to = places) => withUnit(locale, amount(locale, v, at.type, to), at.unit, at.word);
  const shown = say(at.value);
  const made = got?.made;
  /** The name of a column the number is made of, as it stands inside a sentence. */
  const mid = (name?: string | null) => {
    const said = columnLabel(locale, name ?? "", got?.columns.find((c) => c.name === name)?.label).replace(/\s*\([^)]*\)$/, "");
    return /^.\p{Lu}/u.test(said) ? said : said.charAt(0).toLowerCase() + said.slice(1);
  };
  const how = made ? t(`drill.made_${made.how}`, { column: mid(made.column), per: mid(made.per) }) : t("drill.sum_same");
  const name = t("drill.of", { value: shown });
  const less = !!got?.parts?.some((p) => p.value < 0);
  const narrow = useNarrow();
  const said = Object.keys(at.params);
  const [found, everywhere] = got ? once(locale, without(got, said)) : [null, ""];
  const table = found && narrow ? amountNext(found) : found;
  const bare = got && without(got, said);
  const listed = narrow && bare && !!bare.rows.length && !!told(bare);
  const adds = sum !== null && !((got?.saved || got?.steps) && same) && (
    <p className="sv-line">
      <Mark tone={same ? "pass" : "fail"} />
      <span>{same ? how : t(got?.steps ? "drill.now" : "drill.sum_differs", { value: say(sum), shown })}</span>
    </p>
  );
  /** The voucher a value in the rows belongs to. */
  const lead = got?.leads?.find((name) => bare?.columns.some((c) => c.name === name && !c.hidden));
  const leadOf = (of: Drill, row: unknown[]) => {
    const value = lead ? row[of.columns.findIndex((c) => c.name === lead)] : null;
    return value === null || value === undefined || value === "" ? null : () => setVoucher({ by: lead!.toLowerCase(), value: String(value) });
  };
  const keep = (
    <>
      <Button kind="quiet" small onClick={() => void print()}>
        {t("drill.print")}
      </Button>
      {address && (
        <Button kind="quiet" small onClick={async () => setCopied(await copyText(new URL(address, window.location.href).href))}>
          {t("drill.link")}
        </Button>
      )}
      {copied !== null && (
        <span className="sv-small" role="status">
          {t(copied ? "drill.link_copied" : "drill.link_shown")}
        </span>
      )}
    </>
  );
  const loaded = got?.loaded ?? [];
  const checked = (c: Check) => (
    <p key={c.id} className="sv-line sv-loaded">
      <Mark tone={c.status} />
      <span>{c.detail ?? c.label}</span>
    </p>
  );
  const sql = got?.sql && <pre className="sv-code" aria-label="SQL" tabIndex={0}>{got.sql}</pre>;
  const apart = (whole: ReactNode) => (listed ? <Disclosure label={t("drill.all_columns")} print>{whole}</Disclosure> : whole);
  return createPortal(
    <div className="sv sv-shade sv-shade-page" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <FocusTrap className="sv-sheet" labelledBy={title} onEscape={onClose} style={undefined} onClick={undefined}>
        <header className="sv-sheet-head">
          <div>
            <h2 id={title}>{t("drill.title")}</h2>
            <p>{at.where ? `${at.where}: ${shown}` : shown}</p>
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
            {got.steps && (got.steps.length > 1 ? <Lines title={t("plan.steps")} lines={got.steps} numbered /> : <p>{got.steps[0]}</p>)}
            {got.steps && sql}
            {got.saved && !got.steps && (
              <p className="sv-line sv-note">
                <Mark tone="warn" />
                <span>{t("drill.saved")}</span>
              </p>
            )}
            {!same && adds}
            {got.repeated && (
              <p className="sv-line sv-note">
                <Mark tone="warn" />
                <span>{got.repeated}</span>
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
                  <dt>{t(less ? "drill.parts_left" : "drill.parts_sum")}</dt>
                  <dd>{whole(locale, at.value)}</dd>
                </div>
              </dl>
            )}
            {same && adds}
            {sum === null && got.truncated && <p className="sv-small">{t("drill.not_added")}</p>}
            {everywhere && <p className="sv-small">{t("drill.every", { values: everywhere })}</p>}
            {/* What agrees is said with how it was worked out. */}
            {loaded.filter((c) => c.status !== "pass").map(checked)}
            {got.about && <About of={got.about} />}
            {!got.steps && (
              <>
                {listed && (
                  <div className="sv-noprint">
                    <Statement table={bare} places={places ?? 0} onMore={got.rows.length < got.row_count ? more : undefined} opens={(row) => leadOf(bare, row)} />
                  </div>
                )}
                {apart(<DataTable
                  inFull
                  printed={printing || undefined}
                  rounded={!cents}
                  canOpen={(row, column) => column === lead && !!leadOf(table!, row)}
                  onOpen={(row) => leadOf(table!, row)?.()}
                  opensWords="voucher.show"
                  tools={
                    <label className="sv-check">
                      <input type="checkbox" checked={cents} onChange={(e) => setCents(e.target.checked)} /> {t("drill.cents")}
                    </label>
                  }
                  table={table!}
                  label={name}
                  asked={got.opening ? { top: got.opening.rows } : null}
                  onMore={got.rows.length < got.row_count ? more : undefined}
                  onAll={async () => void (await every())}
                />)}
                <Download
                  title={[name, at.where].filter(Boolean).join(", ")}
                  table={bare!}
                  about={[got.saved ? t("drill.saved") : null, got.repeated, got.opening?.text, got.ages]}
                  all={async () => without(await every(), said)}
                >
                  {keep}
                </Download>
              </>
            )}
            {got.rows.length < got.row_count && <p className="sv-small sv-printonly">{t("drill.printed", { shown: whole(locale, got.rows.length), count: whole(locale, got.row_count) })}</p>}
            {got.steps && <p className="sv-after-table sv-noprint">{keep}</p>}
            {(!got.steps || got.chain.length > 0) && (
              <Disclosure label={t("answer.how")} print>
                {!got.steps && ((got.how?.length ?? 0) > 1 ? <Lines title="" lines={got.how} numbered /> : got.how?.[0] && <p>{got.how[0]}</p>)}
                {!got.steps && sql}
                {loaded.filter((c) => c.status === "pass").map(checked)}
                {got.loaded_at && <p className="sv-small">{t("drill.loaded", { when: when(locale, got.loaded_at) })}</p>}
                {got.chain.length > 0 && (
                  <section className="sv-section">
                    <h3>{t("drill.chain")}</h3>
                    <Way chain={got.chain} number={[at.where, shown].filter(Boolean).join(": ")} />
                  </section>
                )}
              </Disclosure>
            )}
          </>
        )}
        {voucher && <VoucherSheet at={voucher} onClose={() => setVoucher(null)} />}
      </FocusTrap>
    </div>,
    document.body,
  );
}
