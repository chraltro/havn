import type { CSSProperties } from "react";
import { contrast, DRAWN, mix, readable, TEXT } from "../charts/contrast";
import { autoContrast } from "../charts/style";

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

const full = (ink: "#000" | "#fff") => (ink === "#000" ? "#000000" : "#ffffff");

export interface Colours {
  page: string;
  tile: string;
  text: string;
  soft: string;
  accent: string;
}

/** The colours of a board on `background`: the text and the lines are what can be read there, whatever was chosen. */
export function coloursOn(background: string, accent?: string): Colours {
  const ink = full(autoContrast(background));
  const lifted = mix("#ffffff", background, ink === "#000000" ? 0.6 : 0.07);
  // On a colour in the middle a lighter tile would take the text's contrast away.
  const tile = ink === "#000000" || contrast(ink, lifted) >= 2 * TEXT ? lifted : mix("#000000", background, 0.18);
  const on = [background, tile];
  return {
    page: background,
    tile,
    text: ink,
    soft: readable(mix(ink, background, 0.68), ink, on, TEXT),
    accent: readable(accent ?? (ink === "#000000" ? "#17907a" : "#1fae93"), ink, on, DRAWN),
  };
}

/** What the box around a board sets; undefined for how havn usually looks. */
export function themed(theme: Theme | null | undefined): CSSProperties | undefined {
  const usual = theme?.name ? THEMES[theme.name] : undefined;
  const background = theme?.background ?? usual?.background;
  const font = theme?.font ?? usual?.font;
  const letters = font ? { "--havn-font": FONTS[font], fontFamily: FONTS[font] } : {};
  if (!background) return font ? (letters as CSSProperties) : undefined;
  const { page, tile, text, soft, accent } = coloursOn(background, usual?.accent);
  const dark = text === "#ffffff";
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
export const hasBackground = (theme: Theme | null | undefined): boolean => !!(theme?.background || theme?.name);
