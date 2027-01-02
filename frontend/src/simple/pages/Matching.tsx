import { useEffect, useState } from "react";
import Waiting from "../../Waiting";
import { simple } from "../api";
import { useCopy } from "../context";
import { amount, dateText, period, whole, withUnit } from "../format";
import { useNarrow } from "../motion";
import ActionBar from "../parts/ActionBar";
import { ButtonLink } from "../parts/Button";
import DataTable from "../parts/DataTable";
import Disclosure from "../parts/Disclosure";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import Statement from "../parts/Statement";
import VoucherSheet, { type VoucherAt } from "../parts/VoucherSheet";
import { navigate } from "../route";
import { pageKey } from "../seen";
import type { MatchRows, Matching as Data } from "../sourceTypes";
import type { Drill, Locale } from "../types";
import { useLoad } from "./useLoad";

interface Asked {
  left: string;
  right: string;
  month: string;
}

/** The two lists that were compared last in this browser, for somebody who comes back to the page. */
const LAST = "havn_lists";

function last(): { left: string; right: string } | null {
  try {
    const got = JSON.parse(localStorage.getItem(LAST) ?? "null");
    return typeof got?.left === "string" && typeof got?.right === "string" ? got : null;
  } catch {
    return null;
  }
}

function keep(left: string, right: string) {
  try {
    localStorage.setItem(LAST, JSON.stringify({ left, right }));
  } catch {
    // Not kept: the page opens on the lists it finds.
  }
}

/** On a phone the day in the other list stands in a line without a heading, and says itself what it is. */
function withOtherDay(of: MatchRows, locale: Locale): Drill {
  const at = of.columns.findIndex((c) => c.name === "right_day");
  const said = (v: unknown) => (v ? `${of.columns[at].label}: ${dateText(locale, String(v))}` : v);
  return {
    ...of,
    columns: of.columns.map((c, i) => (i === at ? { ...c, type: "VARCHAR" } : c)),
    rows: at < 0 ? of.rows : of.rows.map((r) => r.map((v, i) => (i === at ? said(v) : v))),
  } as unknown as Drill;
}

interface PartProps {
  title: string;
  text?: string;
  of: MatchRows;
  onVoucher: (at: VoucherAt) => void;
}

/** The rows that are one part of the difference. One with a voucher opens it. */
function Part({ title, text, of, onVoucher }: PartProps) {
  const { locale, t } = useCopy();
  const narrow = useNarrow();
  if (!of.rows.length) return null;
  const voucher = of.columns.findIndex((c) => c.name === "voucher_number");
  const opens = (row: any[]) => {
    const value = voucher >= 0 && row[voucher];
    return value ? () => onVoucher({ by: "voucher_number", value: String(value) }) : null;
  };
  const table = (
    <DataTable
      inFull
      table={of}
      label={title}
      canOpen={(row, column) => column === "voucher_number" && !!opens(row)}
      onOpen={(row) => opens(row)?.()}
      opensWords="voucher.show"
    />
  );
  return (
    <section className="sv-section">
      <h2>{title}</h2>
      {text && <p className="sv-small">{text}</p>}
      {narrow ? <Statement table={withOtherDay(of, locale)} places={2} also={["right_day"]} opens={opens} /> : table}
      {narrow && <Disclosure label={t("drill.all_columns")}>{table}</Disclosure>}
      {of.truncated && (
        <p className="sv-small">
          {t("moved_by.cut", { shown: whole(locale, of.rows.length), count: whole(locale, of.row_count) })}
        </p>
      )}
    </section>
  );
}

interface ResultProps {
  of: NonNullable<Data["result"]>;
  month: string;
  /** What the two lists are called. */
  left: string;
  right: string;
}

function Result({ of, month, left, right }: ResultProps) {
  const { locale, t } = useCopy();
  const [voucher, setVoucher] = useState<VoucherAt | null>(null);
  const say = (v: number) => withUnit(locale, amount(locale, v, "DECIMAL", 2), of.unit);
  const when = period(locale, `${month}-01`, "month");
  const parts = [
    { title: of.missing.right, rows: of.only_left, sum: of.only_left.sum },
    { title: of.missing.left, rows: of.only_right, sum: -of.only_right.sum },
    { title: t("match.later"), text: t("match.later_text"), rows: of.later, sum: of.later.sum },
    { title: t("match.uneven"), text: t("match.uneven_text"), rows: of.uneven, sum: of.uneven.sum },
  ].filter((p) => p.rows.row_count > 0);
  const equal = of.difference === 0;
  return (
    <section className="sv-section">
      <p className="sv-line" role="status">
        <Mark tone={equal && !parts.length ? "pass" : "warn"} />
        <span>
          {equal
            ? t(parts.length ? "match.evens_out" : "match.equal", { month: when })
            : t("match.differs", { value: say(Math.abs(of.difference)), month: when })}
          <span className="sv-small sv-below">{t("match.matched", { count: whole(locale, of.matched) })}</span>
        </span>
      </p>
      {(["left", "right"] as const).map(
        (side) =>
          of.ends[side] && (
            <p key={side} className="sv-small">
              {t("match.ends", { list: side === "left" ? left : right, day: dateText(locale, of.ends[side]) })}
            </p>
          ),
      )}
      {of.turned && <p className="sv-small">{t("match.turned")}</p>}
      <ul className="sv-statement">
        <li>
          <span>{left}</span>
          <span className="sv-amount">{say(of.left)}</span>
        </li>
        <li>
          <span>{right}</span>
          <span className="sv-amount">{say(of.right)}</span>
        </li>
        <li>
          <strong>{t("match.difference")}</strong>
          <strong className="sv-amount">{say(of.difference)}</strong>
        </li>
        {parts.map((p) => (
          <li key={p.title}>
            <span>
              {p.title}
              <span className="sv-small sv-below">{t("match.lines", { count: p.rows.row_count })}</span>
            </span>
            <span className="sv-amount">{say(p.sum)}</span>
          </li>
        ))}
      </ul>
      {parts.map((p) => (
        <Part key={p.title} title={p.title} text={p.text} of={p.rows} onVoucher={setVoucher} />
      ))}
      {voucher && <VoucherSheet at={voucher} onClose={() => setVoucher(null)} />}
    </section>
  );
}

/** What makes two lists of the same money differ: a bank statement and the books, or a shop's payouts and the bank. */
export default function Matching(asked: Asked) {
  const { locale, t } = useCopy();
  const [before] = useState(last);
  const own = !!(asked.left || asked.right);
  const left = own ? asked.left : (before?.left ?? "");
  const right = own ? asked.right : (before?.right ?? "");
  const { month } = asked;
  const { data, failure, reload } = useLoad<Data>(
    () => simple.matching(locale, left, right, month),
    [locale, left, right, month],
    () => pageKey(`matching ${JSON.stringify([left, right, month])}`, locale),
  );
  /** What was shown last: the choices stay on the page while others are compared. */
  const [shown, setShown] = useState<Data | null>(data);
  if (data && data !== shown) setShown(data);
  useEffect(() => {
    if (data?.result && !data.gone) keep(data.left!, data.right!);
  }, [data]);
  const on = data ?? shown;
  if (!on) return <LoadState failure={failure} retry={reload} />;
  const now = data
    ? { left: data.left ?? "", right: data.right ?? "", month: data.month ?? "" }
    : { left: left || (on.left ?? ""), right: right || (on.right ?? ""), month: month || (on.month ?? "") };
  const go = (to: Partial<Asked>) =>
    navigate(`/simple/matching?${new URLSearchParams({ ...now, ...to })}`, { replace: true });
  // A list that is chosen where the other one stands changes places with it.
  const pick = (side: "left" | "right", other: "left" | "right") => (id: string) =>
    go(id === now[other] ? { [side]: id, [other]: now[side] } : { [side]: id });
  const named = (id: string | null) => on.lists.find((x) => x.id === id)?.label ?? "";
  const months = on.months.map((m) => ({ id: m, label: period(locale, `${m}-01`, "month") }));
  return (
    <div className="sv-page">
      <Heading name={t("match.title")} />
      <p className="sv-lead">{t("match.text")}</p>
      {!on.left || on.lists.length < 2 ? (
        <p>
          {t("match.too_few")}{" "}
          <Link className="sv-textlink" href="/simple/sources">
            {t("report.to_sources")}
          </Link>
        </p>
      ) : (
        <>
          {(["left", "right"] as const).map((side) => (
            <Field
              key={side}
              field={{ name: side, label: t(`match.${side}`), type: "select", required: true, options: on.lists }}
              value={now[side]}
              onChange={pick(side, side === "left" ? "right" : "left")}
            />
          ))}
          {months.length > 0 && (
            <Field
              field={{ name: "month", label: t("match.month"), type: "select", required: true, options: months }}
              value={now.month}
              onChange={(v) => go({ month: v })}
            />
          )}
          {data?.gone && <p role="status">{t("match.gone")}</p>}
          {data && !data.right ? (
            <p role="status">{t("match.choose", { list: named(data.left) })}</p>
          ) : data?.result ? (
            <Result of={data.result} month={data.month!} left={named(data.left)} right={named(data.right)} />
          ) : data ? (
            <p role="status">
              {t(data.problem ? `match.${data.problem}` : "match.no_month", {
                month: data.month ? period(locale, `${data.month}-01`, "month") : "",
              })}
            </p>
          ) : failure ? (
            <LoadState failure={failure} retry={reload} />
          ) : (
            <Waiting label={t("match.comparing")} />
          )}
        </>
      )}
      <ActionBar>
        <ButtonLink href="/simple">{t("action.home")}</ButtonLink>
      </ActionBar>
    </div>
  );
}
