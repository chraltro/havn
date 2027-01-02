import { useContext, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { MarkContext } from "../../charts/marks";
import { usePressed, useSteadyOrder } from "../../charts/onPage";
import { useSize } from "../../charts/useSize";
import { periodText, tickText, valueText } from "../../charts/format";
import type { ChartConfig } from "../../charts/types";
import { everyPeriod, type Point } from "../../charts/TimeChart";
import { useCopy } from "../context";
import { cellUnit, measured } from "../format";
import { useField } from "./context";

/** The most bars there are, and the least room one of them has. */
const MOST = { closed: 12, open: 24 };
const LEAST = 27;
/** What a letter over a bar takes, and the air between two of them. */
const LETTER = 7.2;
const AIR = 5;
/** The names a field has room for before it is opened. */
const NAMES = 5;

/** Amounts are written in thousands or millions when they all would be too long to stand over a bar. */
export function shortened(values: (number | null)[], unit?: string | null): { size: number; digits: number } {
  const top = Math.max(0, ...values.map((v) => Math.abs(v ?? 0)));
  if (unit === "%") return { size: 1, digits: top < 10 ? 1 : 0 };
  if (top >= 9_950_000) return { size: 1_000_000, digits: top < 99_950_000 ? 1 : 0 };
  if (top >= 10_000) return { size: 1000, digits: 0 };
  return { size: 1, digits: top < 10 && values.some((v) => v && !Number.isInteger(v)) ? 1 : 0 };
}

/**
 * The bars there is room for, with their numbers written so that they can be read. Larger units come before fewer bars:
 * a number above that is of twelve months has all twelve under it.
 */
export function roomFor(points: Point[], width: number, most: number, unit: string | null | undefined, write: (v: number, size: number, digits: number) => string) {
  const wanted = Math.max(3, Math.min(most, points.length, Math.floor(width / LEAST)));
  for (let many = wanted; ; many--) {
    const shown = points.slice(-many);
    const values = shown.map((p) => p[1]);
    const usual = shortened(values, unit);
    const top = Math.max(...values.map((v) => Math.abs(v ?? 0)));
    for (const way of [usual, ...(usual.size === 1000 && top >= 1_000_000 ? [{ size: 1_000_000, digits: 1 }] : [])]) {
      const widest = Math.max(...values.map((v) => (v === null ? 0 : write(v, way.size, way.digits).length)));
      if (many <= 3 || widest * LETTER + AIR <= width / many) return { shown, ...way, tight: width / many < 40 };
    }
  }
}

/** What can be done with the mark that is chosen: the rows behind it, the page with only that. */
function Acts({ column, value, name }: { column?: string | null; value: string | null; name: string }) {
  const marks = useContext(MarkContext);
  const acts = column && marks ? marks(column, value, name) : [];
  if (!acts.length) return null;
  return (
    <p className="hb-acts">
      {acts.map((a) => (
        <button key={a.label} type="button" className="sv-textlink" onClick={() => void a.run()}>
          {a.label}
        </button>
      ))}
    </p>
  );
}

interface MonthsOf {
  points: Point[];
  grain?: string | null;
  unit?: string | null;
  /** The part of them the number above is of. */
  marked?: { start: string; end: string } | null;
  name: string;
  /** The column the periods are values of. */
  column?: string | null;
  /** The number of one of them, written as the number of the field is. */
  say: (v: number) => string;
}

/** A number for each month, quarter or year, as bars with their numbers on them. */
export function Months({ points: given, grain, unit, marked, name, column, say }: MonthsOf) {
  const { locale, t } = useCopy();
  const field = useField();
  const open = !!field?.open;
  const picked = field?.picked?.day ?? null;
  const [ref, width] = useSize<HTMLDivElement>();
  const write = (v: number, size: number, digits: number) => valueText(locale, v / size, unit === "%" ? "%" : null, digits);
  const { shown: points, size, digits, tight } = roomFor(everyPeriod(given, grain), width, MOST[open ? "open" : "closed"], unit, write);
  // The page shows only this one: it stands out here until it is let go of.
  const [held] = usePressed()(points.map((p) => p[0]));
  const lit = picked ?? (held === null ? null : points[held][0]);
  const values = points.map((p) => p[1]);
  const top = Math.max(0, ...values.map((v) => v ?? 0));
  const low = Math.min(0, ...values.map((v) => v ?? 0));
  const all = top - low || 1;
  const zero = (-low / all) * 100;
  const inside = (day: string) => !marked || (day.slice(0, 10) >= marked.start && day.slice(0, 10) < marked.end);
  const within = points.filter((p) => inside(p[0])).length;
  const said = size === 1 ? (unit && unit !== "%" && unit !== "kr" ? t("boards.in_unit", { unit }) : null) : t(size === 1000 ? "boards.in_thousand" : "boards.in_million", { unit: unit ?? "" }).trim();
  // "Jan 2026" is wider than a narrow bar, and the year goes under it.
  const when = (text: string) => (tight ? text.replace(/ (?=\d{4}$)/, "\n") : text);
  const pick = (day: string | null) => {
    const v = points.find((p) => p[0] === day)?.[1];
    field?.pick?.(day === null ? null : { day, text: v === null || v === undefined ? t("value.none") : say(v), when: periodText(locale, day, grain) });
  };
  const from = useRef<{ day: string | null; moved: boolean } | null>(null);
  const at = (e: PointerEvent<HTMLElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return points[Math.max(0, Math.min(points.length - 1, Math.floor(((e.clientX - box.left) / box.width) * points.length)))][0];
  };
  const stroke = open && {
    onPointerDown: (e: PointerEvent<HTMLOListElement>) => {
      from.current = { day: picked, moved: false };
      e.currentTarget.setPointerCapture?.(e.pointerId);
      pick(at(e));
    },
    onPointerMove: (e: PointerEvent<HTMLOListElement>) => {
      if (!from.current) return;
      const day = at(e);
      if (day === picked) return;
      from.current.moved = true;
      pick(day);
    },
    onPointerUp: () => {
      const was = from.current;
      from.current = null;
      if (was && !was.moved && was.day === picked) pick(null);
    },
    onPointerCancel: () => void (from.current = null),
    onKeyDown: (e: KeyboardEvent<HTMLOListElement>) => {
      const by = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
      if (!by && e.key !== "Escape") return;
      if (e.key === "Escape" && picked === null) return;
      e.preventDefault();
      e.stopPropagation();
      const now = points.findIndex((p) => p[0] === picked);
      pick(by ? points[Math.max(0, Math.min(points.length - 1, now < 0 ? points.length - 1 : now + by))][0] : null);
    },
    tabIndex: 0,
  };
  return (
    <div className="hb-months" ref={ref}>
      <ol className="hb-bars" aria-label={name} data-picked={lit === null ? undefined : ""} data-tight={tight ? "" : undefined} {...stroke}>
        {points.map(([day, v], i) => {
          const h = (Math.abs(v ?? 0) / all) * 100;
          const foot = (v ?? 0) < 0 ? zero - h : zero;
          const on = lit === null ? within === 1 && inside(day) : lit === day;
          return (
            <li key={day} data-on={on ? "" : undefined} data-apart={within > 1 && within < points.length && !inside(day) ? "" : undefined} data-minus={(v ?? 0) < 0 ? "" : undefined}>
              <span className="hb-room">
                {v !== null && <i style={{ bottom: `${foot}%`, height: `${h}%` }} />}
                {v !== null && <b style={{ bottom: `${v < 0 ? zero : foot + h}%` }}>{write(v, size, digits)}</b>}
              </span>
              <span className="hb-when">{when(tickText(locale, day, grain, i ? points[i - 1][0] : day))}</span>
            </li>
          );
        })}
      </ol>
      {said && <p className="hb-unit">{said}</p>}
      {picked !== null && <Acts column={column} value={picked} name={periodText(locale, picked, grain)} />}
    </div>
  );
}

interface NamesOf {
  rows: [string | null, number | null][];
  unit?: string | null;
  name: string;
  column?: string | null;
  /** The last is everything that is not shown by name. */
  rest?: boolean;
  amounts?: ChartConfig["amounts"];
  /** Which of the names these are, where there are more of them. */
  note?: ReactNode;
}

/** A number for each name: the bar lies behind the line it is of. */
export function NameRows({ rows: given, unit, name, column, rest, amounts, note }: NamesOf) {
  const { locale, t } = useCopy();
  const open = !!useField()?.open;
  const marks = useContext(MarkContext);
  const [picked, setPicked] = useState<number | null>(null);
  const names = given.map((r) => r[0] ?? "");
  const order = useSteadyOrder(names, rest ? names[names.length - 1] : null);
  const rows = order.map((i) => given[i]);
  const [held] = usePressed()(rows.map((r) => r[0]));
  // One left out is a line of its own either way.
  const shown = open || rows.length <= NAMES + 1 ? rows : rows.slice(0, NAMES);
  const top = Math.max(...rows.map((r) => Math.abs(r[1] ?? 0)), 0) || 1;
  const values = shown.map((r) => r[1] ?? 0);
  const pressed = open && !!marks && !!column;
  return (
    <>
      <ol className="hb-names" aria-label={name} data-picked={held !== null && held < shown.length ? "" : undefined}>
        {shown.map(([who, v], i) => {
          const others = !!rest && i === rows.length - 1;
          const label = who ?? t(others ? "chart.other" : "value.none");
          const line = (
            <>
              <i style={{ "--part": Math.max(0.006, Math.abs(v ?? 0) / top) } as CSSProperties} />
              <span>{label}</span>
              <b>{v === null ? t("value.none") : measured(locale, v, cellUnit(unit), values, amounts)}</b>
            </>
          );
          return (
            <li key={`${i} ${who}`} data-on={held === i ? "" : undefined} data-minus={(v ?? 0) < 0 ? "" : undefined} data-rest={others ? "" : undefined}>
              {pressed && !others ? (
                <button type="button" className="hb-name" aria-expanded={picked === i} onClick={() => setPicked(picked === i ? null : i)}>
                  {line}
                </button>
              ) : (
                <span className="hb-name">{line}</span>
              )}
              {picked === i && <Acts column={column} value={who} name={label} />}
            </li>
          );
        })}
      </ol>
      {shown.length < rows.length ? <p className="hb-unit">{t("boards.more", { count: rows.length - shown.length })}</p> : note && <div className="hb-unit">{note}</div>}
    </>
  );
}
