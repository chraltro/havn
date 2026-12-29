import type { CSSProperties } from "react";
import { contrast, DRAWN, mix, readable, TEXT } from "../charts/contrast";
import type { Brand } from "../charts/brand";
import { autoContrast, inkOn } from "../charts/style";

/* How a whole dashboard looks. The names are the ones of engine/dashboards/themes.py. */

export const THEME_NAMES = ["sand", "forest", "sea", "night", "spring", "christmas"] as const;
export const FONT_NAMES = ["serif", "system", "round", "typewriter", "narrow"] as const;
export type ThemeName = (typeof THEME_NAMES)[number];
export type FontName = (typeof FONT_NAMES)[number];

export interface Theme {
  name?: ThemeName;
  /** A background colour of somebody's own, in place of the theme's. */
  background?: string;
  font?: FontName;
  /** A saved look it stands on, or "none" for how havn itself looks. Without it, the company's. */
  look?: string;
  /** Colours, a font by its name and a way to write amounts that are this dashboard's own. */
  colors?: string[];
  face?: string;
  amounts?: Brand["amounts"];
  /** What all of that comes to, from the server. */
  base?: Brand | null;
}

export const THEMES: Record<ThemeName, { background: string; accent: string; font?: FontName }> = {
  sand: { background: "#f3ebdd", accent: "#a65a1f", font: "serif" },
  forest: { background: "#e3ece2", accent: "#2f6b3f" },
  sea: { background: "#dfebf3", accent: "#1c6592" },
  night: { background: "#141b2d", accent: "#7fb2ff" },
  spring: { background: "#f9ecf0", accent: "#b23a68", font: "round" },
  christmas: { background: "#f5e6e1", accent: "#a3202c", font: "serif" },
};

/** Letters every machine has, so that nothing is fetched to show them. */
const FONTS: Record<FontName, string> = {
  serif: 'Georgia, "Times New Roman", serif',
  system: 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  round: 'ui-rounded, "SF Pro Rounded", "Hiragino Maru Gothic ProN", Nunito, "Trebuchet MS", sans-serif',
  typewriter: 'ui-monospace, "Courier New", Courier, monospace',
  narrow: '"Arial Narrow", "Roboto Condensed", "Helvetica Neue Condensed", "Liberation Sans Narrow", sans-serif-condensed, sans-serif',
};

/** The letters of a look: the font by its name where a machine has it, else the ones chosen to take its place. */
export const lettersOf = (font: string | undefined, fallback: string | undefined): string | undefined =>
  font ? `"${font.replace(/"/g, "")}", ${FONTS[(fallback ?? "system") as FontName] ?? FONTS.system}` : fallback ? FONTS[fallback as FontName] : undefined;

const full = (ink: "#000" | "#fff") => (ink === "#000" ? "#000000" : "#ffffff");

export interface Colours {
  page: string;
  tile: string;
  text: string;
  soft: string;
  accent: string;
}

/** The colours of a board on `background`: the text and the lines are what can be read there, whatever was chosen. */
export function coloursOn(background: string, accent?: string, wanted?: string): Colours {
  const ink = full(autoContrast(background));
  const lifted = mix("#ffffff", background, ink === "#000000" ? 0.6 : 0.07);
  // On a colour in the middle a lighter tile would take the text's contrast away.
  const tile = ink === "#000000" || contrast(ink, lifted) >= 2 * TEXT ? lifted : mix("#000000", background, 0.18);
  const on = [background, tile];
  return {
    page: background,
    tile,
    // The colour somebody chose for the text, where it can be read.
    text: wanted && on.every((c) => contrast(wanted, c) >= TEXT) ? wanted : ink,
    soft: readable(mix(ink, background, 0.68), ink, on, TEXT),
    accent: readable(accent ?? (ink === "#000000" ? "#17907a" : "#1fae93"), ink, on, DRAWN),
  };
}

/** A colour of a look on a page that is light for one reader and dark for another. */
const onBoth = (color: string) => `light-dark(${readable(color, "#000000", ["#ffffff"], DRAWN)}, ${readable(color, "#ffffff", ["#0c1014"], DRAWN)})`;

/** What the box around a board sets; undefined for how havn usually looks. */
export function themed(theme: Theme | null | undefined): CSSProperties | undefined {
  const usual = theme?.name ? THEMES[theme.name] : undefined;
  const base = theme?.base ?? undefined;
  const background = theme?.background ?? usual?.background ?? base?.background;
  const own = lettersOf(base?.font, base?.fallback);
  const chosen = theme?.font ?? (theme?.face ? undefined : usual?.font);
  const font = theme?.face ? own : chosen ? FONTS[chosen] : own;
  const letters = font ? { "--havn-font": font, fontFamily: font } : {};
  const first = base?.colors?.[0];
  const line = usual?.accent ?? base?.accent ?? first;
  if (!background) {
    if (!line) return font ? (letters as CSSProperties) : undefined;
    const accent = onBoth(line);
    return { ...letters, "--havn-accent": accent, "--havn-on-accent": inkOn(accent), "--sv-line": accent } as Record<string, string> as CSSProperties;
  }
  const { page, tile, text, soft, accent } = coloursOn(background, line, base?.text);
  const dark = autoContrast(background) === "#fff";
  return {
    ...letters,
    background: page,
    color: text,
    colorScheme: dark ? "dark" : "light",
    "--havn-bg": page,
    "--havn-bg-secondary": mix(text, page, 0.05),
    "--havn-bg-tertiary": tile,
    "--sv-surface": tile,
    "--hv-page": tile,
    "--havn-text": text,
    "--havn-text-secondary": soft,
    "--havn-text-dim": soft,
    "--sv-soft": soft,
    "--hv-soft": soft,
    "--havn-border": mix(text, page, 0.16),
    "--havn-border-light": mix(text, page, 0.26),
    "--havn-btn-bg": tile,
    "--havn-btn-border": mix(text, page, 0.26),
    "--havn-accent": accent,
    "--havn-on-accent": full(autoContrast(accent)),
    "--sv-line": accent,
    "--havn-red": readable(dark ? "#f97066" : "#b42318", text, [page, tile], TEXT),
    "--havn-green": readable(dark ? "#4ade80" : "#157347", text, [page, tile], TEXT),
  } as Record<string, string> as CSSProperties;
}

/** Whether the board has a background of its own, and so needs room around its tiles. */
export const hasBackground = (theme: Theme | null | undefined): boolean => !!(theme?.background || theme?.name || theme?.base?.background);

/** The font a dashboard has where nobody has chosen one, by its name. */
export const usualFont = (): string =>
  getComputedStyle(document.documentElement).getPropertyValue("--havn-font").split(",")[0].replace(/["']/g, "").trim() || "Outfit";
