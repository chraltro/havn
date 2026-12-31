import { useEffect, useState } from "react";
import { word } from "../charts/words";
import type { Locale } from "../simple/types";

interface Props {
  /** In percent: 0 is solid, 100 leaves the edge. */
  value: number;
  locale: Locale;
  onChange: (percent: number) => void;
}

/** How much one sees through the circles of a chart. It is settled when the finger leaves it. */
export default function SeeThrough({ value, locale, onChange }: Props) {
  const [now, setNow] = useState(value);
  useEffect(() => setNow(value), [value]);
  const settle = () => now !== value && onChange(now);
  return (
    <label className="hv-through">
      <span>{word(locale, "see_through")}</span>
      <input type="range" min={0} max={100} step={5} value={now} aria-valuetext={`${now} %`} onChange={(e) => setNow(Number(e.target.value))} onPointerUp={settle} onKeyUp={settle} onBlur={settle} />
      <output>{now} %</output>
    </label>
  );
}
