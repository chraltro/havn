import type { ReactNode } from "react";
import { ALL_ROWS } from "./fold";
import { Choose } from "./Held";

/** The numbers there are to choose between when `total` can be shown: every one of them up to thirty, and then in steps. */
export function choices(total: number, now?: number | null): number[] {
  const out = [...Array(Math.min(30, total - 1)).keys()].map((i) => i + 1);
  for (const n of [40, 50, 75, 100, 150, 200, 300, 400]) if (n < total) out.push(n);
  if (now && now < total && !out.includes(now)) out.push(now);
  return out.sort((a, b) => a - b);
}

interface Props {
  label: ReactNode;
  className?: string;
  style?: React.CSSProperties;
  labelClass?: string;
  labelStyle?: React.CSSProperties;
  /** What was chosen, 0 for nobody's choice. */
  value: number;
  total: number;
  auto: string;
  some: (count: number) => string;
  all: string;
  onChange: (count: number) => void;
}

/** How many of `total` a chart shows: as havn finds best, any number, or all. */
export default function HowMany({ label, className, style, labelClass, labelStyle, value, total, auto, some, all, onChange }: Props) {
  return (
    <label>
      <span className={labelClass} style={labelStyle}>
        {label}
      </span>
      <Choose className={className} style={style} value={value >= total ? ALL_ROWS : value} onChange={(e) => onChange(Number(e.target.value))}>
        <option value={0}>{auto}</option>
        {choices(total, value).map((n) => (
          <option key={n} value={n}>
            {some(n)}
          </option>
        ))}
        <option value={ALL_ROWS}>{all}</option>
      </Choose>
    </label>
  );
}
