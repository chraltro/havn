import { numberIn } from "./columns";
import { number, type Locale } from "./format";
import { formatNumber } from "./style";
import type { ChartConfig, Row } from "./types";
import { word } from "./words";
import "./charts.css";

interface Rule {
  op?: string;
  value?: number | string;
  color?: string;
}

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
  prefix?: string;
  suffix?: string;
  kpiValueFormat?: string;
  kpiDecimals?: number;
  kpiSubtitle?: string;
  kpiConditionalRules?: Rule[];
}

/** One number from the first row, and how far it is from the one it is compared with. */
export default function Kpi({ columns, rows, config, locale = "en" }: { columns: string[]; rows: Row[]; config?: KpiConfig | null; locale?: Locale }) {
  if (!columns.length || !rows.length) return <p className="hv-chart hv-fill hv-empty">{word(locale, "no_data")}</p>;
  const look = config ?? {};
  const cell = (name: string | undefined) => (name && columns.includes(name) ? rows[0][columns.indexOf(name)] : undefined);
  const value = cell(look.value_column || columns[0]) ?? rows[0][look.value_column && columns.includes(look.value_column) ? columns.indexOf(look.value_column) : 0];
  const against = look.comparison_column || columns[1];
  const before = cell(against);
  const [now, then] = [numberIn(value), numberIn(before)];
  const change = now !== null && then ? (now - then) / Math.abs(then) : null;
  const rule = now === null ? undefined : look.kpiConditionalRules?.find((r) => numberIn(r.value) !== null && TEST[r.op ?? ""]?.(now, Number(r.value)));
  const text = (v: unknown) => (v === null || v === undefined ? "\u2013" : formatNumber(v, look.kpiValueFormat || "auto", look.kpiDecimals ?? null, look.currency, locale));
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
          {word(locale, "against", { name: against })}: {text(before)}
        </p>
      )}
      {look.kpiSubtitle && <p>{look.kpiSubtitle}</p>}
    </div>
  );
}
