import type { CSSProperties } from "react";

/** A rule of a saved table: numbers that meet it get a colour behind them, one of their own, or both. */
export interface CellRule {
  /** The column it is for; every column without one. */
  column?: string | null;
  op?: string;
  value?: number | string;
  /** The colour behind; null for none. */
  bgColor?: string | null;
  /** The colour of the number itself. Without one it is black or white, whichever is easier to read. */
  color?: string | null;
}

export const DEFAULT_COLOR = "#22c55e";

const TEST: Record<string, (a: number, b: number) => boolean> = {
  ">": (a, b) => a > b,
  "<": (a, b) => a < b,
  ">=": (a, b) => a >= b,
  "<=": (a, b) => a <= b,
  "=": (a, b) => a === b,
};

/** Black or white, whichever is easier to read on `color`; the page's own for one that is not written as #rrggbb. */
export function readableOn(color: string): string | undefined {
  const parts = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color)?.slice(1);
  if (!parts) return undefined;
  const [r, g, b] = parts.map((p) => parseInt(p, 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "#000000" : "#ffffff";
}

/** A cell under the first rule `value` meets, in a column that goes by any of `names`: the colours that were picked, as they are. */
export function ruleStyle(rules: CellRule[] | null | undefined, names: (string | undefined)[], value: unknown): CSSProperties | undefined {
  if (!rules?.length || value === null || value === undefined || value === "" || Number.isNaN(Number(value))) return undefined;
  const met = rules.find((r) => (!r.column || names.includes(r.column)) && !Number.isNaN(Number(r.value)) && TEST[r.op ?? ""]?.(Number(value), Number(r.value)));
  if (!met) return undefined;
  const behind = met.bgColor === null ? undefined : met.bgColor || DEFAULT_COLOR;
  const color = met.color || (behind && readableOn(behind));
  return { ...(behind && { backgroundColor: behind }), ...(color && { color }), fontWeight: 600 };
}
