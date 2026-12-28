import { numberIn } from "./columns";
import { decimals, valueText, type Locale } from "./format";
import { ownColor, scaledText, textScale } from "./style";
import type { ChartConfig } from "./types";
import { word } from "./words";
import "./charts.css";

export interface BarsProps {
  /** In the order they are to stand, as [name, number]. */
  rows: [name: string | null, value: number | null][];
  /** What else there is to say of each name, after its number: "34,5 %". */
  aside?: string[];
  /** What the bars are of, where the page has not said it. */
  caption?: string;
  unit?: string | null;
  /** How the numbers are written, where the page has chosen. */
  write?: (v: number) => string;
  name: string;
  locale: Locale;
  /** A colour for all of the bars, and for those with one of their own by name. */
  color?: string;
  colors?: Record<string, string> | null;
  /** Numbers to hold the bars against, each a mark on every one of them. */
  lines?: ChartConfig["referenceLines"];
  /** The line under the bars: how many there are in all. */
  note?: string;
  /** Names and numbers smaller or larger than they usually are. */
  textSize?: ChartConfig["textSize"];
  /** Called with the row that was clicked, for a page that follows it. */
  onPick?: (row: number) => void;
}

/** One number per name, as horizontal bars from a common zero. It is a list, so it reads as one without the bars. */
export default function Bars({ rows, aside, caption, unit, write, name, locale, color, colors, lines, note, textSize, onPick }: BarsProps) {
  const against = (lines ?? []).flatMap((l) => (numberIn(l.value) === null ? [] : [{ ...l, value: numberIn(l.value)! }]));
  const numbers = rows.map((r) => r[1] ?? 0);
  const digits = decimals(numbers);
  const said = write ?? ((v: number) => valueText(locale, v, unit, digits));
  const across = [...numbers, ...against.map((l) => l.value)];
  const min = Math.min(0, ...across);
  const span = Math.max(0, ...across) - min || 1;
  const zero = (-min / span) * 100;
  if (!rows.length) return <p className="hv-chart hv-empty">{word(locale, "no_data")}</p>;
  return (
    <figure className={aside ? "hv-chart hv-bars hv-bars-two" : "hv-chart hv-bars"} style={scaledText(textScale(textSize))} aria-label={name}>
      {caption && <p className="hv-bars-of">{caption}</p>}
      <ol>
        {rows.map(([label, v], i) => {
          const long = (Math.abs(v ?? 0) / span) * 100;
          const text = label ?? word(locale, "none");
          return (
            <li key={i}>
              <span className="hv-bar-name" title={text}>
                {onPick ? (
                  <button type="button" onClick={() => onPick(i)}>
                    {text}
                  </button>
                ) : (
                  text
                )}
              </span>
              <span className="hv-bar-value">{v === null ? word(locale, "no_number") : said(v)}</span>
              {aside && <span className="hv-bar-aside">{aside[i]}</span>}
              <span className="hv-bar-track" aria-hidden="true">
                <span
                  className={(v ?? 0) < 0 ? "hv-bar-below" : undefined}
                  style={{ left: `${(v ?? 0) < 0 ? zero - long : zero}%`, width: `${long}%`, background: ownColor({ seriesColors: colors }, text) ?? color }}
                />
                {against.map((l, at) => (
                  <span key={at} className="hv-bar-line" style={{ left: `${zero + (l.value / span) * 100}%`, background: l.color }} />
                ))}
              </span>
            </li>
          );
        })}
      </ol>
      {against.length > 0 && (
        <ul className="hv-keys hv-bar-lines">
          {against.map((l, i) => (
            <li key={i}>
              <span className="hv-bar-line" style={{ background: l.color }} />
              {[l.label, (write ?? ((v: number) => valueText(locale, v, unit)))(l.value)].filter(Boolean).join(": ")}
            </li>
          ))}
        </ul>
      )}
      {note && <figcaption>{note}</figcaption>}
    </figure>
  );
}
