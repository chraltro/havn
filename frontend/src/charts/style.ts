import type { CSSProperties } from "react";
import { axisText, isSmall, number, valueText, type Locale } from "./format";
import { places, sizeOf } from "./rounding";
import type { Scale } from "./scale";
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
export function tint(past: number, palette?: ChartConfig["palette"]): string {
  const [share, into] = [[52, "var(--hv-page)"], [62, "var(--havn-text)"], [30, "var(--hv-page)"]][Math.floor(past / 8) % 3];
  const own = Array.isArray(palette) && palette.length > 1 ? palette[past % palette.length] : `var(--hv-${(past % 8) + 1})`;
  return `color-mix(in srgb, ${own} ${share}%, ${into})`;
}

/** Towards what, and how much is kept, each time the colours somebody listed have to come round again. */
const ROUNDS: [number, string][] = [[62, "var(--havn-text)"], [60, "var(--hv-page)"], [40, "var(--havn-text)"], [38, "var(--hv-page)"]];

/** The colour in `slot` of those somebody listed. Past the last they come again darker and lighter: nobody asked for the usual ones beside them. */
function listed(palette: string[], slot: number): string {
  if (slot < palette.length || palette.length < 2) return palette[slot] ?? PALETTES.default[slot] ?? "var(--hv-rest)";
  const [kept, into] = ROUNDS[(Math.floor(slot / palette.length) - 1) % ROUNDS.length];
  return `color-mix(in srgb, ${palette[slot % palette.length]} ${kept}%, ${into})`;
}

/** Colour for the series in `slot`. Past the end of the palette they share one grey: a made-up ninth hue looks like another. */
export function slotColor(config: ChartConfig, slot: number, name?: string): string {
  const own = ownColor(config, name);
  if (own) return own;
  // Colours someone listed can be fewer than the series there are. Those of the page's look go on with the usual ones.
  if (Array.isArray(config.palette)) return config.branded ? (config.palette[slot] ?? PALETTES.default[slot] ?? "var(--hv-rest)") : listed(config.palette, slot);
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
  assign(slots, names, config.colorNames);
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
  const free = (config.branded ? (config.palette as string[]) : PALETTES.default).filter((c) => !taken.has(c) && !wanted.includes(c));
  let past = 0;
  // Where someone chose how many to show, each of them is told apart.
  const beyond = () => (config.settled ? tint(past++, config.branded ? config.palette : null) : "var(--hv-rest)");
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

/** The colours of a waterfall: those chosen for it, else what adds in the first colour, what takes away in the second. */
export const stepColors = (config: ChartConfig): { up: string; down: string; total: string } => ({
  up: config.stepColors?.up || oneColor(config),
  down: config.stepColors?.down || (config.palette && config.palette !== "default" ? slotColor(config, 1) : "var(--hv-2)"),
  total: config.stepColors?.total || "var(--hv-ink)",
});

/**
 * Give every name a slot. A name keeps its own for as long as `slots` lives, so
 * a filter that takes one series away does not repaint the others. Those the
 * chart was saved with have theirs from the first drawing on.
 */
export function assign(slots: Map<string, number>, names: string[], settled?: string[] | null) {
  // Names that are gone give their slot back only when a new one needs it.
  if (names.some((n) => !slots.has(n))) for (const old of [...slots.keys()]) if (!names.includes(old)) slots.delete(old);
  const kept = (settled ?? []).slice(0, LIGHT.length);
  for (const n of names) if (!slots.has(n) && kept.includes(n) && ![...slots.values()].includes(kept.indexOf(n))) slots.set(n, kept.indexOf(n));
  // A new name takes a colour nobody has, before one of a name that is only away.
  const away = new Set(kept.map((_, i) => i));
  const left = names.filter((n) => !slots.has(n)).length;
  const room = LIGHT.length - new Set([...slots.values(), ...away]).size;
  const taken = new Set([...slots.values(), ...(left <= room ? away : [])]);
  let free = 0;
  for (const n of names) {
    if (slots.has(n)) continue;
    while (taken.has(free)) free++;
    taken.add(free);
    slots.set(n, free);
  }
}

const kinds = new Map<string, Map<string, number>>();

/**
 * The slots every chart of one kind of name shares, such as the accounts, so that one account has one colour on all of
 * them. Past the end of the palette the colours come again, and two in one chart are told apart by `colorsOf`.
 */
export function slotsOf(kind: string, names: string[]): Map<string, number> {
  const all = kinds.get(kind) ?? new Map<string, number>();
  kinds.set(kind, all);
  for (const n of names) if (!all.has(n)) all.set(n, all.size);
  return new Map(names.map((n) => [n, all.get(n)! % PALETTES.default.length]));
}

/** One hex value for a colour setting, for a control that knows nothing of variables or pairs. */
export function plainColor(color: string | null | undefined): string | undefined {
  const slot = Number(/^var\(--hv-(\d)\)$/.exec(color ?? "")?.[1]) - 1;
  const dark = typeof document !== "undefined" && document.documentElement.style.colorScheme !== "light";
  if (LIGHT[slot]) return (dark ? DARK : LIGHT)[slot];
  const hex = color?.match(/#[0-9a-f]{6}\b/gi);
  return hex ? (hex[dark ? hex.length - 1 : 0]) : undefined;
}

/** The one hex value of a colour as it is seen in the chart being made: on its own surface, by the words of its theme. */
export function shownColor(color: string | null | undefined): string | undefined {
  if (!color || /^#[0-9a-f]{6}$/i.test(color)) return color || undefined;
  const chart = typeof document === "undefined" ? null : document.querySelector(".havn-widget-preview .hv-chart");
  if (chart) {
    const probe = chart.appendChild(document.createElement("span"));
    probe.style.color = color;
    const rgb = /^rgba?\((\d+), (\d+), (\d+)/.exec(getComputedStyle(probe).color);
    probe.remove();
    if (rgb) return `#${rgb.slice(1, 4).map((c) => Number(c).toString(16).padStart(2, "0")).join("")}`;
  }
  return plainColor(color);
}

/** What one of the numbers stands for, and the decimals it has where nobody has chosen. */
const UNITS: Record<string, { size: number; digits: number }> = {
  thousands: { size: 1e3, digits: 0 },
  millions: { size: 1e6, digits: 1 },
  billions: { size: 1e9, digits: 1 },
};
const unitsOf = (config: ChartConfig) => UNITS[config.displayUnits ?? ""];

/** Whether a number format is a pattern somebody has written, such as "#,##0.0" or "0.0%;-0.0%". */
export const isPattern = (format: unknown): boolean => typeof format === "string" && /[#0]/.test(format);

/** What one on the axis stands for: a thousand where amounts are written in thousands. */
export function unitSize(config: ChartConfig): number {
  const { numberFormat: format, decimalPrecision: decimals = null } = config;
  if (isPattern(format)) {
    const [, whole, places = "", last] = PATTERN.exec(format!.split(";")[0].replace(/"[^"]*"/g, "")) ?? ["", "", "", ""];
    return 1000 ** ((places ? "" : /,*$/.exec(whole)![0]) + last).length / (format!.includes("%") ? 100 : 1);
  }
  if (format === "percent") return 0.01;
  const unit = unitsOf(config);
  if (unit) return unit.size;
  return decimals === null && (!format || format === "auto") ? sizeOf(config.amounts) : 1;
}

/** How a number stands on the value axis, where it may have a format of its own. Where two would look the same, the nearer one keeps its label. */
export function ticksOf(locale: Locale, config: ChartConfig, num: Numbers, scale: Scale, percent = false): string[] {
  const own = !percent && isPattern(config.axisFormat);
  const said = scale.ticks.map((v) => (own ? formatNumber(v, config.axisFormat, null, null, locale) : num.axis(v, scale.log ? v : scale.step, scale.log ? v : topOf(scale.ticks))));
  const size = percent ? 1 : unitSize(own ? { numberFormat: config.axisFormat } : config);
  const off = scale.ticks.map((v) => Math.abs(v / size - Math.round(v / size)));
  return said.map((s, i) => (said.some((o, j) => j !== i && o === s && (off[j] < off[i] || (off[j] === off[i] && j < i))) ? "" : s));
}

const PATTERN = /([#0][#0,]*)(?:\.([#0]*))?(,*)/;

/** A number by a pattern as in a spreadsheet. A comma among the digits groups them, and each one after them divides by a thousand. */
function patterned(locale: Locale, v: number, pattern: string): string {
  const [above, below] = pattern.split(";");
  const part = v < 0 && below ? below : above;
  // What stands in quotes is text, also when there is a nought in it.
  const texts: string[] = [];
  const bare = part.replace(/"([^"]*)"/g, (_, text) => `\u0001${String.fromCharCode(0xe000 + texts.push(text) - 1)}`);
  const found = PATTERN.exec(bare);
  if (!found) return number(locale, v);
  const [all, whole, places = "", last] = found;
  const trailing = (places ? "" : /,*$/.exec(whole)![0]) + last;
  const n = (v * (bare.includes("%") ? 100 : 1)) / 1000 ** trailing.length;
  const written = number(locale, v < 0 && below ? Math.abs(n) : n, {
    minimumIntegerDigits: Math.max(1, (whole.match(/0/g) ?? []).length),
    minimumFractionDigits: (places.match(/0/g) ?? []).length,
    maximumFractionDigits: places.length,
    useGrouping: whole.replace(/,*$/, "").includes(","),
  });
  // Where the text before the number holds a minus of its own, it is the pattern for numbers below zero that has it.
  return bare.replace(all, () => written).replace(/\u0001(.)/g, (_, at) => texts[at.charCodeAt(0) - 0xe000]);
}

/** A number the way a saved widget asks for it. `percent` takes a share: 0.25 is 25%. */
export function formatNumber(
  value: unknown,
  format: string | null | undefined = "auto",
  decimals: number | null = null,
  currency: string | null = null,
  locale: Locale = "en",
  units?: string | null,
): string {
  if (value === null || value === undefined) return "";
  const n = Number(value);
  if (Number.isNaN(n)) return String(value);
  if (isPattern(format)) return patterned(locale, n, format as string);
  const unit = UNITS[units ?? ""];
  if (unit && format !== "percent") return formatNumber(n / unit.size, format === "currency" ? format : "plain", decimals ?? unit.digits, currency, locale);
  const fixed = decimals === null || decimals === undefined ? {} : { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
  switch (format) {
    case "plain":
      return number(locale, n, fixed);
    case "percent":
      return number(locale, n, { style: "percent", maximumFractionDigits: 1, ...fixed });
    case "currency":
      try {
        const whole = Math.abs(n) >= 1000 ? 0 : 2;
        // Without a currency to name the amount is as long, and says none: a wrong one is worse.
        return number(locale, n, { ...(currency ? { style: "currency", currency } : {}), minimumFractionDigits: whole, maximumFractionDigits: whole, ...fixed });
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
  /** A tick, with the step between them and the largest there is, or a number as short as it can be. */
  axis: (v: number, step?: number, top?: number) => string;
  /** With every decimal that says something, where someone asks for one of them. */
  exact?: (v: number) => string;
}

/** The colour of a mark for `v` where the numbers are earnings and it is a loss. A colour someone chose stays. */
export const lossColor = (config: ChartConfig | null | undefined, v: number | null | undefined): string | undefined =>
  config?.losses && (v ?? 0) < 0 && (!config.palette || config.branded) && !Object.keys(config.seriesColors ?? {}).length ? "var(--hv-8)" : undefined;

/** A number in full, whatever is rounded or shortened elsewhere. */
export const exactText = (locale: Locale, v: number, unit?: string | null): string =>
  valueText(locale, v, unit, Number.isInteger(Math.round(v * 1e6) / 1e6) ? 0 : places([v], unit, "ore"));

/** The numbers of a page that says how amounts are written. A percentage is not one of them. Give `beside` for those that are read together. */
export function amountsOf(locale: Locale, how: ChartConfig["amounts"], unit?: string | null, usual?: number, beside?: number[]): Numbers {
  const axis = (v: number, step?: number, top?: number) => axisText(locale, v, step, false, top);
  const inFull = (v: number) => valueText(locale, v, unit, places([v], unit, "ore"));
  if (how === "ore") return { value: inFull, axis, exact: inFull };
  const size = sizeOf(how, unit);
  if (size > 1) {
    return {
      value: (v) => valueText(locale, v / size, null, places(beside ?? [v], unit, how)),
      axis: (v, step = 0) => axisText(locale, v / size, step / size, true),
      // Read beside numbers in thousands, the whole of one has to say what it is.
      exact: (v) => valueText(locale, v, "kr"),
    };
  }
  return { value: (v) => valueText(locale, v, unit, usual), axis, exact: (v) => valueText(locale, v, unit) };
}

export function numbers(locale: Locale, config: ChartConfig): Numbers {
  const { numberFormat: format, decimalPrecision: decimals = null, currency, displayUnits } = config;
  const unit = format === "percent" || isPattern(format) ? undefined : unitsOf(config);
  if (unit) {
    const said = (v: number, digits = decimals) => formatNumber(v, format, digits, currency, locale, displayUnits);
    return { value: (v) => said(v), axis: (v, step = 0) => axisText(locale, v / unit.size, step / unit.size, true), exact: (v) => said(v, Math.max(decimals ?? 0, 3)) };
  }
  if (config.amounts && decimals === null && (!format || format === "auto")) return amountsOf(locale, config.amounts);
  if (!format || format === "auto")
    return {
      value: (v) => (decimals === null ? valueText(locale, v) : formatNumber(v, "plain", decimals, null, locale)),
      axis: (v, step, top) => axisText(locale, v, step, false, top),
      exact: (v) => exactText(locale, v),
    };
  return {
    exact: (v) => formatNumber(v, format === "compact" ? "plain" : format, format === "compact" && Number.isInteger(v) ? 0 : 2, currency, locale),
    value: (v) => formatNumber(v, format, decimals, currency, locale),
    // The code of a currency on every tick says the same thing five times over.
    axis: (v, step, top) => (format === "currency" || format === "compact" ? axisText(locale, v, step, false, top) : formatNumber(v, format, decimals, currency, locale)),
  };
}

/** The numbers of one series of several: a percentage stays one, and amounts are written the way the page has chosen. */
export function numbersOf(locale: Locale, config: ChartConfig, unit?: string | null, usual?: number): Numbers {
  const { numberFormat: format, decimalPrecision: digits } = config;
  if (unit !== "%" && ((format && format !== "auto") || unitsOf(config))) return numbers(locale, config);
  if (config.amounts && (digits === null || digits === undefined)) return amountsOf(locale, config.amounts, unit, usual);
  return { value: (v) => valueText(locale, v, unit, digits ?? usual), axis: (v, step, top) => axisText(locale, v, step, false, top), exact: (v) => exactText(locale, v, unit) };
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

/** How many times its usual size the text of a chart is. A number is a size in points. Anything but small and large is the usual size. */
export const textScale = (size: unknown): number => (typeof size === "number" && size > 0 ? (Math.min(size, 40) * 4) / 3 / 12.5 : size === "small" ? 0.85 : size === "large" ? 1.25 : size === "huge" ? 1.7 : 1);

/** The usual size of the text in a drawing, which has no CSS to follow the page's text size with. */
export const usualText = (): number => 12.5 * ((parseFloat(getComputedStyle(document.documentElement).fontSize) || 16) / 16);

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
export const coin = (config: ChartConfig): string | undefined => (config.numberFormat === "currency" ? config.currency || undefined : undefined);

/** The largest number on an axis. */
export const topOf = (ticks: number[]): number => Math.max(...ticks.map(Math.abs));

const IN_UNITS: Record<string, { nb: string; en: string; said: RegExp }> = {
  thousands: { nb: "i tusen", en: "in thousands", said: /tusen|thousand|1[\s.,\u00a0]?000|\bT(NOK|SEK|DKK|EUR|USD|GBP)\b|\btkr\b/i },
  millions: { nb: "i millioner", en: "in millions", said: /mill|\bM(NOK|SEK|DKK|EUR|USD|GBP)\b|\bmn\b/i },
  billions: { nb: "i milliarder", en: "in billions", said: /milliard|billion|\bmrd\b|\bbn\b/i },
};

/** `config` with the units of its amounts by the name a title is held against. */
export const withUnits = (config: ChartConfig): ChartConfig =>
  config.displayUnits || (config.amounts !== "thousand" && config.amounts !== "million") ? config : { ...config, displayUnits: `${config.amounts}s` };

/** What a title has to add where the numbers are written in thousands and it does not say so itself. */
export function unitsNote(config: ChartConfig | null | undefined, title: string | null | undefined, locale: Locale = "en"): string | null {
  const units = IN_UNITS[config?.displayUnits ?? ""];
  const format = config?.numberFormat ?? config?.kpiValueFormat;
  return units && format !== "percent" && !isPattern(format) && !units.said.test(title ?? "") ? units[locale] : null;
}

/** What an axis is of, and in which currency where the page has said so: the ticks leave it out. */
export const named = (config: ChartConfig, name: string): string => (coin(config) ? `${name} (${coin(config)})` : name);
