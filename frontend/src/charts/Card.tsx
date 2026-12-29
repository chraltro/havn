import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type RefObject, type SyntheticEvent } from "react";
import { createPortal } from "react-dom";
import type { Locale } from "./format";
import type { Stop } from "./Frame";
import { CountedIn, inWords, told } from "./Tooltip";
import type { Cell } from "./types";
import { word } from "./words";

export interface Action {
  label: string;
  run: () => void;
}

/** What a page lets its reader do with a mark they have pressed, besides reading it. */
export const ChartActions = createContext<((stop: Stop) => Action[]) | null>(null);

interface Mark {
  x: number;
  top: number;
  bottom: number;
  /** How far from `x` a card stands clear of the mark, where it can stand beside it. */
  aside?: number;
}

interface Props {
  stop: Stop;
  /** Where the mark is on the screen, asked again each time the page moves. */
  at: () => Mark | null;
  /** The chart the card belongs to. */
  owner: RefObject<Element | null>;
  locale: Locale;
  /** Follows a name, where the page can show that one alone. */
  onPick?: (raw: Cell) => void;
  /** Opened from the keyboard: then the keyboard goes along. */
  focus?: boolean;
  onClose: () => void;
}

const GAP = 10;
const EDGE = 8;
/** How far the reader moves the page before a card that is only read is in the way of what they scroll to. */
const GONE = 60;
/** A chart no higher than this is left in sight, with the card over or under it. Beside a mark in a higher one the card is nearer. */
const LOW = 360;

/**
 * How far down a card `tall` pixels high stands. It covers as little as it can of the chart, whose other marks are what
 * the reader presses next: a card in their place takes that press for one of its own buttons.
 */
export function placeOf(mark: { top: number; bottom: number }, chart: { top: number; bottom: number } | undefined, tall: number, high: number): number {
  const kept = (top: number) => Math.max(EDGE, Math.min(top, high - EDGE - tall));
  const over = mark.top - GAP - tall;
  const near = over >= EDGE ? over : kept(mark.bottom + GAP);
  if (!chart || chart.bottom - chart.top > LOW) return near;
  const covers = (top: number) => Math.max(0, Math.min(top + tall, chart.bottom) - Math.max(top, chart.top));
  return [kept(chart.top - GAP - tall), kept(chart.bottom + GAP)].reduce((best, top) => (covers(top) < covers(best) ? top : best), near);
}

type Box = { top: number; bottom: number };

/**
 * Where the card stands on the screen. Over the mark, but not over the heading of its chart, its number and the card
 * above it: then it stands under a chart that is low, beside the mark, or under it. `under` is where the lines that
 * belong to the chart end, its note and its button, and the card leaves them free where there is room.
 */
export function standsAt(mark: Mark, chart: Box | undefined, card: { wide: number; tall: number }, screen: { wide: number; high: number }, under = chart?.bottom ?? 0): { left: number; top: number } {
  const inside = (left: number) => Math.max(EDGE, Math.min(left, screen.wide - EDGE - card.wide));
  const top = placeOf(mark, chart, card.tall, screen.high);
  const usual = { left: inside(mark.x - card.wide / 2), top };
  if (!chart || top >= chart.top || top > mark.top) return usual;
  if (chart.bottom - chart.top <= LOW && under + GAP + card.tall <= screen.high - EDGE) return { ...usual, top: under + GAP };
  if (chart.bottom - chart.top <= LOW && chart.bottom + GAP + card.tall <= screen.high - EDGE) return { ...usual, top: chart.bottom + GAP };
  if (mark.aside === undefined) return mark.bottom + GAP + card.tall <= screen.high - EDGE ? { ...usual, top: mark.bottom + GAP } : usual;
  const right = mark.x + mark.aside;
  const left = right + card.wide <= screen.wide - EDGE ? right : mark.x - mark.aside - card.wide;
  return { left: inside(left), top: Math.max(EDGE, Math.min(Math.max(chart.top, mark.top - card.tall / 2), screen.high - EDGE - card.tall)) };
}

/** What stands under the card in the page's own tree hears nothing of what is done in it. */
const hush = (e: SyntheticEvent) => e.stopPropagation();
const STAYS = { onClick: hush, onKeyDown: hush, onMouseDown: hush, onPointerDown: hush, onTouchStart: hush };

/** Where a card can stand and still be seen: in front of what covers the page, when something does. */
function holderOf(owner: Element | null): HTMLElement {
  const full = document.fullscreenElement as HTMLElement | null;
  if (full && owner && full.contains(owner)) return full;
  return owner?.closest<HTMLElement>("[role=dialog], .sv") ?? document.body;
}

/**
 * What a mark says, kept on the page after a press until the reader presses somewhere else. The numbers are in full
 * here, and a piece that holds several names can be opened.
 */
export default function Card({ stop, at, owner, locale, onPick, focus, onClose }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [holder] = useState(() => holderOf(owner.current));
  const act = useContext(ChartActions);
  const counted = useContext(CountedIn);
  const more = act?.(stop) ?? [];
  /** What a name out of the rest leads to, when it leads to something of its own. */
  const alone = (raw: Cell | undefined): (() => void) | undefined => {
    if (raw === undefined) return undefined;
    if (onPick) return () => onPick(raw);
    const [own] = act?.({ ...stop, inside: undefined, raw }) ?? [];
    return own && !more.some((m) => m.label === own.label) ? () => (onClose(), own.run()) : undefined;
  };
  const close = useRef(onClose);
  close.current = onClose;

  const began = useRef<number | null>(null);
  // The mark moves with the page and with whatever it scrolls in.
  useLayoutEffect(() => {
    const place = () => {
      const it = box.current;
      const mark = at();
      if (!it || !mark) return;
      began.current ??= mark.top;
      if (!focus && Math.abs(mark.top - began.current) > GONE) return close.current();
      // A holder with a transform of its own is what "fixed" is measured from.
      const here = it.offsetParent?.getBoundingClientRect();
      const [dx, dy] = here && it.offsetParent !== document.body ? [here.left, here.top] : [0, 0];
      const { offsetWidth: wide, offsetHeight: tall } = it;
      // One drawn smaller than it is counts in its own pixels.
      const holds = it.offsetParent as HTMLElement | null;
      const scale = here && holds && holds !== document.body && here.width && holds.offsetWidth ? here.width / holds.offsetWidth : 1;
      const to = standsAt(mark, owner.current?.getBoundingClientRect(), { wide, tall }, { wide: window.innerWidth, high: window.innerHeight }, owner.current?.closest(".sv-chart")?.getBoundingClientRect().bottom);
      it.style.left = `${(to.left - dx) / scale}px`;
      it.style.top = `${(to.top - dy) / scale}px`;
      it.style.visibility = mark.bottom < 0 || mark.top > window.innerHeight ? "hidden" : "";
    };
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  });

  useEffect(() => {
    if (focus) box.current?.querySelector("button")?.focus();
  }, [focus]);

  // The press that puts the card away does nothing else, unless it was on something to press.
  useEffect(() => {
    const away = (e: MouseEvent) => {
      const on = e.target as HTMLElement;
      if (box.current?.contains(on) || owner.current?.contains(on)) return;
      close.current();
      if (on.closest?.("a, button, input, select, textarea, label, summary, [role=button], .hv-plot svg")) return;
      e.preventDefault();
      e.stopPropagation();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      close.current();
    };
    document.addEventListener("click", away, true);
    document.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("click", away, true);
      document.removeEventListener("keydown", key, true);
    };
  }, [owner]);

  const { head, raw, inside } = stop;
  const lines = told(stop.lines);
  const lone = lines.length === 1 && !lines[0].name;
  const actions: Action[] = [
    ...(onPick && raw !== undefined ? [{ label: word(locale, "only", { name: head }), run: () => onPick(raw) }] : []),
    ...more,
  ];
  return createPortal(
    <div ref={box} className="hv-card" role="group" aria-label={head} {...STAYS}>
      <div className="hv-card-head">
        <span>{head}</span>
        <button type="button" className="hv-card-close" aria-label={word(locale, "close")} onClick={onClose}>
          ×
        </button>
      </div>
      {lone ? (
        <p className="hv-card-value">
          <b>{inWords(lines[0].exact ?? lines[0].value, counted)}</b>
          {lines[0].share && <span>{word(locale, "of_total", { share: lines[0].share })}</span>}
        </p>
      ) : (
        <dl>
          {lines.map((l, i) => (
            <div key={i}>
              {l.color && <i style={{ background: l.color }} />}
              <dt>{l.name}</dt>
              <dd>{inWords(l.exact ?? l.value, counted)}</dd>
              {lines.some((o) => o.share ?? o.of) && <dd className="hv-card-share">{l.share ?? l.of}</dd>}
            </div>
          ))}
        </dl>
      )}
      {stop.against && <p className="hv-card-of">{stop.against}</p>}
      {inside && (
        <>
          <p className="hv-card-of">{word(locale, "made_of", { name: inside.name, count: inside.items.length + inside.more })}</p>
          <dl className="hv-card-inside" tabIndex={0}>
            {inside.items.map((p, i) => (
              <div key={i}>
                <dt>
                  {alone(p.raw) ? (
                    <button type="button" onClick={alone(p.raw)}>
                      {p.name}
                    </button>
                  ) : (
                    p.name
                  )}
                </dt>
                <dd>{p.value}</dd>
                {p.share && <dd className="hv-card-share">{p.share}</dd>}
              </div>
            ))}
          </dl>
          {inside.more > 0 && <p className="hv-card-of">{word(locale, "others", { count: inside.more })}</p>}
        </>
      )}
      {actions.length > 0 && (
        <div className="hv-card-acts">
          {actions.map((a) => (
            <button
              key={a.label}
              type="button"
              onClick={() => {
                onClose();
                a.run();
              }}
            >
              {a.label}
            </button>
          ))}
        </div>
      )}
    </div>,
    holder,
  );
}
