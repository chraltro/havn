import { useId, useState } from "react";
import { createPortal } from "react-dom";
import { periodText, spanText, type Locale } from "../../charts/format";
import { useCopy } from "../context";
import { BOOK_YEARS, DAYS, PERIODS, ROLLING, WITH_THIS_MONTH, type Period } from "../dashboards";
import { sentence } from "../format";
import { useNarrow } from "../motion";
import Button from "./Button";
import DayField from "./DayField";

const NAMED = [...PERIODS, ...ROLLING, ...BOOK_YEARS] as const;
const DAY = 86_400_000;
const OWN = "own";
const EACH = "each";
/** "2026-01-15_2026-03-31", both included. */
const DATES = /^(\d{4}-\d\d-\d\d)_(\d{4}-\d\d-\d\d)$/;

const dayAfter = (day: string) => new Date(Date.parse(day) + DAY).toISOString().slice(0, 10);
const dayBefore = (day: string) => new Date(Date.parse(day.slice(0, 10)) - DAY).toISOString().slice(0, 10);

/** A year, a quarter, a month or two dates in words. */
function dated(locale: Locale, id: string): string {
  const own = DATES.exec(id);
  if (own) return spanText(locale, own[1], dayAfter(own[2]));
  const quarter = /^(\d{4})-Q(\d)$/.exec(id);
  if (quarter) return periodText(locale, `${quarter[1]}-${String(Number(quarter[2]) * 3 - 2).padStart(2, "0")}-01`, "quarter");
  return id.length === 4 ? id : periodText(locale, `${id}-01`, "month");
}

/** What a period is called, from its id. */
export function usePeriodName(): (id: string) => string {
  const { locale, t } = useCopy();
  return (id) => (id === WITH_THIS_MONTH ? t("period.last12_now") : (NAMED as readonly string[]).includes(id) ? t(`period.${id as (typeof NAMED)[number]}`) : dated(locale, id));
}

/** The period's name with its dates, said once where they are the same. */
export function usePeriodSpan(): (period: Period) => string {
  const { locale } = useCopy();
  const name = usePeriodName();
  return ({ id, start, end }) => [name(id), start && end ? spanText(locale, start, end) : null].filter((x, i, all) => x && all.indexOf(x) === i).join(", ");
}

/** The month that is running, when there are numbers in it and the last twelve months are shown with or without it. */
export function runningMonth({ id, start, end, last }: Period): string | null {
  if (!end || !last || (id !== "last12" && id !== WITH_THIS_MONTH)) return null;
  const day = id === "last12" ? end : dayBefore(end);
  return start && last.slice(0, 7) >= day.slice(0, 7) ? day.slice(0, 7) : null;
}

interface Choice {
  period: Period;
  usual?: string;
  /** The reader has chosen, on a page where each answer else is of a time of its own. */
  mine?: boolean;
  onPick: (id: string) => void;
  onBack: () => void;
  /** Makes it the page's own, for somebody who may change the page. */
  onAll?: () => void;
}

/**
 * Says that the month that is running is left out of the last twelve, or that the period shown is the reader's own.
 * One press for the other. Nothing when there is nothing to say.
 */
export function OwnChoice({ period, usual, mine, onPick, onBack, onAll }: Choice) {
  const { locale, t } = useCopy();
  const name = usePeriodName();
  const running = runningMonth(period);
  // "Yesterday" does not say which day that is.
  const dates = ([...ROLLING, ...BOOK_YEARS] as readonly string[]).includes(period.id) && period.start && period.end ? spanText(locale, period.start, period.end) : null;
  const month = running && periodText(locale, `${running}-01`, "month").split(" ")[0];
  const own = mine || !!usual && period.id !== usual && !(month && usual === "last12");
  if (!month && !own && !dates) return null;
  const whole = period.id === "last12";
  return (
    <p className="sv-own-choice sv-small">
      {dates && <>{sentence(dates)}. </>}
      {month && (
        <>
          {sentence(t(whole ? "period.without_now" : "period.with_now", { month }))}{" "}
          <button type="button" className="sv-textlink sv-noprint" onClick={() => onPick(whole ? WITH_THIS_MONTH : "last12")}>
            {t(whole ? "period.add_now" : "period.drop_now", { month })}
          </button>{" "}
        </>
      )}
      {own && (
        <span className="sv-noprint">
          {t("period.yours")}{" "}
          {onAll && (
            <>
              <button type="button" className="sv-textlink" onClick={onAll}>
                {t("period.to_all")}
              </button>{" "}
            </>
          )}
          <button type="button" className="sv-textlink" onClick={onBack}>
            {mine ? t("period.back_own") : t("period.back_to", { period: name(usual!) })}
          </button>
        </span>
      )}
    </p>
  );
}

interface Props {
  period: Period;
  /** The one just chosen, while its numbers are on their way. */
  chosen: string;
  /** Nobody has chosen, and each answer is of the time it was asked about. */
  own?: boolean;
  onPick: (id: string) => void;
  /** Nothing is said beside the list, so the list itself has the last twelve months with the month that is running. */
  quiet?: boolean;
  /** Back to the period each answer has itself, as a choice in the list. */
  onOwn?: () => void;
  /** The list stands here and not on the page, which has only the dates of one's own; null while there is no room for it. */
  slot?: HTMLElement | null;
}

/** Two dates of the reader's own. They start as what is shown now, up to the last day there are numbers for. */
function OwnDates({ period, chosen, onPick, short }: Props & { short?: boolean }) {
  const { t } = useCopy();
  const id = useId();
  const own = DATES.exec(chosen);
  const [from, setFrom] = useState(own?.[1] ?? (period.start ?? period.first ?? "").slice(0, 10));
  const last = (period.last ?? "").slice(0, 10);
  // The first of a month is how a whole month is written.
  const partly = last >= from && !last.endsWith("-01");
  const end = period.end ? dayBefore(period.end) : last;
  const [to, setTo] = useState(own?.[2] ?? (partly && last < end ? last : end));
  const wrong = !!from && !!to && to < from;
  return (
    <form
      className="sv-own-dates"
      onSubmit={(e) => {
        e.preventDefault();
        if (from && to && !wrong) onPick(`${from}_${to}`);
      }}
    >
      <DayField label={t("period.from")} value={from} onChange={setFrom} />
      <DayField label={t("period.to")} value={to} aria-invalid={wrong || undefined} aria-describedby={wrong ? id : undefined} onChange={setTo} />
      <Button small type="submit" disabled={!from || !to || wrong}>
        {t(short ? "period.show_short" : "period.show")}
      </Button>
      {wrong && (
        <p id={id} className="sv-small" role="alert">
          {t("period.wrong")}
        </p>
      )}
    </form>
  );
}

/**
 * One period for every tile: the usual ones at hand, and any year, quarter, month or dates behind one choice.
 * On a phone it is one choice that names the period shown, so that it takes one line.
 */
export default function PeriodPicker({ period, chosen: given, own: itself, onPick, quiet, onOwn, slot }: Props) {
  // With the running month or without it, it is the last twelve months; the line below says which, where there is one.
  const chosen = given === WITH_THIS_MONTH && !quiet ? "last12" : given;
  const running = quiet && (given === WITH_THIS_MONTH || !!runningMonth(period));
  const { t } = useCopy();
  const name = usePeriodName();
  const narrow = useNarrow();
  const usual = !itself && (PERIODS as readonly string[]).includes(chosen);
  const own = DATES.test(chosen);
  const [open, setOpen] = useState(own);
  const groups: { label: string; ids: readonly string[] }[] = [
    { label: t("period.days"), ids: DAYS },
    { label: t("period.years"), ids: [...(period.book_years ?? []), ...period.years] },
    { label: t("period.quarters"), ids: period.quarters },
    { label: t("period.months"), ids: ["this_month", "last_month", ...period.months] },
  ].filter((g) => g.ids.length);
  // A period from an earlier visit may have left the data since.
  const gone = !usual && !itself && !own && chosen !== WITH_THIS_MONTH && !groups.some((g) => g.ids.includes(chosen));
  const pick = (id: string) => {
    setOpen(id === OWN);
    if (id === EACH) onOwn?.();
    else if (id !== OWN) onPick(id);
  };
  const rest = (
    <>
      {gone && <option value={chosen}>{name(chosen)}</option>}
      {running && <option value={WITH_THIS_MONTH}>{name(WITH_THIS_MONTH)}</option>}
      <option value={OWN}>{t("period.own")}</option>
      {onOwn && !itself && <option value={EACH}>{t("period.each_own")}</option>}
      {groups.map((g) => (
        <optgroup key={g.label} label={g.label}>
          {g.ids.map((id) => (
            <option key={id} value={id}>
              {name(id)}
            </option>
          ))}
        </optgroup>
      ))}
    </>
  );
  if (narrow || slot !== undefined) {
    const list = (
        <select className="sv-btn sv-btn-row" aria-label={t("period.label")} data-on="" value={open ? OWN : itself ? "" : chosen} onChange={(e) => pick(e.target.value)}>
          {itself && <option value="">{t("period.each_own")}</option>}
          {PERIODS.map((id) => (
            <option key={id} value={id}>
              {t(`period.${id}`)}
            </option>
          ))}
          {rest}
        </select>
    );
    return (
      <div className="sv-periods sv-periods-one">
        {slot === undefined
          ? list
          : slot &&
            createPortal(
              <label className="hb-period">
                <span aria-hidden>{open ? t("period.own") : itself ? t("period.each_own") : name(chosen)}</span>
                {list}
              </label>,
              slot,
            )}
        {open && <OwnDates key={period.id} period={period} chosen={chosen} onPick={onPick} short />}
      </div>
    );
  }
  return (
    <div className="sv-periods" role="group" aria-label={t("period.label")}>
      {PERIODS.map((id) => (
        <button key={id} type="button" className="sv-btn sv-btn-row" aria-pressed={!open && !itself && chosen === id} onClick={() => pick(id)}>
          {t(`period.${id}`)}
        </button>
      ))}
      <select
        className="sv-btn sv-btn-row"
        aria-label={t("period.other")}
        data-on={open || !(usual || itself) ? "" : undefined}
        value={open ? OWN : usual || itself ? "" : chosen}
        onChange={(e) => e.target.value && pick(e.target.value)}
      >
        <option value="" disabled hidden>
          {t(itself ? "period.each_own" : "period.other")}
        </option>
        {rest}
      </select>
      {open && <OwnDates key={period.id} period={period} chosen={chosen} onPick={onPick} />}
    </div>
  );
}
