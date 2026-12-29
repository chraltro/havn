import { useEffect, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { amount, cell, difference, measured, when } from "../format";
import type { MovedAnswer } from "../types";
import DataTable from "./DataTable";
import Disclosure from "./Disclosure";

const AFTER_THE_PAGE_MS = 400;

/** Before, after and the difference, the largest first. */
function Lines({ moved }: { moved: MovedAnswer }) {
  const { locale, t } = useCopy();
  const gap = (before: number | null, after: number | null) => (before === null || after === null ? null : after - before);
  const columns = [
    ...moved.columns,
    { name: "_before", type: "DOUBLE", label: t("moved.before") },
    { name: "_after", type: "DOUBLE", label: t("moved.after") },
    { name: "_difference", type: "DOUBLE", label: t("moved.difference") },
  ];
  const rows = moved.rows.map((r) => [...r, gap(r[r.length - 2], r[r.length - 1])]);
  return (
    <>
      <DataTable table={{ columns, rows, row_count: rows.length, truncated: false }} label={t("moved.label", { title: moved.title })} />
      {moved.more > 0 && <p className="sv-small">{t("moved.more", { count: amount(locale, moved.more, "INTEGER", 0) })}</p>}
    </>
  );
}

/**
 * What is not as this reader saw it last, in one line that opens. Nothing when nothing has moved, except right after
 * an update (`updates` goes up): then it says so. With `brief` the first of several is told in the line itself.
 */
export default function Moved({ answers, updates = 0, brief, onFound }: { answers: string[]; updates?: number; brief?: boolean; onFound?: (count: number) => void }) {
  const { locale, t } = useCopy();
  const [found, setFound] = useState<{ moved: MovedAnswer[]; after: number } | null>(null);
  const names = answers.join("\n");
  useEffect(() => {
    if (!names) return;
    let here = true;
    const ask = () =>
      // A line that is only there to help says nothing when it cannot be read.
      simple.moved(names.split("\n"), updates > 0, locale).then(
        (got) => {
          if (!here) return;
          setFound({ moved: got.moved ?? [], after: updates });
          onFound?.(got.moved?.length ?? 0);
        },
        () => {},
      );
    // The page itself comes first.
    const later = setTimeout(ask, updates > 0 ? 0 : AFTER_THE_PAGE_MS);
    return () => {
      here = false;
      clearTimeout(later);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [names, updates, locale]);
  if (!found || found.after !== updates) return null;
  const { moved } = found;
  if (!moved.length) return updates > 0 ? <p role="status" className="sv-small" style={{ marginBottom: "var(--sv-3)" }}>{t("moved.none")}</p> : null;

  const said = (m: MovedAnswer) => {
    const [before, after] = m.total ?? [null, null];
    if (before !== null && after !== null) {
      const by = after - before;
      // Whole as the figure on the page is, unless that would hide what moved.
      const beside = Math.abs(by) < 1 ? [by] : [before, after];
      const say = (v: number) => measured(locale, v, m.unit, beside);
      return t("moved.total", { before: say(before), after: say(after), difference: difference(locale, by, beside, m.unit) });
    }
    const all = m.rows.length + m.more;
    const [name, was, now] = m.columns.length === 1 && m.rows.length ? m.rows[0] : [null, null, null];
    if (name !== null && typeof was === "number" && typeof now === "number") {
      const by = now - was;
      // A loss gets better or worse, and nobody has to work out what less of a minus is.
      const way = was < 0 || now < 0 ? (by > 0 ? "better" : "worse") : by > 0 ? "more_of" : "less";
      const size = Math.abs(by) < 1 ? by : Math.round(by);
      const one = t(`moved.${way}`, { name: cell(locale, name, m.columns[0]), when: than, amount: m.unit === "%" ? `${amount(locale, Math.abs(by), "DOUBLE", 2)} ${t("names.points")}` : measured(locale, Math.abs(size), m.unit, [size]) });
      return all > 1 ? t("moved.and_rows", { one, rows: all - 1 }) : `${one}.`;
    }
    return t(all === 1 ? "moved.one_row" : "moved.rows", { count: all });
  };
  const since = when(locale, moved[0].since);
  const than = since.startsWith(t("when.only_yesterday")) ? t("when.only_yesterday") : since;
  // A sentence that names what moved says itself since when.
  const line = (m: MovedAnswer, before = "") => {
    const one = m.total || m.columns.length !== 1 || !m.rows.length || m.rows[0].slice(1).some((v) => typeof v !== "number");
    return one ? `${t("moved.since", { when: since })} ${before}${said(m)}` : `${before}${said(m)}`;
  };
  if (answers.length === 1) {
    return moved[0].rows.length ? (
      <Disclosure label={line(moved[0])} words={{ open: t("moved.open"), close: t("moved.close") }}>
        <Lines moved={moved[0]} />
      </Disclosure>
    ) : (
      <p role="status">{line(moved[0])}</p>
    );
  }
  const [first] = moved;
  const several = brief
    ? `${line(first, first.total ? `${first.title}, ` : "")}${moved.length > 1 ? ` ${t("moved.and_answers", { answers: moved.length - 1 })}` : ""}`
    : null;
  return (
    <Disclosure label={several ?? t(moved.length === 1 ? "moved.one_answer" : "moved.answers", { count: moved.length, when: since })} words={{ open: t("moved.open"), close: t("moved.close") }}>
      {moved.map((m) => (
        <section key={m.slug}>
          <h3>{m.title}</h3>
          <p>{said(m)}</p>
          {m.rows.length > 0 && <Lines moved={m} />}
        </section>
      ))}
    </Disclosure>
  );
}
