import { useRef, useState, type CSSProperties } from "react";
import { byValue } from "./byValue";
import Card from "./Card";
import { isMenuKey, useHeld } from "./marks";
import { numberIn, withoutOrder } from "./columns";
import type { Left } from "./fold";
import { decimals, valueText, type Locale } from "./format";
import type { Stop } from "./Frame";
import { usePressed, useScale } from "./onPage";
import { insideOf, shareText } from "./plot";
import { useBrand } from "./brand";
import { amountsOf, exactText, lossColor, ownColor, restColor, scaledText } from "./style";
import type { ChartConfig } from "./types";
import { word } from "./words";
import "./charts.css";

export interface BarsProps {
  /** In the order they are to stand, as [name, number]. */
  rows: [name: string | null, value: number | null][];
  /** What stands small under a name, such as its address. */
  under?: Record<string, string>;
  /** What else there is to say of each name, after its number: "34,5 %". Several things have a column each. */
  aside?: (string | string[])[];
  /** What the number and `aside` are, over their columns. */
  heads?: string[];
  /** What the bars are of, where the page has not said it. */
  caption?: string;
  /** What the numbers are, where the title does not say it. */
  measure?: string | null;
  unit?: string | null;
  /** How the numbers are written, where the page has chosen. */
  write?: (v: number) => string;
  name: string;
  locale: Locale;
  /** A colour for all of the bars, and for those with one of their own by name. */
  color?: string;
  colors?: Record<string, string> | null;
  /** Or one for each that follows its number. */
  scaled?: ChartConfig["valueColors"];
  /** The numbers are earnings, and one below zero is a loss. */
  losses?: boolean | null;
  /** Numbers to hold the bars against, each a mark on every one of them. */
  lines?: ChartConfig["referenceLines"];
  /** The line under the bars: how many there are in all. */
  note?: string;
  /** How amounts are written, where the page says it for all of them. */
  amounts?: ChartConfig["amounts"];
  /** Names and numbers smaller or larger than they usually are. */
  textSize?: ChartConfig["textSize"];
  /** The numbers can be added up, and come to `whole`, so that each is a share of something. */
  adds?: boolean;
  whole?: number | null;
  /** The last row is what the others come to together, and what those are. */
  rest?: string | null;
  left?: Left | null;
  /** Called with the name that was clicked, for a page that follows it. */
  onPick?: (raw: string | null) => void;
}

/** One number per name, as horizontal bars from a common zero. It is a list, so it reads as one without the bars. */
export default function Bars({ rows, under, aside, heads, caption, measure, unit, write, name, locale, color, colors, scaled, losses, lines, note, textSize, amounts, adds, whole, rest, left, onPick }: BarsProps) {
  const list = useRef<HTMLOListElement>(null);
  const finger = useRef(false);
  const touched = useRef<number | null>(null);
  const hand = useHeld(() => touched.current !== null && ask(touched.current, false));
  const scale = useScale(textSize);
  const pressedAt = usePressed();
  const usual = useBrand()?.palette?.[0];
  const [held, setHeld] = useState<{ at: number; name: string | null; focus: boolean } | null>(null);
  const against = (lines ?? []).flatMap((l) => (numberIn(l.value) === null ? [] : [{ ...l, value: numberIn(l.value)! }]));
  const numbers = rows.map((r) => r[1] ?? 0);
  const digits = decimals(numbers, unit);
  const chosen = amounts ? amountsOf(locale, amounts, unit, digits) : null;
  const said = write ?? chosen?.value ?? ((v: number) => valueText(locale, v, unit, digits));
  const across = [...numbers, ...against.map((l) => l.value)];
  const min = Math.min(0, ...across);
  const span = Math.max(0, ...across) - min || 1;
  const zero = (-min / span) * 100;
  if (!rows.length) return <p className="hv-chart hv-empty">{word(locale, "no_data")}</p>;
  const total = adds ? (whole ?? numbers.reduce((t, v) => t + v, 0)) : 0;
  const loss = (v: number | null) => lossColor({ losses, seriesColors: colors }, v);
  const isRest = (i: number) => !!rest && i === rows.length - 1 && rows[i][0] === rest;
  const follows = byValue({ valueColors: scaled }, rows.map((r, i) => (isRest(i) ? null : r[1])));
  const besides = (i: number) => (aside ? [aside[i]].flat() : []);
  const several = besides(0).length > 1;
  const exact = chosen?.exact ?? ((v: number) => exactText(locale, v, unit));
  const stopOf = (i: number): Stop => {
    const [label, v] = rows[i];
    const num = { value: said, axis: said, exact };
    return {
      x: 0,
      y: 0,
      head: shown[i],
      lines: [
        { value: v === null ? word(locale, "no_number") : exact(v), ...(total > 0 && v !== null ? { share: shareText(locale, v / total, null) } : {}) },
        ...besides(i).flatMap((value, at) => (value ? [{ name: several ? (heads?.[at + 1] ?? "") : "", value }] : [])),
      ],
      raw: isRest(i) ? undefined : label,
      inside: isRest(i) ? insideOf({ locale, rest, left }, 0, num, total, true) : undefined,
    };
  };
  const shown = withoutOrder(rows.map(([label]) => label ?? word(locale, "none")), rest);
  const [on] = pressedAt(rows.map((r) => r[0]));
  const kept = held && rows[held.at]?.[0] === held.name && rows[held.at] ? held : null;
  /** The other button of the mouse, the menu key, or a finger held still: what the page offers for the name. */
  const ask = (i: number, keyboard: boolean) => rows[i] && setHeld({ at: i, name: rows[i][0], focus: keyboard });
  const press = (i: number, keyboard: boolean) => {
    if (hand.held()) return;
    if (kept?.at === i) return setHeld(null);
    if (onPick && !isRest(i) && !finger.current) return onPick(rows[i][0]);
    setHeld({ at: i, name: rows[i][0], focus: keyboard });
  };
  return (
    <figure className={aside ? `hv-chart hv-bars hv-bars-two${several ? " hv-bars-several" : ""}` : "hv-chart hv-bars"} style={scaledText(scale)} aria-label={name}>
      {measure && <p className="hv-measure">{measure}</p>}
      {caption && <p className={heads ? "hv-sr" : "hv-bars-of"}>{caption}</p>}
      <ol ref={list} style={{ "--hv-rows": rows.length + (heads ? 1 : 0), ...(several && { "--hv-asides": besides(0).length }) } as CSSProperties} onPointerDown={(e) => (finger.current = e.pointerType !== "mouse" && !!e.pointerType)}>
        {heads && (
          <li className="hv-bars-heads" aria-hidden="true">
            <span className="hv-bar-value">{heads[0]}</span>
            {heads.slice(1).map((head, at) => (
              <span key={at} className="hv-bar-aside">{head}</span>
            ))}
          </li>
        )}
        {rows.map(([label, v], i) => {
          const long = (Math.abs(v ?? 0) / span) * 100;
          const [text, whole] = [shown[i], label ?? word(locale, "none")];
          return (
            <li
              key={i}
              className={on !== null && on !== i ? "hv-bar-quiet" : undefined}
              onPointerDown={(e) => {
                touched.current = i;
                hand.down(e);
              }}
              onPointerMove={hand.move}
              onPointerUp={hand.stop}
              onPointerCancel={hand.stop}
              onContextMenu={(e) => {
                e.preventDefault();
                e.stopPropagation();
                ask(i, false);
              }}
              onKeyDown={(e) => {
                if (!isMenuKey(e)) return;
                e.preventDefault();
                ask(i, true);
              }}
            >
              <span className="hv-bar-name" title={text}>
                <button
                  type="button"
                  aria-expanded={kept?.at === i}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (!e.detail) finger.current = false;
                    press(i, !e.detail);
                  }}
                >
                  {text}
                </button>
                {under?.[whole] && <small>{under[whole]}</small>}
              </span>
              <span className="hv-bar-value">{v === null ? word(locale, "no_number") : said(v)}</span>
              {besides(i).map((said, at) => (
                <span key={at} className="hv-bar-aside">{said}</span>
              ))}
              <span className="hv-bar-track" aria-hidden="true">
                <span
                  className={(v ?? 0) < 0 ? (loss(v) ? "hv-bar-below hv-bar-loss" : "hv-bar-below") : undefined}
                  style={{ left: `${(v ?? 0) < 0 ? zero - long : zero}%`, width: `${long}%`, background: isRest(i) ? restColor({ seriesColors: colors }, text) : (ownColor({ seriesColors: colors }, whole) ?? (v === null ? undefined : follows?.color(v)) ?? color ?? loss(v) ?? usual) }}
                />
                {against.map((l, at) => (
                  <span key={at} className="hv-bar-line" style={{ left: `${zero + (l.value / span) * 100}%`, background: l.color }} />
                ))}
              </span>
            </li>
          );
        })}
      </ol>
      {kept && (
        <Card
          key={kept.at}
          stop={stopOf(kept.at)}
          owner={list}
          at={() => {
            const box = list.current?.children[kept.at + (heads ? 1 : 0)]?.getBoundingClientRect();
            return box ? { x: box.left + box.width / 2, top: box.top, bottom: box.bottom } : null;
          }}
          locale={locale}
          onPick={onPick && ((raw) => (setHeld(null), onPick(raw as string | null)))}
          focus={kept.focus}
          onClose={() => {
            if (kept.focus) list.current?.children[kept.at + (heads ? 1 : 0)]?.querySelector("button")?.focus();
            setHeld(null);
          }}
        />
      )}
      {against.length > 0 && (
        <ul className="hv-keys hv-bar-lines">
          {against.map((l, i) => (
            <li key={i}>
              <span className="hv-bar-line" style={{ background: l.color }} />
              {[l.label, (write ?? chosen?.value ?? ((v: number) => valueText(locale, v, unit)))(l.value)].filter(Boolean).join(": ")}
            </li>
          ))}
        </ul>
      )}
      {note && <figcaption>{note}</figcaption>}
    </figure>
  );
}
