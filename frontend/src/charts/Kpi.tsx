import { useScale } from "./onPage";
import { nameOf, numberIn } from "./columns";
import { asText } from "./contrast";
import { number, periodText, type Locale } from "./format";
import { formatNumber, isPattern, scaledText } from "./style";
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
  /** The colour of the number where no rule gives it another. */
  kpiColor?: string | null;
  kpiAlign?: string | null;
  /** Costs, sick leave and the like: a rise is red and a fall is green. */
  lowIsGood?: boolean;
  /** How the change is said. Without it: points for a percentage, and per cent for everything else. */
  kpiChange?: "percent" | "points" | "difference" | null;
  _visual?: { columnDisplayNames?: Record<string, string> | null } | null;
}

const metRule = (look: KpiConfig, now: number | null) =>
  now === null ? undefined : look.kpiConditionalRules?.find((r) => numberIn(r.value) !== null && TEST[r.op ?? ""]?.(now, Number(r.value)));

/** The number the way its card writes it, and its colour. `usual` writes it where the card says nothing of how. */
export function kpiText(value: number, config: KpiConfig, locale: Locale, usual: (v: number) => string): { text: string; color?: string } {
  const asked = config.kpiValueFormat || config.displayUnits || (config.kpiDecimals !== undefined && config.kpiDecimals !== null);
  const written = asked ? formatNumber(value, config.kpiValueFormat || "auto", config.kpiDecimals ?? null, config.currency, locale, config.displayUnits) : usual(value);
  return { text: `${config.prefix ?? ""}${written}${config.suffix ?? ""}`, color: asText(metRule(config, value)?.color ?? config.kpiColor ?? undefined) };
}

const SHARE = /%|(^|[_ ])(prosent|percent|pct)([_ ]|$)/i;

/**
 * How many points a percentage moved: 40.7% to 34.5% is 6.2 points down, and not 15%. Undefined for a number that
 * is no percentage, null for one that can be read two ways: 0.4 is 40% to some and 0.4% to others.
 */
function pointsOf(now: number, then: number, look: KpiConfig, unit: string | null | undefined, name: string): number | null | undefined {
  if (look.kpiValueFormat === "percent" || (isPattern(look.kpiValueFormat) && /%/.test(String(look.kpiValueFormat).replace(/"[^"]*"|\\./g, "")))) return 100 * (now - then);
  if (unit === "%" || look.suffix?.trim() === "%") return now - then;
  if (!SHARE.test(name)) return undefined;
  return Math.max(Math.abs(now), Math.abs(then)) > 1 ? now - then : null;
}

/** One number from the first row, and how far it is from the one it is compared with. */
export default function Kpi({ columns, rows, config, unit, locale = "en" }: { columns: string[]; rows: Row[]; config?: KpiConfig | null; unit?: string | null; locale?: Locale }) {
  const scale = useScale(config?.textSize);
  if (!columns.length || !rows.length) return <p className="hv-chart hv-fill hv-empty">{word(locale, "no_data")}</p>;
  const look = config ?? {};
  const cell = (name: string | undefined) => (name && columns.includes(name) ? rows[0][columns.indexOf(name)] : undefined);
  // Left alone, a card is about the first number there is, and not the date before it, also when the number is missing.
  const numbered = rows[0].findIndex((v) => numberIn(v) !== null);
  const first = Math.max(0, numbered < 0 && DAY.test(String(rows[0][0])) ? rows[0].indexOf(null) : numbered);
  const value = cell(look.value_column) ?? rows[0][look.value_column && columns.includes(look.value_column) ? columns.indexOf(look.value_column) : first];
  const about = look.value_column && columns.includes(look.value_column) ? columns.indexOf(look.value_column) : first;
  const chosen = look.comparison_column && columns.includes(look.comparison_column) ? look.comparison_column : undefined;
  const against = look.noComparison ? undefined : chosen ?? (look.comparison_column ? undefined : columns.find((_, i) => i > about && numberIn(rows[0][i]) !== null) ?? columns.find((_, i) => i > about && rows[0][i] === null));
  const before = cell(against);
  const [now, then] = [numberIn(value), numberIn(before)];
  const change = now !== null && then ? (now - then) / Math.abs(then) : null;
  const both = now !== null && then !== null;
  const inPoints = both ? pointsOf(now, then, look, unit, `${columns[about]} ${look._visual?.columnDisplayNames?.[columns[about]] ?? ""}`) : undefined;
  // Points of a number nothing says is a percentage: it is as far as it moved.
  const points = !look.kpiChange ? inPoints : look.kpiChange === "points" && both ? (inPoints ?? now - then) : undefined;
  const plain = look.kpiChange === "difference" && both ? now - then : null;
  const moved = plain ?? (points === undefined ? change : points);
  const rule = metRule(look, now);
  const text = (v: unknown) => (v === null || v === undefined ? "\u2013" : DAY.test(String(v)) ? dayText(locale, String(v)) : formatNumber(v, look.kpiValueFormat || "auto", look.kpiDecimals ?? null, look.currency, locale, look.displayUnits));
  const color = rule?.color ?? look.kpiColor;
  const better = !moved ? "" : moved > 0 === !look.lowIsGood ? " hv-up" : " hv-down";
  // What is before and after the number is part of what it counts, and so of the one it is held against.
  const beside = then === null ? (before === null ? word(locale, "no_number") : text(before)) : `${look.prefix ?? ""}${text(before)}${look.suffix ?? ""}`;
  return (
    <div className={`hv-chart hv-kpi${look.kpiAlign === "left" || look.kpiAlign === "right" ? ` hv-kpi-${look.kpiAlign}` : ""}`} style={scaledText(scale)}>
      <p className="hv-kpi-value" style={color ? { color: asText(color) } : undefined}>
        {look.prefix}
        {text(value)}
        {look.suffix}
      </p>
      {moved !== null && (
        <p className={`hv-kpi-change${better}`}>
          <span aria-hidden="true">{moved > 0 ? "\u25B2 " : moved < 0 ? "\u25BC " : ""}</span>
          {plain !== null
            ? `${plain > 0 ? "+" : ""}${look.prefix ?? ""}${text(plain)}${look.suffix ?? ""}`
            : points === undefined
            ? number(locale, moved, { style: "percent", maximumFractionDigits: 1, signDisplay: "exceptZero" })
            : word(locale, "points", { value: number(locale, moved, { maximumFractionDigits: 1, signDisplay: "exceptZero" }) })}
        </p>
      )}
      {against && (
        <p>
          {word(locale, "against", { name: look._visual?.columnDisplayNames?.[against] || nameOf(against, locale) })}: {beside}
        </p>
      )}
      {look.kpiSubtitle && <p>{look.kpiSubtitle}</p>}
    </div>
  );
}
