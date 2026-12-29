import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { dateText } from "../format";
import type { Locale, Report, ReportSchedule as Schedule } from "../types";
import { Wake } from "./Asleep";
import Button from "./Button";

const clock = (locale: Locale, hour: number) => `${String(hour).padStart(2, "0")}${locale === "nb" ? "." : ":"}00`;
/** The date of the next run where the job runs: its hour is said already, and the reader's own clock may be another. */
function dateOf(at: string, day: number): string {
  const days = [0, 1, -1].map((off) => new Date(new Date(at).getTime() + off * 86_400_000));
  return (days.find((d) => d.getUTCDate() === day) ?? days[0]).toISOString().slice(0, 10);
}
const upTo = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => from + i);

export function ScheduleText({ schedule: s }: { schedule: Schedule }) {
  const { locale, t } = useCopy();
  const values = { day: s.day, hour: clock(locale, s.hour) };
  return (
    <>
      {t(s.period_kind === "quarter" ? "auto.quarter" : "auto.month", values)}.{" "}
      {!s.next_run_at ? t("auto.off") : s.scheduler_runs ? t("auto.next", { when: dateText(locale, dateOf(s.next_run_at, s.day)) }) : t("auto.asleep")}
    </>
  );
}

/** Have the next report drafted by a job, or stop it. */
export default function ReportSchedule({ report, onChange }: { report: Report; onChange: () => Promise<void> }) {
  const { locale, t, why } = useCopy();
  const [day, setDay] = useState(10);
  const [hour, setHour] = useState(6);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const run = async (what: () => Promise<unknown>) => {
    setBusy(true);
    setProblem(null);
    try {
      await what();
      await onChange();
    } catch (e) {
      setProblem(why(e));
    } finally {
      setBusy(false);
    }
  };
  const { schedule } = report;
  return (
    <section className="sv-section sv-noprint">
      <h2>{t("auto.title")}</h2>
      <p>{t("auto.text")}</p>
      {schedule?.next_run_at && !schedule.scheduler_runs && <Wake />}
      {schedule ? (
        <ul className="sv-rows sv-open">
          <li>
            <span>
              <ScheduleText schedule={schedule} />
            </span>
            <Button small disabled={busy} aria-label={t("auto.stop_named", { title: schedule.title })} onClick={() => run(() => simple.deleteSchedule(schedule.id))}>
              {t("auto.stop")}
            </Button>
          </li>
        </ul>
      ) : (
        <div className="sv-inline">
          <div className="sv-field">
            <label htmlFor="sv-auto-day">{t("auto.day")}</label>
            <select id="sv-auto-day" value={day} disabled={busy} onChange={(e) => setDay(+e.target.value)}>
              {upTo(1, 28).map((d) => (
                <option key={d} value={d}>
                  {locale === "nb" ? `${d}.` : d}
                </option>
              ))}
            </select>
          </div>
          <div className="sv-field">
            <label htmlFor="sv-auto-hour">{t("auto.hour")}</label>
            <select id="sv-auto-hour" value={hour} disabled={busy} onChange={(e) => setHour(+e.target.value)}>
              {upTo(0, 23).map((h) => (
                <option key={h} value={h}>
                  {clock(locale, h)}
                </option>
              ))}
            </select>
          </div>
          <Button disabled={busy} onClick={() => run(() => simple.scheduleReport(report.id, day, hour))}>
            {t("auto.save")}
          </Button>
        </div>
      )}
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </section>
  );
}
