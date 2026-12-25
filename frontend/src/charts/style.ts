import type { CSSProperties } from "react";
import { axisText, number, valueText, type Locale } from "./format";
import type { ChartConfig } from "./types";

/*
 * The colours of a chart with several series, in the order they are given out.
 * Neighbours stay apart for colour-blind readers and every one has 3:1 against
 * the page, in light and in dark; charts.css holds the pairs as --hv-1 to
 * --hv-8. engine/dashboards/style.py has the light ones for e-mailed reports,
 * and tests/test_chart_style.py keeps the three in step.
 */
export const LIGHT = ["#17907a", "#d95a1a", "#257de0", "#a97a00", "#d8528f", "#4d8b12", "#7a4fd8", "#c93a3a"];
export const DARK = ["#1fae93", "#e76624", "#338ced", "#d28e05", "#e24d8b", "#6fa82a", "#9887ef", "#eb6263"];

/** Palettes a saved chart may name. `default` is the set above. */
export const PALETTES: Record<string, string[]> = {
  default: LIGHT.map((_, i) => `var(--hv-${i + 1})`),
  colorblind: ["#0072B2", "#E69F00", "#56B4E9", "#009E73", "#D55E00", "#CC79A7", "#F0E442", "#000000"],
  categorical: ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"],
  sequential: ["#08519c", "#1361a0", "#2171b5", "#4292c6", "#6baed6", "#9ecae1", "#c6dbef", "#deebf7"],
  diverging: ["#b2182b", "#2166ac", "#d6604d", "#4393c3", "#f4a582", "#92c5de", "#fddbc7", "#d1e5f0"],
};

/** Colour for the series in `slot`. Past the end of the palette they share one grey: a made-up ninth hue looks like another. */
export function slotColor(config: ChartConfig, slot: number, name?: string): string {
  const own = name !== undefined && config.seriesColors?.[name];
  if (own) return own;
  const palette = PALETTES[config.palette ?? "default"] ?? PALETTES.default;
  return palette[slot] ?? "var(--hv-rest)";
}

/** One series wears the accent of the theme, unless the chart was given colours of its own. */
export function oneColor(config: ChartConfig, name?: string): string {
  const own = name !== undefined && config.seriesColors?.[name];
  if (own) return own;
  return config.palette && config.palette !== "default" ? slotColor(config, 0) : "var(--havn-accent)";
}

/**
 * Give every name a slot. A name keeps its own for as long as `slots` lives, so
 * a filter that takes one series away does not repaint the others.
 */
export function assign(slots: Map<string, number>, names: string[]) {
  // Names that are gone give their slot back only when a new one needs it.
  if (names.some((n) => !slots.has(n))) for (const old of [...slots.keys()]) if (!names.includes(old)) slots.delete(old);
  const taken = new Set(slots.values());
  let free = 0;
  for (const n of names) {
    if (slots.has(n)) continue;
    while (taken.has(free)) free++;
    taken.add(free);
    slots.set(n, free);
  }
}

/** A number the way a saved widget asks for it. `percent` takes a share: 0.25 is 25%. */
export function formatNumber(
  value: unknown,
  format: string | null | undefined = "auto",
  decimals: number | null = null,
  currency: string | null = "USD",
  locale: Locale = "en",
): string {
  if (value === null || value === undefined) return "";
  const n = Number(value);
  if (Number.isNaN(n)) return String(value);
  const fixed = decimals === null || decimals === undefined ? {} : { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
  switch (format) {
    case "plain":
      return number(locale, n, fixed);
    case "percent":
      return number(locale, n, { style: "percent", maximumFractionDigits: 1, ...fixed });
    case "currency":
      try {
        const whole = Math.abs(n) >= 1000 ? 0 : 2;
        return number(locale, n, { style: "currency", currency: currency || "USD", minimumFractionDigits: whole, maximumFractionDigits: whole, ...fixed });
      } catch {
        // Not a currency code.
        return number(locale, n, fixed);
      }
    default:
      if (Math.abs(n) < 1000 && format !== "compact") return Number.isInteger(n) ? number(locale, n, fixed) : number(locale, n, { maximumFractionDigits: 2, ...fixed });
      return number(locale, n, { notation: "compact", maximumFractionDigits: 1, ...fixed });
  }
}

export interface Numbers {
  /** In full: tooltips, tables and the numbers beside bars. */
  value: (v: number) => string;
  /** Short, on an axis with this step. */
  axis: (v: number, step?: number) => string;
}

export function numbers(locale: Locale, config: ChartConfig): Numbers {
  const { numberFormat: format, decimalPrecision: decimals = null, currency } = config;
  if (!format || format === "auto")
    return {
      value: (v) => (decimals === null ? valueText(locale, v) : formatNumber(v, "plain", decimals, null, locale)),
      axis: (v, step) => axisText(locale, v, step),
    };
  return {
    value: (v) => formatNumber(v, format, decimals, currency, locale),
    // The code of a currency on every tick says the same thing five times over.
    axis: (v, step) => (format === "currency" || format === "compact" ? axisText(locale, v, step) : formatNumber(v, format, decimals, currency, locale)),
  };
}

/** Black or white, whichever is easier to read on this colour. */
export function autoContrast(background: string | null | undefined): "#000" | "#fff" {
  let hex = String(background ?? "").replace("#", "");
  if (hex.length === 3) hex = [...hex].map((c) => c + c).join("");
  if (!/^[0-9a-f]{6}$/i.test(hex)) return "#fff";
  const [r, g, b] = [0, 2, 4].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "#000" : "#fff";
}

const INK = "#0b1014";

/** The colour of text on top of `color`: black or white, whichever reads best there in light and in dark. */
export function inkOn(color: string): string {
  if (color.startsWith("#")) return autoContrast(color);
  const slot = Number(/^var\(--hv-(\d)\)$/.exec(color)?.[1]) - 1;
  return LIGHT[slot] ? `light-dark(${autoContrast(LIGHT[slot])}, ${autoContrast(DARK[slot])})` : INK;
}

/** The same on a colour mixed with the page, `share` of the way. */
export const inkMixed = (share: number): string => (share > 0.55 ? INK : "var(--havn-text)");

/** What a page sets on a box with a background of its own, so that text, grid and colours in it can be read. */
export function surface(background: string | null | undefined): CSSProperties | undefined {
  if (!background) return undefined;
  const ink = autoContrast(background);
  const mix = (share: number) => `color-mix(in srgb, ${ink} ${share}%, ${background})`;
  return {
    background,
    color: ink,
    colorScheme: ink === "#000" ? "light" : "dark",
    "--hv-page": background,
    "--havn-bg": background,
    "--havn-bg-secondary": mix(5),
    "--havn-bg-tertiary": mix(9),
    "--havn-text": ink,
    "--havn-text-secondary": mix(80),
    "--havn-text-dim": mix(62),
    "--havn-border": mix(18),
    "--havn-border-light": mix(26),
  } as CSSProperties;
}
