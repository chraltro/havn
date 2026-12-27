import type { CSSProperties } from "react";

/** A rule of a saved table: numbers that meet it get a colour behind them. */
export interface CellRule {
  /** The column it is for; every column without one. */
  column?: string | null;
  op?: string;
  value?: number | string;
  bgColor?: string;
}

const TEST: Record<string, (a: number, b: number) => boolean> = {
  ">": (a, b) => a > b,
  "<": (a, b) => a < b,
  ">=": (a, b) => a >= b,
  "<=": (a, b) => a <= b,
  "=": (a, b) => a === b,
};

/** The colour of the first rule `value` meets, in a column that goes by any of `names`. */
export function ruleColor(rules: CellRule[] | null | undefined, names: (string | undefined)[], value: unknown): string | null {
  if (!rules?.length || value === null || value === undefined || value === "" || Number.isNaN(Number(value))) return null;
  const met = rules.find((r) => (!r.column || names.includes(r.column)) && !Number.isNaN(Number(r.value)) && TEST[r.op ?? ""]?.(Number(value), Number(r.value)));
  return met ? met.bgColor || "#22c55e" : null;
}

/** Mostly the theme's text colour: a rule's own colour on a tint of itself is close to unreadable on a light page. */
export const ruleStyle = (color: string | null): CSSProperties | undefined =>
  color ? { backgroundColor: `color-mix(in srgb, ${color} 20%, transparent)`, color: `color-mix(in srgb, ${color} 30%, var(--havn-text))`, fontWeight: 600 } : undefined;
