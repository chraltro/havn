import { nameOf, numberIn } from "./columns";
import { number, periodText, type Locale } from "./format";
import { formatNumber } from "./style";
import type { ChartConfig, Row } from "./types";
import { word } from "./words";
import "./charts.css";

interface Rule {
  op?: string;
  value?: number | string;
  color?: string;
}

const DAY = /^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}.*)?$/;
const dayText = (locale: Locale, v: string) => periodText(locale, v, /[T ](?!00:00)/.test(v) ? "hour" : "day");

const TEST: Record<string, (a: number, b: number) => boolean> = {
  ">": (a, b) => a > b,
  "<": (a, b) => a < b,
  ">=": (a, b) => a >= b,
  "<=": (a, b) => a <= b,
  "=": (a, b) => a === b,
};

/** What a saved KPI may say on top of what a chart may. */
export interface KpiConfig extends ChartConfig {
  value_column?: string;
  comparison_column?: string;
  /** The number stands alone, also when there is another beside it. */
  noComparison?: boolean;
  prefix?: string;
  suffix?: string;
  kpiValueFormat?: string;
  kpiDecimals?: number;
  kpiSubtitle?: string;
  kpiConditionalRules?: Rule[];
  _visual?: { columnDisplayNames?: Record<string, string> | null } | null;
}

const metRule = (look: KpiConfig, now: number | null) =>
  now === null ? undefined : look.kpiConditionalRules?.find((r) => numberIn(r.value) !== null && TEST[r.op ?? ""]?.(now, Number(r.value)));

/** The number the way its card writes it, and its colour. `usual` writes it where the card says nothing of how. */
export function kpiText(value: number, config: KpiConfig, locale: Locale, usual: (v: number) => string): { text: string; color?: string } {
  const asked = config.kpiValueFormat || (config.kpiDecimals !== undefined && config.kpiDecimals !== null);
  const written = asked ? formatNumber(value, config.kpiValueFormat || "auto", config.kpiDecimals ?? null, config.currency, locale) : usual(value);
  return { text: `${config.prefix ?? ""}${written}${config.suffix ?? ""}`, color: metRule(config, value)?.color };
}

/** One number from the first row, and how far it is from the one it is compared with. */
export default function Kpi({ columns, rows, config, locale = "en" }: { columns: string[]; rows: Row[]; config?: KpiConfig | null; locale?: Locale }) {
  if (!columns.length || !rows.length) return <p className="hv-chart hv-fill hv-empty">{word(locale, "no_data")}</p>;
  const look = config ?? {};
  const cell = (name: string | undefined) => (name && columns.includes(name) ? rows[0][columns.indexOf(name)] : undefined);
  // Left alone, a card is about the first number there is, and not the date before it, also when the number is missing.
  const numbered = rows[0].findIndex((v) => numberIn(v) !== null);
  const first = Math.max(0, numbered < 0 && DAY.test(String(rows[0][0])) ? rows[0].indexOf(null) : numbered);
  const value = cell(look.value_column) ?? rows[0][look.value_column && columns.includes(look.value_column) ? columns.indexOf(look.value_column) : first];
  const about = look.value_column && columns.includes(look.value_column) ? columns.indexOf(look.value_column) : first;
  const chosen = look.comparison_column && columns.includes(look.comparison_column) ? look.comparison_column : undefined;
  const against = look.noComparison ? undefined : chosen ?? (look.comparison_column ? undefined : columns.find((_, i) => i > about && numberIn(rows[0][i]) !== null));
  const before = cell(against);
  const [now, then] = [numberIn(value), numberIn(before)];
  const change = now !== null && then ? (now - then) / Math.abs(then) : null;
  const rule = metRule(look, now);
  const text = (v: unknown) => (v === null || v === undefined ? "\u2013" : DAY.test(String(v)) ? dayText(locale, String(v)) : formatNumber(v, look.kpiValueFormat || "auto", look.kpiDecimals ?? null, look.currency, locale));
  return (
    <div className="hv-chart hv-kpi">
      <p className="hv-kpi-value" style={rule?.color ? { color: rule.color } : undefined}>
        {look.prefix}
        {text(value)}
        {look.suffix}
      </p>
      {change !== null && (
        <p className={`hv-kpi-change${change > 0 ? " hv-up" : change < 0 ? " hv-down" : ""}`}>
          <span aria-hidden="true">{change > 0 ? "\u25B2 " : change < 0 ? "\u25BC " : ""}</span>
          {number(locale, change, { style: "percent", maximumFractionDigits: 1, signDisplay: "exceptZero" })}
        </p>
      )}
      {against && (
        <p>
          {word(locale, "against", { name: look._visual?.columnDisplayNames?.[against] || nameOf(against, locale) })}: {text(before)}
        </p>
      )}
      {look.kpiSubtitle && <p>{look.kpiSubtitle}</p>}
    </div>
  );
}
