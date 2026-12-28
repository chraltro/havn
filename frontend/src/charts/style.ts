import type { CSSProperties } from "react";
import { axisText, isSmall, number, valueText, type Locale } from "./format";
import type { ChartConfig } from "./types";

/*
 * The colours of a chart with several series, in the order they are given out.
 * Neighbours stay apart for colour-blind readers and every one has 3:1 against
 * the page, in light and in dark; charts.css holds the pairs as --hv-1 to
 * --hv-8. engine/report_charts.py has the light ones too, for the charts of a report.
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

/** The colour someone gave this name. How they wrote it, large or small letters, is no difference. */
export function ownColor(config: ChartConfig, name: string | undefined): string | undefined {
  const own = config.seriesColors;
  if (!own || name === undefined) return undefined;
  if (own[name]) return own[name];
  const low = name.toLowerCase();
  const key = Object.keys(own).find((k) => k.toLowerCase() === low);
  return key === undefined ? undefined : own[key];
}

/** The colour of the piece the names that are not shown are added together in. It is grey until someone chooses one. */
export const restColor = (config: ChartConfig, name?: string): string => ownColor(config, name) ?? ownColor(config, "Other") ?? ownColor(config, "Andre") ?? "var(--hv-rest)";

/** A colour past those there are, for someone who asked for that many: the same again, first lighter and then darker. */
export function tint(past: number): string {
  const [share, into] = [[52, "var(--hv-page)"], [62, "var(--havn-text)"], [30, "var(--hv-page)"]][Math.floor(past / 8) % 3];
  return `color-mix(in srgb, var(--hv-${(past % 8) + 1}) ${share}%, ${into})`;
}

/** Colour for the series in `slot`. Past the end of the palette they share one grey: a made-up ninth hue looks like another. */
export function slotColor(config: ChartConfig, slot: number, name?: string): string {
  const own = ownColor(config, name);
  if (own) return own;
  // Colours someone listed can be fewer than the series there are.
  if (Array.isArray(config.palette)) return config.palette[slot] ?? PALETTES.default[slot] ?? "var(--hv-rest)";
  const palette = PALETTES[config.palette ?? "default"] ?? PALETTES.default;
  return palette[slot] ?? "var(--hv-rest)";
}

/** `n` colours of one kind, dark to light, for a chart that was asked for in one colour and has more than one series. */
function shades(color: string, n: number): string[] {
  return Array.from({ length: n }, (_, i) => {
    // From some of the way to the text to half of the way to the page.
    const at = n === 1 ? 0 : (i / (n - 1)) * 0.9 - 0.4;
    if (Math.abs(at) < 0.02) return color;
    const kept = Math.round((1 - Math.abs(at)) * 100);
    return `color-mix(in srgb, ${color} ${kept}%, ${at < 0 ? "var(--havn-text)" : "var(--hv-page)"})`;
  });
}

/**
 * The colour of every series of a chart. One without a colour of its own never gets the one somebody gave another:
 * "orange bars" for this year leaves the orange that would have been last year's to this year alone.
 */
export function colorsOf(config: ChartConfig, slots: Map<string, number>, names: string[]): Map<string, string> {
  assign(slots, names);
  const out = new Map<string, string>();
  for (const n of names) {
    const own = ownColor(config, n);
    if (own) out.set(n, own);
  }
  const left = names.filter((n) => !out.has(n));
  if (Array.isArray(config.palette) && config.palette.length === 1 && names.length > 1) {
    const all = shades(config.palette[0], left.length);
    left.forEach((n, i) => out.set(n, all[i]));
    return out;
  }
  const taken = new Set([...out.values()].map((c) => c.toLowerCase()));
  const wanted = left.map((n) => slotColor(config, slots.get(n) ?? names.length));
  const free = PALETTES.default.filter((c) => !taken.has(c) && !wanted.includes(c));
  let past = 0;
  // Where someone chose how many to show, each of them is told apart.
  const beyond = () => (config.settled ? tint(past++) : "var(--hv-rest)");
  left.forEach((n, i) => {
    const color = wanted[i];
    const used = color !== "var(--hv-rest)" && taken.has(color.toLowerCase());
    const mine = used ? (free.shift() ?? beyond()) : color === "var(--hv-rest)" ? beyond() : color;
    taken.add(mine.toLowerCase());
    out.set(n, mine);
  });
  return out;
}

/** One series wears the accent of the theme, unless the chart was given colours of its own. */
export function oneColor(config: ChartConfig, name?: string): string {
  const own = ownColor(config, name);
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

/** One hex value for a colour setting, for a control that knows nothing of variables or pairs. */
export function plainColor(color: string | null | undefined): string | undefined {
  const slot = Number(/^var\(--hv-(\d)\)$/.exec(color ?? "")?.[1]) - 1;
  const dark = typeof document !== "undefined" && document.documentElement.style.colorScheme !== "light";
  if (LIGHT[slot]) return (dark ? DARK : LIGHT)[slot];
  const hex = color?.match(/#[0-9a-f]{6}\b/gi);
  return hex ? (hex[dark ? hex.length - 1 : 0]) : undefined;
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
      if (isSmall(n, 0.005) && decimals === null) return valueText(locale, n);
      if (Math.abs(n) < 1000 && format !== "compact") return Number.isInteger(n) ? number(locale, n, fixed) : number(locale, n, { maximumFractionDigits: 2, ...fixed });
      return number(locale, n, { notation: "compact", maximumFractionDigits: 1, ...fixed });
  }
}

export interface Numbers {
  /** In full: tooltips, tables and the numbers beside bars. */
  value: (v: number) => string;
  /** Short, on an axis with this step. */
  axis: (v: number, step?: number) => string;
  /** With every decimal that says something, where someone asks for one of them. */
  exact?: (v: number) => string;
}

/** A number in full, whatever is rounded or shortened elsewhere. */
export const exactText = (locale: Locale, v: number, unit?: string | null): string =>
  valueText(locale, v, unit, Number.isInteger(Math.round(v * 1e6) / 1e6) ? 0 : 2);

export function numbers(locale: Locale, config: ChartConfig): Numbers {
  const { numberFormat: format, decimalPrecision: decimals = null, currency } = config;
  if (!format || format === "auto")
    return {
      value: (v) => (decimals === null ? valueText(locale, v) : formatNumber(v, "plain", decimals, null, locale)),
      axis: (v, step) => axisText(locale, v, step),
      exact: (v) => exactText(locale, v),
    };
  return {
    exact: (v) => formatNumber(v, format === "compact" ? "plain" : format, format === "compact" && Number.isInteger(v) ? 0 : 2, currency, locale),
    value: (v) => formatNumber(v, format, decimals, currency, locale),
    // The code of a currency on every tick says the same thing five times over.
    axis: (v, step) => (format === "currency" || format === "compact" ? axisText(locale, v, step) : formatNumber(v, format, decimals, currency, locale)),
  };
}

/** The numbers of one series of several: a percentage stays one, and amounts are written the way the page has chosen. */
export function numbersOf(locale: Locale, config: ChartConfig, unit?: string | null, usual?: number): Numbers {
  const { numberFormat: format, decimalPrecision: digits } = config;
  if (unit !== "%" && format && format !== "auto") return numbers(locale, config);
  return { value: (v) => valueText(locale, v, unit, digits ?? usual), axis: (v, step) => axisText(locale, v, step), exact: (v) => exactText(locale, v, unit) };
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
  const pair = /^light-dark\((#\w+), (#\w+)\)$/.exec(color);
  if (pair) return `light-dark(${autoContrast(pair[1])}, ${autoContrast(pair[2])})`;
  if (color === "var(--havn-text)") return "var(--hv-page)";
  if (color === "var(--havn-accent)") return "var(--havn-on-accent)";
  const mixed = /^color-mix\(in srgb, .+ (\d+)%, var\((--[\w-]+)\)\)$/.exec(color);
  if (mixed) return mixed[2] === "--havn-text" ? "var(--hv-page)" : inkMixed(Number(mixed[1]) / 100);
  const slot = Number(/^var\(--hv-(\d)\)$/.exec(color)?.[1]) - 1;
  return LIGHT[slot] ? `light-dark(${autoContrast(LIGHT[slot])}, ${autoContrast(DARK[slot])})` : INK;
}

/** The same on `color` mixed with the page, `share` of the way. Nearly all of it is read as the colour itself. */
export const inkMixed = (share: number, color?: string): string => (share > 0.9 && color ? inkOn(color) : share > 0.55 ? INK : "var(--havn-text)");

/** How many times its usual size the text of a chart is. Anything but small and large is the usual size. */
export const textScale = (size: unknown): number => (size === "small" ? 0.85 : size === "large" ? 1.25 : 1);

/** What a chart sets on its frame, so that the text beside the drawing is scaled as the text in it. */
export const scaledText = (scale: number): CSSProperties | undefined => (scale === 1 ? undefined : ({ "--hv-scale": scale } as CSSProperties));

/** What a page sets on a box with a background of its own, so that text, grid and colours in it can be read. */
export function surface(background: string | null | undefined): CSSProperties | undefined {
  if (!background) return undefined;
  const ink = autoContrast(background);
  const mix = (share: number) => `color-mix(in srgb, ${ink} ${share}%, ${background})`;
  const page = typeof document === "undefined" ? "" : getComputedStyle(document.documentElement).colorScheme;
  // The accent is chosen for the page: on a dark box in a light page it would be dark on dark.
  const other = page && (ink === "#000" ? page === "dark" : page !== "dark");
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
    "--hv-soft": mix(80),
    "--sv-soft": mix(80),
    "--sv-surface": background,
    ...(other
      ? {
          "--havn-accent": "var(--hv-1)",
          "--havn-on-accent": inkOn("var(--hv-1)"),
          "--sv-line": "var(--hv-1)",
          "--havn-red": ink === "#000" ? "#b42318" : "#f97066",
          "--havn-green": ink === "#000" ? "#157347" : "#4ade80",
        }
      : {}),
  } as CSSProperties;
}

/** The currency a page has chosen for its numbers. */
export const coin = (config: ChartConfig): string | undefined => (config.numberFormat === "currency" ? config.currency || "USD" : undefined);

/** What an axis is of, and in which currency where the page has said so: the ticks leave it out. */
export const named = (config: ChartConfig, name: string): string => (coin(config) ? `${name} (${coin(config)})` : name);
