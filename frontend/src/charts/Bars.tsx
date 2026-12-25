import { decimals, valueText, type Locale } from "./format";
import { word } from "./words";
import "./charts.css";

export interface BarsProps {
  /** Largest first, as [name, number]. */
  rows: [name: string | null, value: number | null][];
  unit?: string | null;
  name: string;
  locale: Locale;
  /** The line under the bars: how many there are in all. */
  note?: string;
}

/** One number per name, as horizontal bars from a common zero. It is a list, so it reads as one without the bars. */
export default function Bars({ rows, unit, name, locale, note }: BarsProps) {
  const numbers = rows.map((r) => r[1] ?? 0);
  const digits = decimals(numbers);
  const min = Math.min(0, ...numbers);
  const span = Math.max(0, ...numbers) - min || 1;
  const zero = (-min / span) * 100;
  if (!rows.length) return <p className="hv-chart hv-empty">{word(locale, "no_data")}</p>;
  return (
    <figure className="hv-chart hv-bars" aria-label={name}>
      <ol>
        {rows.map(([label, v], i) => {
          const long = (Math.abs(v ?? 0) / span) * 100;
          const text = label ?? word(locale, "none");
          return (
            <li key={i}>
              <span className="hv-bar-name" title={text}>
                {text}
              </span>
              <span className="hv-bar-value">{v === null ? word(locale, "no_number") : valueText(locale, v, unit, digits)}</span>
              <span className="hv-bar-track" aria-hidden="true">
                <span
                  className={(v ?? 0) < 0 ? "hv-bar-below" : undefined}
                  style={{ left: `${(v ?? 0) < 0 ? zero - long : zero}%`, width: `${long}%` }}
                />
              </span>
            </li>
          );
        })}
      </ol>
      {note && <figcaption>{note}</figcaption>}
    </figure>
  );
}
