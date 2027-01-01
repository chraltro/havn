import { useId, useState, type FormEvent } from "react";
import { calendarDate, dateFormat, TAG, type Locale } from "../../charts/format";
import TimeChart from "../../charts/TimeChart";
import { simple } from "../api";
import { useCopy } from "../context";
import { amount, dateText, withUnit } from "../format";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import DayField from "../parts/DayField";
import Disclosure from "../parts/Disclosure";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import WeekSheet, { Invoices } from "../parts/WeekSheet";
import { pageKey } from "../seen";
import type { Cash as Data } from "../sourceTypes";
import { typedAmount } from "../typedAmount";
import { useLoad } from "./useLoad";

interface PartProps {
  of: Data;
  say: (value: number) => string;
}

interface ChangeProps extends PartProps {
  onChange: (now: Data) => void;
}

/** An estimate in so few digits that it does not look like more than one: "57 000", "490 000". */
function rough(v: number): number {
  const step = 10 ** Math.max(0, Math.floor(Math.log10(Math.abs(v) || 1)) - 1);
  return Math.round(v / step) * step;
}

const dayAfter = (day: string) => new Date(calendarDate(day)!.getTime() + 86_400_000).toISOString().slice(0, 10);
/** "4.–10. jan.": the year goes without saying for weeks that are about to come. */
const weekText = (locale: Locale, { start, end }: { start: string; end: string }) =>
  dateFormat(TAG[locale], { day: "numeric", month: "short", timeZone: "UTC" }).formatRange(
    calendarDate(start)!,
    calendarDate(end)!,
  );

/** The lowest point of the weeks, which is what somebody comes here for, and whether it can be worse than that. */
function Verdict({ of, say }: PartProps) {
  const { locale, t } = useCopy();
  const { balance, miss } = of.lowest;
  const below = balance < 0;
  const near = !below && miss !== null && balance < miss;
  const week = weekText(locale, of.lowest);
  return (
    <p className="sv-line" role="status">
      <Mark tone={below || near ? "warn" : "pass"} />
      <span>
        {t(below ? "cash.below" : "cash.lowest", { week, value: say(rough(balance)) })}
        {near && ` ${t("cash.near", { miss: say(rough(miss)) })}`}
        <span className="sv-small sv-below">
          {t("cash.now", { day: dateText(locale, of.start), value: say(of.balance) })}
          {of.old && ` ${t("cash.old")}`}
        </span>
      </span>
    </p>
  );
}

function Weeks({ of, say }: PartProps) {
  const { locale, t } = useCopy();
  const [open, setOpen] = useState<number | null>(null);
  const named = (n: number) => weekText(locale, of.weeks[n]);
  return (
    <section className="sv-section">
      <h2>{t("cash.weeks")}</h2>
      <p className="sv-small">{t("cash.press")}</p>
      <ul className="sv-statement">
        {of.weeks.map((w, n) => (
          <li key={w.start} data-opens="" onClick={() => setOpen(n)}>
            <span>
              <button type="button" className="sv-textlink">
                {named(n)}
              </button>
              <span className="sv-small sv-below">{t("cash.in_out", { in: say(w.in), out: say(-w.out) })}</span>
            </span>
            <span className="sv-amount">{say(w.balance)}</span>
          </li>
        ))}
      </ul>
      {open !== null && <WeekSheet of={of.weeks[open]} name={named(open)} say={say} onClose={() => setOpen(null)} />}
    </section>
  );
}

/** What somebody knows is coming and the books do not. */
function Own({ of, say, onChange }: ChangeProps) {
  const { locale, t, why } = useCopy();
  const [error, setError] = useState<string | null>(null);
  const remove = (id: string) =>
    simple.removeCashLine(id, locale).then(
      (now) => {
        setError(null);
        onChange(now);
      },
      (e) => setError(why(e)),
    );
  if (!of.own.length) return null;
  return (
    <section className="sv-section">
      <h2>{t("cash.own")}</h2>
      <ul className="sv-statement">
        {of.own.map((x) => (
          <li key={x.id}>
            <span>
              {x.text}
              <span className="sv-small sv-below">
                {t("cash.own_line", { day: dateText(locale, x.day), who: x.created_by })}
              </span>
              {of.can_change && (
                <button
                  type="button"
                  className="sv-textlink sv-small"
                  aria-label={t("cash.remove_named", { name: x.text })}
                  onClick={() => remove(x.id)}
                >
                  {t("cash.remove")}
                </button>
              )}
            </span>
            <span className="sv-amount">{say(x.amount)}</span>
          </li>
        ))}
      </ul>
      {error && (
        <p className="sv-field-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

function Add({ onChange }: Pick<ChangeProps, "onChange">) {
  const { locale, t, why } = useCopy();
  const wrong = useId();
  const [text, setText] = useState("");
  const [typed, setTyped] = useState("");
  const [way, setWay] = useState("out");
  const [day, setDay] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (e: FormEvent) => {
    e.preventDefault();
    const value = typedAmount(typed);
    if (!text.trim() || !value || !day) return setError(t("cash.add_missing"));
    setBusy(true);
    setError(null);
    try {
      onChange(await simple.addCashLine({ text, day, amount: way === "out" ? -value : value }, locale));
      setText("");
      setTyped("");
      setDay("");
    } catch (e) {
      setError(why(e));
    }
    setBusy(false);
  };
  const ways = (["out", "in"] as const).map((id) => ({ id, label: t(`cash.way_${id}`) }));
  return (
    <form onSubmit={send} noValidate aria-describedby={error ? wrong : undefined}>
      <p className="sv-small">{t("cash.add_help")}</p>
      <Field field={{ name: "text", label: t("cash.add_text") }} value={text} onChange={setText} maxLength={200} />
      <Field
        field={{ name: "way", label: t("cash.add_way"), type: "select", required: true, options: ways }}
        value={way}
        onChange={setWay}
      />
      <Field
        field={{ name: "amount", label: t("cash.add_amount"), type: "number" }}
        value={typed}
        onChange={setTyped}
        maxLength={30}
      />
      <div className="sv-field">
        <DayField label={t("cash.add_day")} value={day} onChange={setDay} />
      </div>
      {error && (
        <p id={wrong} className="sv-field-error" role="alert">
          {error}
        </p>
      )}
      <Button type="submit" disabled={busy}>
        {t("cash.add_do")}
      </Button>
    </form>
  );
}

function How({ of, say }: PartProps) {
  const { t } = useCopy();
  const far = of.misses[of.misses.length - 1];
  return (
    <section className="sv-section">
      <h2>{t("cash.how")}</h2>
      <p>{t("cash.how_1")}</p>
      <p>{t("cash.how_2")}</p>
      <p>{t("cash.how_3")}</p>
      <p>
        {far
          ? t("cash.miss", { times: far.times, value: say(rough(far.amount)), weeks: far.weeks })
          : t("cash.no_miss")}
      </p>
      {of.given_up.rows.length > 0 && (
        <Disclosure label={t("cash.given_up", { value: say(of.given_up.sum) })}>
          <p className="sv-small">{t("cash.given_up_text")}</p>
          <Invoices of={of.given_up} label={t("cash.given_up", { value: say(of.given_up.sum) })} />
        </Disclosure>
      )}
    </section>
  );
}

/** The Monday of a week, which is how the chart knows which weeks follow one another. */
function monday(day: string): string {
  const d = calendarDate(day)!;
  return new Date(d.getTime() - ((d.getUTCDay() + 6) % 7) * 86_400_000).toISOString().slice(0, 10);
}

function Counted({ of, onChange }: { of: Data; onChange: (now: Data) => void }) {
  const { locale, t } = useCopy();
  const say = (v: number) => withUnit(locale, amount(locale, v, "DECIMAL", 0), of.unit);
  return (
    <>
      <Verdict of={of} say={say} />
      <div className="sv-section">
        <TimeChart
          points={of.weeks.map((w) => [monday(w.start), w.balance])}
          form="line"
          grain="week"
          unit={of.unit}
          marked={{ start: monday(of.lowest.start), end: dayAfter(of.lowest.end) }}
          name={t("cash.balance")}
          measure={t("cash.balance")}
          locale={locale}
        />
      </div>
      <Weeks of={of} say={say} />
      <Own of={of} say={say} onChange={onChange} />
      {of.can_change && (
        <Disclosure label={t("cash.add")}>
          <Add onChange={onChange} />
        </Disclosure>
      )}
      <How of={of} say={say} />
    </>
  );
}

/** What the bank account is likely to hold each of the next weeks. */
export default function Cash() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<Data>(() => simple.cash(locale), [locale], () => pageKey("cash", locale));
  const [changed, setChanged] = useState<{ from: Data; now: Data } | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const of = changed?.from === data ? changed.now : data;
  return (
    <div className="sv-page">
      <Heading name={t("cash.title")} />
      <p className="sv-lead">{t("cash.text")}</p>
      {of.problem ? (
        <p>
          {t(`cash.${of.problem}`)}{" "}
          {of.problem === "no_books" && (
            <Link className="sv-textlink" href="/simple/sources">
              {t("report.to_sources")}
            </Link>
          )}
        </p>
      ) : (
        <Counted of={of} onChange={(now) => setChanged({ from: data, now })} />
      )}
      <ActionBar>
        <ButtonLink href="/simple">{t("action.home")}</ButtonLink>
      </ActionBar>
    </div>
  );
}
