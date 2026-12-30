import { measureOf } from "../../charts/measure";
import { useMemo, useState } from "react";
import TimeChart from "../../charts/TimeChart";
import { CountedIn } from "../../charts/Tooltip";
import { useCopy } from "../context";
import { measured, period, sentence, wordOf } from "../format";
import { ofOne, overTime } from "../chartLook";
import { columnLabel } from "../strings";
import { movedAt } from "../summary";
import type { Chart, Headline, Picture as PictureOf, Table } from "../types";
import Picture, { totalOfAll } from "./Picture";

/** With more days than this, a chart begins with the last ones. */
const MANY_DAYS = 92;
const DAYS_SHOWN = 31;

/**
 * The days a chart begins with. A day is read among the ones just before it, and years of days are a press away.
 * `periods` are in order, and `own` the one the figure is about.
 */
function useLastDays(periods: string[], own: string | null, grain: string | null) {
  const { t } = useCopy();
  const [all, setAll] = useState(false);
  const cut = grain === "day" && periods.length > MANY_DAYS;
  const last = periods.indexOf(own ?? "") + 1 || periods.length;
  const shown: [number, number] = cut && !all ? [Math.max(0, last - DAYS_SHOWN), last] : [0, periods.length];
  const more = cut && (
    <button type="button" className="sv-textlink sv-small" onClick={() => setAll(!all)}>
      {t(all ? "chart.last_days" : "chart.all_days", { count: all ? DAYS_SHOWN : periods.length })}
    </button>
  );
  return { from: shown[0], to: shown[1], more };
}

function OverTime({ headline, name, chart: chosen, measure }: { headline: Headline; name: string; chart: Chart | null | undefined; measure?: string }) {
  const { locale, t } = useCopy();
  const every = [...headline.periods].reverse();
  const { from, to, more } = useLastDays(every.map((p) => p[0]), headline.period, headline.grain);
  const points = every.slice(from, to);
  // The chart reads the period the figure above is about.
  const own = points.findIndex((p) => p[0] === headline.period);
  const against = useMemo(() => headline.budget?.deviates ? undefined : movedAt(locale, headline.periods, headline.grain, headline.unit), [locale, headline]);
  const [day, value] = points[own < 0 ? points.length - 1 : own];
  const next = own < 0 ? undefined : points[own + 1]?.[0].slice(0, 10);
  // Said for days, where an odd one makes the reader wonder whether something is missing.
  const said = headline.grain === "day" && points.length ? [["chart.gaps", points.filter((p) => p[1] === null).length], ["chart.below", points.filter((p) => (p[1] ?? 0) < 0).length]] as const : [];
  const chart = (
    <CountedIn.Provider value={wordOf(name, headline.unit, headline.type)}>
      <TimeChart
        points={points}
        form={overTime(chosen)}
        grain={headline.grain}
        unit={headline.unit}
        marked={{ start: day.slice(0, 10), end: next ?? "9999-12-31" }}
        name={name}
        config={ofOne(headline.look, headline.metric)}
        // The figure above has said it, when it is about the same period.
        caption={value === null || own >= 0 ? undefined : t("chart.at", { period: sentence(period(locale, day, headline.grain)), value: measured(locale, value, headline.unit) })}
        against={against}
        measure={measure}
        locale={locale}
      />
    </CountedIn.Provider>
  );
  const odd = said.filter(([, count]) => count > 0).map(([id, count]) => t(id, { count }));
  return (
    <>
      {chart}
      {odd.length > 0 && <p className="sv-small sv-tile-note">{odd.join(" ")}</p>}
      {more}
    </>
  );
}

/** Several numbers, a split, bars per name or shares, the way the server drew them. */
function Drawn({ headline, picture, name, measure }: { headline: Headline; picture: PictureOf; name: string; measure?: string }) {
  const { locale } = useCopy();
  const { periods } = headline;
  const days = picture.grain && !picture.split_grain ? picture.rows.map((r) => String(r[0]).slice(0, 10)) : [];
  const { from, to, more } = useLastDays(days, headline.period?.slice(0, 10) ?? null, picture.grain ?? null);
  const shown = useMemo(() => (more ? { ...picture, rows: picture.rows.slice(from, to) } : picture), [picture, from, to, !!more]);
  const own = periods.findIndex((p) => p[0] === headline.period);
  const at = periods[own];
  return (
    <>
      <Picture
        picture={shown}
        look={headline.look}
        name={name}
        marked={at && !picture.split ? { start: at[0].slice(0, 10), end: periods[own - 1]?.[0].slice(0, 10) ?? "9999-12-31" } : null}
        // Bars of an answer over time are of the figure's own period.
        caption={!picture.grain && !picture.split_grain && picture.series.length === 1 && headline.grain && headline.period ? sentence(period(locale, headline.period, headline.grain)) : undefined}
        height={picture.form === "pie" ? 260 : undefined}
        total={totalOfAll(headline.of, headline.value)}
        measure={measure}
      />
      {more}
    </>
  );
}

/** What the server drew the answer as: several numbers, a split, bars per name or shares; else its one number over time. */
export default function ResultChart({ headline, table, chart, title }: { headline: Headline | null; table: Table; chart: Chart | null; title?: string }) {
  const { locale } = useCopy();
  if (!headline) return null;
  const { picture, periods } = headline;
  const label = table.columns.find((c) => c.name === headline.metric)?.label;
  const name = columnLabel(locale, headline.metric, label);
  const measure = measureOf({ label: name, unit: headline.unit, title, unitSaid: !headline.opening && picture?.form !== "bars" && !picture?.split });
  if (picture) {
    // One bar alone has nothing to be held against.
    if (!picture.grain && picture.rows.length < 2) return null;
    return (
      <div className="sv-chart">
        <Drawn headline={headline} picture={picture} name={name} measure={measure} />
      </div>
    );
  }
  if (periods.length < 2 || periods.every((p) => p[1] === null)) return null;
  return (
    <div className="sv-chart">
      <OverTime headline={headline} name={name.toLowerCase()} chart={chart} measure={measure} />
    </div>
  );
}
