import { useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent, type ReactNode, type Ref } from "react";
import Card from "./Card";
import { isMenuKey, useHeld } from "./marks";
import { more } from "./more";
import { usePressed } from "./onPage";
import Tooltip, { type Line } from "./Tooltip";
import type { Cell } from "./types";
import { scaledText } from "./style";
import { useSize } from "./useSize";
import { word } from "./words";
import type { Locale } from "./format";
import "./charts.css";

/** What a piece that holds several names is made of. */
export interface Inside {
  name: string;
  /** `raw` is there for a name the page can show alone. */
  items: { name: string; value: string; share?: string; raw?: Cell }[];
  /** How many names there are besides. */
  more: number;
}

/** A place in a chart that can be read: with the pointer on it, or by stepping there from the keyboard. */
export interface Stop {
  /** Where the tooltip points, and the foot of what it is about. */
  x: number;
  y: number;
  head: string;
  lines: Line[];
  /** The cell this place stands for, for a page that follows a click. */
  raw?: Cell;
  inside?: Inside;
  /** What it is held against, for the card that stays after a press. */
  against?: string | null;
}

export interface Key {
  name: string;
  color: string;
  form?: "line" | "fill";
  value?: string;
  /** Switched off by whoever reads the chart. */
  off?: boolean;
}

/** One chart worked out for one size. */
export interface Drawing {
  /** The marks, with stop number `at` read. */
  /** `only` picks one of several pieces at the place that is read. */
  body: (at: number | null, only?: (name: string) => boolean) => ReactNode;
  stops: Stop[];
  /** The stop nearest a point of the drawing. */
  find: (x: number, y: number) => number | null;
  /** The name of the piece under a point, where a place along the axis holds several. */
  part?: (x: number, y: number) => string | undefined;
  /** What it says, for a reader who cannot see it. */
  label: string;
  /** The same numbers as a table. */
  table: { head: string[]; rows: string[][] };
  keys?: Key[];
  /** The legend beside the drawing where there is room, not over it. */
  beside?: boolean;
  /** Said below the drawing: what was left out. */
  note?: string;
}

export interface FrameProps {
  /** Works the chart out, or says why there is none. Keep it the same between renders. */
  draw: (width: number, height: number) => Drawing | string;
  name: string;
  locale: Locale;
  caption?: ReactNode;
  /** What the numbers are, where neither the title nor an axis says it. */
  measure?: string | null;
  /** False takes the key to the colours away. */
  legend?: boolean | null;
  /** Where the key stands: "top", "bottom", "left" or "right". The chart's own place for it when left out. */
  legendAt?: string | null;
  /** In pixels. With `fill` it is the least, and the chart takes the room its frame has. */
  height: number;
  fill?: boolean;
  /** The height the marks want. Where there is less they move closer, and what is lower than `close` scrolls. */
  need?: number;
  close?: number;
  text: number;
  /** How many times its usual size the text beside the drawing is: `text` has it already. */
  scale?: number;
  print?: number;
  onPick?: (raw: Cell, part?: string) => void;
  /** Called with the name of an entry of the legend that was pressed, and whether it is to stand alone. */
  onKey?: (name: string, alone: boolean) => void;
  /** The finished drawing, for whoever saves it as a picture. */
  svg?: Ref<SVGSVGElement>;
}

const MAX_ROWS = 500;
const PLACES = ["top", "bottom", "left", "right"];

function KeyOf({ name, color, form, value }: Key) {
  return (
    <>
      <span className={form === "line" ? "hv-key hv-key-line" : "hv-key"} style={{ background: color }} />
      <span className="hv-key-name">{name}</span>
      {value && <span className="hv-key-value">{value}</span>}
    </>
  );
}

/** What every chart has in common: its size, pointer and keyboard, tooltip, legend and the table behind it. */
export default function Frame({ draw, name, locale, caption, measure, legend, legendAt, height: usual, fill, need = 0, close = need, text, scale = 1, print, onPick, onKey, svg }: FrameProps) {
  const [ref, width, room, printing, printed] = useSize<HTMLDivElement>(print);
  const least = printed ?? usual;
  const [at, setAt] = useState<number | null>(null);
  // The mark whose card stays after a press, and by its name too: a new drawing may have another one in its place.
  const [held, setHeld] = useState<{ at: number; head: string; focus: boolean } | null>(null);
  const plot = useRef<SVGSVGElement | null>(null);
  const finger = useRef(false);
  const touched = useRef<number | null>(null);
  const slid = useRef(false);
  const pressedAt = usePressed();
  const hand = useHeld(() => touched.current !== null && hold(touched.current, false));
  const height = fill ? Math.max(least, room, Math.min(need, close)) : Math.max(least, need);
  const drawing = useMemo(() => draw(width, height), [draw, width, height]);
  const shape = fill ? "hv-chart hv-fill" : "hv-chart";
  const hold = (i: number, focus: boolean) => typeof drawing !== "string" && drawing.stops[i] && setHeld({ at: i, head: drawing.stops[i].head, focus });
  if (typeof drawing === "string") return <p className={`${shape} hv-empty`}>{drawing}</p>;

  const { stops, keys, table } = drawing;
  const last = stops.length - 1;
  const kept = held && stops[held.at]?.head === held.head ? held : null;
  // What the pointer was over is nothing to a reader of the paper, and would be marked there.
  const read = printing ? null : kept ? kept.at : at !== null && at <= last ? at : null;
  const stop = read === null ? null : stops[read];
  // A press on a piece that holds several names opens it, so that nobody is sent to a name that is none.
  const picks = (s: Stop | null) => (onPick && s && s.raw !== undefined && !s.inside ? () => onPick(s.raw) : undefined);
  const pick = picks(stop);
  const spot = (e: MouseEvent<SVGSVGElement>): [number, number] => {
    const box = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - box.left) / (box.width || 1)) * width, ((e.clientY - box.top) / (box.height || 1)) * height];
  };
  const under = (e: MouseEvent<SVGSVGElement>) => drawing.find(...spot(e));
  const point = (e: PointerEvent<SVGSVGElement>) => {
    finger.current = e.pointerType !== "mouse" && !!e.pointerType;
    setAt(under(e));
  };
  /** A finger that slides over the marks reads one after the other, in the card a press on them opens. */
  const slide = (e: PointerEvent<SVGSVGElement>) => {
    if (!finger.current || !hand.move(e) || document.documentElement.dataset.lifting !== undefined) return;
    slid.current = true;
    const i = under(e);
    if (i !== null && i !== kept?.at) hold(i, false);
  };
  const press = (e: MouseEvent<SVGSVGElement>) => {
    // The chart is there to be read. What it stands in is opened from its title.
    e.stopPropagation();
    if (hand.held() || slid.current) return;
    const i = under(e);
    if (i === null || !stops[i] || kept?.at === i) return setHeld(null);
    // A mouse has read the mark by now; a finger has not, and is shown it first.
    if (!finger.current && picks(stops[i])) return onPick!(stops[i].raw as Cell, drawing.part?.(...spot(e)));
    hold(i, false);
  };
  /** The other button of the mouse, or a finger held still: what the page offers for the mark, without the usual press. */
  const ask = (e: MouseEvent<SVGSVGElement>) => {
    const i = under(e);
    if (i === null || !stops[i]) return;
    e.preventDefault();
    e.stopPropagation();
    if (kept?.at !== i) hold(i, false);
  };
  const letGo = () => {
    if (held?.focus) plot.current?.focus();
    setHeld(null);
  };
  const step = (e: KeyboardEvent) => {
    if (last < 0) return;
    finger.current = false;
    if (isMenuKey(e)) {
      e.preventDefault();
      return hold(read ?? 0, true);
    }
    if (read !== null && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      return pick ? pick() : hold(read, true);
    }
    const next = (read ?? -1) + 1;
    const back = (read ?? last + 1) - 1;
    const to = { ArrowLeft: back, ArrowUp: back, ArrowRight: next, ArrowDown: next, Home: 0, End: last }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    e.stopPropagation();
    setHeld(null);
    setAt(Math.max(0, Math.min(last, to)));
  };

  return (
    <figure className={`${shape}${drawing.beside ? " hv-beside" : ""}`} style={scaledText(scale)} aria-label={name || undefined}>
      {measure && <p className="hv-measure">{measure}</p>}
      {caption && <figcaption>{caption}</figcaption>}
      <div className="hv-in" data-keys={legendAt && PLACES.includes(legendAt) && legend !== false && keys?.length ? legendAt : undefined}>
        {legend !== false && keys && keys.length > 0 && (
          <ul ref={more} className="hv-keys" aria-hidden={onKey ? undefined : true}>
            {keys.map((k) => (
              <li key={k.name}>
                {onKey && k.off !== undefined ? (
                  // Pressed twice it is alone, and the two presses before it have undone each other.
                  <button type="button" aria-pressed={!k.off} title={word(locale, "key_press")} onClick={(e) => (e.stopPropagation(), onKey(k.name, false))} onDoubleClick={(e) => (e.stopPropagation(), onKey(k.name, true))}>
                    <KeyOf {...k} />
                  </button>
                ) : (
                  <KeyOf {...k} />
                )}
              </li>
            ))}
          </ul>
        )}
        <div className="hv-plot" ref={ref} style={{ minHeight: least, overflowY: fill && height > Math.max(least, room) ? "auto" : undefined }}>
          <svg
            ref={(it) => {
              plot.current = it;
              if (typeof svg === "function") svg(it);
              else if (svg) svg.current = it;
            }}
            width={width}
            height={height}
            viewBox={`0 0 ${width} ${height}`}
            style={{ fontSize: text, cursor: stop ? "pointer" : undefined }}
            data-measure={measure || undefined}
            role="img"
            aria-label={drawing.label}
            tabIndex={0}
            onPointerMove={(e) => (point(e), slide(e))}
            onPointerDown={(e) => {
              point(e);
              touched.current = under(e);
              slid.current = false;
              hand.down(e);
            }}
            onPointerUp={hand.stop}
            onPointerCancel={hand.stop}
            onPointerLeave={() => (hand.stop(), setAt(null))}
            onClick={press}
            onContextMenu={ask}
            onFocus={(e) => e.currentTarget.matches(":focus-visible") && last >= 0 && setAt(last)}
            onBlur={() => setAt(null)}
            onKeyDown={step}
          >
            {read === null ? drawing.body(...pressedAt(stops.map((s) => s.raw))) : drawing.body(read)}
          </svg>
          {stop && !kept && !finger.current && <Tooltip x={stop.x} y={stop.y} width={width} height={height} head={stop.head} lines={stop.lines} />}
          {stop && kept && (
            <Card
              key={kept.at}
              stop={stop}
              owner={plot}
              at={() => {
                const box = plot.current?.getBoundingClientRect();
                if (!box) return null;
                const y = box.top + (stop.y / height) * box.height;
                return { x: box.left + (stop.x / width) * box.width, top: y, bottom: y + 16, aside: 32 };
              }}
              locale={locale}
              onPick={onPick && ((raw) => (setHeld(null), onPick(raw)))}
              focus={kept.focus}
              onClose={letGo}
            />
          )}
        </div>
      </div>
      {drawing.note && <p className="hv-note">{drawing.note}</p>}
      {/* A table grows with its columns whatever width it is given, so a box holds it. */}
      <div className="hv-sr">
        <table>
          <caption>{table.rows.length > MAX_ROWS ? `${name}. ${word(locale, "more_rows", { shown: MAX_ROWS, total: table.rows.length })}` : name}</caption>
          <thead>
            <tr>
              {table.head.map((h, i) => (
                <th key={i} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.slice(0, MAX_ROWS).map((row, r) => (
              <tr key={r}>{row.map((v, i) => (i ? <td key={i}>{v}</td> : <th key={i} scope="row">{v}</th>))}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}
