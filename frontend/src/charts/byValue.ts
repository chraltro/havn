import type { ChartConfig } from "./types";

/** Colours that follow the number: each mark has the one its own number comes to. */
export interface ByValue {
  color: (v: number) => string;
  /** What each of the colours stands for, for the key: the number it is the colour of, or where it begins. */
  marks: { color: string; at: number; from: boolean }[];
}

/**
 * The scale somebody asked for, from the lowest of `values` to the highest; null where nobody did.
 *
 * Without limits, the colour in the middle is the number in the middle, so that one number that towers over the others
 * does not leave them all alike. Numbers on both sides of zero have zero there.
 * The same is worked out for a report in engine/report_charts/colors.py.
 */
export function byValue(config: ChartConfig, values: (number | null)[]): ByValue | null {
  const colors = config.valueColors?.colors?.filter(Boolean) ?? [];
  const known = values.filter((v) => v !== null).sort((a, b) => a - b);
  if (colors.length < 2 || !known.length) return null;
  const limits = [...(config.valueColors!.limits ?? [])].sort((a, b) => a - b).slice(0, colors.length - 1);
  if (limits.length)
    return {
      color: (v) => colors[limits.filter((l) => v >= l).length],
      marks: colors.slice(0, limits.length + 1).map((color, i) => ({ color, at: limits[Math.max(0, i - 1)], from: i > 0 })),
    };
  const [least, most] = [known[0], known[known.length - 1]];
  const half = (known.length - 1) / 2;
  const middle = least < 0 && most > 0 ? 0 : (known[Math.floor(half)] + known[Math.ceil(half)]) / 2;
  const share = (v: number) => {
    if (least === most) return 0.5;
    if (v <= least || v >= most) return v <= least ? 0 : 1;
    return v <= middle ? (v - least) / (middle - least) / 2 : 0.5 + (v - middle) / (most - middle) / 2;
  };
  const color = (v: number) => {
    const at = share(v) * (colors.length - 1);
    const from = Math.min(colors.length - 2, Math.floor(at));
    const kept = Math.round((1 - (at - from)) * 100);
    return kept === 100 ? colors[from] : kept === 0 ? colors[from + 1] : `color-mix(in srgb, ${colors[from]} ${kept}%, ${colors[from + 1]})`;
  };
  const number = (at: number) => (at <= 0.5 ? least + (middle - least) * 2 * at : middle + (most - middle) * (2 * at - 1));
  const marks = colors.map((c, i) => ({ color: c, at: number(i / (colors.length - 1)), from: false }));
  return { color, marks: least === most ? [{ color: color(least), at: least, from: false }] : marks };
}
