import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { useBrand } from "../charts/brand";
import { inkOn } from "../charts/style";
import { periodText } from "../charts/format";
import type { Locale } from "../simple/types";
import { isSet, numberText, optionText, RELATIVE, relativeDates, say, shownAs, valueText, type Choices, type PageFilter } from "./words";
import "./slicer.css";

interface Props {
  filter: PageFilter;
  value: unknown;
  /** Left out on paper, on a wall and in a copy somebody was sent: then it says what is chosen. */
  set?: (value: unknown) => void;
  load?: () => Promise<Choices>;
  locale: Locale;
  /** False where the page has the name over it already. */
  named?: boolean;
  /** It is set to a name this reader may not see. */
  unseen?: boolean;
}

const DAY = 86_400_000;

/** One filter that stands on the page, drawn the way its maker chose. */
export default function Slicer({ filter, value, set, load, locale, named = true, unseen }: Props) {
  const id = useId();
  const accent = useBrand()?.palette?.[0];
  const way = shownAs(filter);
  const [got, setGot] = useState<Choices | null>(null);
  const [failed, setFailed] = useState(false);
  const asks = !!set && !!load && ((filter.type === "dropdown" || filter.type === "multi_select") || way === "slider");
  useEffect(() => {
    if (!asks) return undefined;
    let gone = false;
    setFailed(false);
    load!().then((r) => !gone && setGot(r), () => !gone && setFailed(true));
    return () => {
      gone = true;
    };
  }, [asks, filter.id, filter.column]); // eslint-disable-line react-hooks/exhaustive-deps
  const name = filter.label || filter.column;
  return (
    <div className="hv-slicer" role="group" aria-labelledby={named ? id : undefined} aria-label={named ? undefined : name} style={accent ? ({ "--hv-chosen": accent, "--hv-on-chosen": inkOn(accent) } as CSSProperties) : undefined}>
      {named && <span id={id} className="hv-slicer-name">{name}</span>}
      {unseen && <span className="hv-slicer-note">{say(locale, "hidden")}</span>}
      {!set ? !unseen && <span className="hv-slicer-said">{valueText(locale, value)}</span> : failed ? <span role="alert" className="hv-slicer-note">{say(locale, "failed")}</span>
        : <Control filter={filter} way={way} value={value} set={(v) => set(isSet(v) ? v : null)} got={got} locale={locale} name={name} />}
    </div>
  );
}

function Control({ filter, way, value, set, got, locale, name }: { filter: PageFilter; way: string; value: unknown; set: (v: unknown) => void; got: Choices | null; locale: Locale; name: string }) {
  if (filter.type === "date_range") {
    if (way === "buttons") return <Dates value={value} set={set} locale={locale} />;
    if (way === "slider" && got?.low && got.high) return <Slide value={value} set={set} low={String(got.low)} high={String(got.high)} dates locale={locale} name={name} />;
    return <Ends value={value} set={set} type="date" locale={locale} name={name} />;
  }
  if (filter.type === "number_range") {
    if (way === "slider" && got && typeof got.low === "number" && typeof got.high === "number" && got.low < got.high)
      return <Slide value={value} set={set} low={got.low} high={got.high} locale={locale} name={name} />;
    return <Ends value={value} set={set} type="number" locale={locale} name={name} />;
  }
  if (filter.type === "toggle")
    return (
      <span className="hv-slicer-buttons">
        <button type="button" aria-pressed={!value} onClick={() => set(null)}>{say(locale, "all")}</button>
        <button type="button" aria-pressed={!!value} onClick={() => set(true)}>{say(locale, "yes")}</button>
      </span>
    );
  if (filter.type !== "dropdown" && filter.type !== "multi_select") return <Typed value={String(value ?? "")} set={set} type="text" label={name} placeholder={filter.placeholder || say(locale, "search")} />;
  const several = filter.type === "multi_select";
  const chosen = Array.isArray(value) ? value.map(String) : isSet(value) ? [String(value)] : [];
  // What is chosen stays in sight, also when the data has no such value now.
  const options = [...new Set([...(got?.options ?? []).filter(Boolean), ...chosen])];
  const toggle = (o: string) => set(chosen.includes(o) ? (several ? chosen.filter((c) => c !== o) : null) : several ? [...chosen, o] : o);
  if (way === "buttons")
    return (
      <span className="hv-slicer-buttons">
        <button type="button" aria-pressed={!chosen.length} onClick={() => set(null)}>{say(locale, "all")}</button>
        {options.map((o) => <button key={o} type="button" aria-pressed={chosen.includes(o)} onClick={() => toggle(o)}>{optionText(locale, o)}</button>)}
      </span>
    );
  const open = <Open options={options} chosen={chosen} toggle={toggle} clear={() => set(null)} several={several} locale={locale} />;
  if (way === "list") return open;
  if (several) return <Menu name={name} said={chosen.length ? valueText(locale, chosen) : say(locale, "all")}>{open}</Menu>;
  return (
    <select aria-label={name} value={chosen[0] ?? ""} onChange={(e) => set(e.target.value || null)}>
      <option value="">{say(locale, "all")}</option>
      {options.map((o) => <option key={o} value={o}>{optionText(locale, o)}</option>)}
    </select>
  );
}

/** A button that opens what is inside over the page, whatever the filter stands in. */
function Menu({ name, said, children }: { name: string; said: string; children: ReactNode }) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const place = () => {
    const at = button.current!.getBoundingClientRect();
    const room = Math.max(window.innerHeight - at.bottom, at.top) - 16;
    const up = window.innerHeight - at.bottom < Math.min(room, 320);
    Object.assign(list.current!.style, {
      left: `${Math.max(8, Math.min(at.left, window.innerWidth - Math.max(at.width, 240) - 8))}px`,
      width: `${Math.max(at.width, 240)}px`,
      maxHeight: `${Math.min(room, 360)}px`,
      top: up ? "auto" : `${at.bottom + 4}px`,
      bottom: up ? `${window.innerHeight - at.top + 4}px` : "auto",
    });
  };
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    // The numbers above it change with every tick, and the page with them. It stays by its button, and goes when that is out of sight.
    let next = 0;
    const follow = () => {
      const at = button.current?.getBoundingClientRect();
      if (at && (at.bottom < 0 || at.top > window.innerHeight)) return list.current?.hidePopover();
      if (at) place();
      next = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(next);
  }, [open]);
  return (
    <>
      <button ref={button} type="button" className="hv-slicer-menu" popoverTarget={id} aria-label={`${name}: ${said}`}>{said}</button>
      <div ref={list} id={id} popover="auto" className="hv-slicer-over" onToggle={(e) => setOpen(e.newState === "open")}>{children}</div>
    </>
  );
}

/** A list that is open all the time, with a box for each name. */
function Open({ options, chosen, toggle, clear, several, locale }: { options: string[]; chosen: string[]; toggle: (o: string) => void; clear: () => void; several: boolean; locale: Locale }) {
  const group = useId();
  const [asked, setAsked] = useState("");
  const found = asked ? options.filter((o) => optionText(locale, o).toLowerCase().includes(asked.toLowerCase())) : options;
  return (
    <>
      {options.length > 10 && <input type="search" value={asked} placeholder={say(locale, "search")} aria-label={say(locale, "search")} onChange={(e) => setAsked(e.target.value)} />}
      <span className="hv-slicer-list">
        <label><input type={several ? "checkbox" : "radio"} name={group} checked={!chosen.length} onChange={clear} /><span>{say(locale, "all")}</span></label>
        {found.map((o) => (
          <label key={o}><input type={several ? "checkbox" : "radio"} name={group} checked={chosen.includes(o)} onChange={() => toggle(o)} /><span>{optionText(locale, o)}</span></label>
        ))}
        {!found.length && <span className="hv-slicer-note">{say(locale, "none")}</span>}
      </span>
    </>
  );
}

/** The dates that move with the days, as buttons. */
function Dates({ value, set, locale }: { value: unknown; set: (v: unknown) => void; locale: Locale }) {
  const now = (value ?? null) as { from?: string; to?: string } | null;
  const known = RELATIVE.map((r) => [r, relativeDates(r)] as const);
  // In January this month, this quarter and this year are the same days. Then it is the one that was pressed.
  const [pressed, setPressed] = useState("");
  const same = known.filter(([, d]) => now?.from === d.from && now?.to === d.to).map(([r]) => r);
  const on = same.find((r) => r === pressed) ?? same[0];
  return (
    <span className="hv-slicer-buttons">
      <button type="button" aria-pressed={!now} onClick={() => set(null)}>{say(locale, "everything")}</button>
      {known.map(([r, d]) => <button key={r} type="button" aria-pressed={on === r} onClick={() => { setPressed(r); set(d); }}>{say(locale, r)}</button>)}
      {now && !on && <button type="button" aria-pressed onClick={() => set(null)}>{valueText(locale, now)}</button>}
    </span>
  );
}

/** A field that is sent when it is left or Enter is pressed, not for every letter. */
function Typed({ value, set, type, label, placeholder }: { value: string; set: (v: string) => void; type: string; label: string; placeholder?: string }) {
  const [typed, setTyped] = useState(value);
  useEffect(() => setTyped(value), [value]);
  const send = () => typed.trim() !== value && set(typed.trim());
  return <input type={type} value={typed} aria-label={label} placeholder={placeholder} onChange={(e) => setTyped(e.target.value)} onBlur={send} onKeyDown={(e) => e.key === "Enter" && send()} />;
}

function Ends({ value, set, type, locale, name }: { value: unknown; set: (v: unknown) => void; type: "date" | "number"; locale: Locale; name: string }) {
  const [low, high] = type === "date" ? (["from", "to"] as const) : (["min", "max"] as const);
  const now = (value ?? {}) as Record<string, unknown>;
  const put = (side: string) => (typed: string) => {
    const next = { [low]: now[low] ?? null, [high]: now[high] ?? null, [side]: typed === "" ? null : type === "number" ? Number(typed) : typed };
    set(next[low] === null && next[high] === null ? null : next);
  };
  return (
    <span className="hv-slicer-ends">
      <Typed type={type} label={`${name}: ${say(locale, "from")}`} value={String(now[low] ?? "")} placeholder={say(locale, "from")} set={put(low)} />
      <Typed type={type} label={`${name}: ${say(locale, "to")}`} value={String(now[high] ?? "")} placeholder={say(locale, "to")} set={put(high)} />
    </span>
  );
}

/** Dates as the numbers of a line, and back: `from` and `to` are the first and the last day of a step. */
const PER_DAY = {
  at: (d: string) => Math.round(Date.parse(`${d.slice(0, 10)}T00:00:00Z`) / DAY),
  from: (n: number) => new Date(n * DAY).toISOString().slice(0, 10),
  to: (n: number) => new Date(n * DAY).toISOString().slice(0, 10),
  grain: "day",
};
const PER_MONTH = {
  at: (d: string) => Number(d.slice(0, 4)) * 12 + Number(d.slice(5, 7)) - 1,
  from: (n: number) => new Date(Date.UTC(Math.floor(n / 12), n % 12, 1)).toISOString().slice(0, 10),
  to: (n: number) => new Date(Date.UTC(Math.floor(n / 12), (n % 12) + 1, 0)).toISOString().slice(0, 10),
  grain: "month",
};

/** A line with a handle at each end. The page follows when a handle is let go. */
function Slide({ value, set, low, high, dates, locale, name }: { value: unknown; set: (v: unknown) => void; low: string | number; high: string | number; dates?: boolean; locale: Locale; name: string }) {
  // Data that begin and end on the first of a month have a row per month: one step is a month there.
  const by = String(low).endsWith("-01") && String(high).endsWith("-01") ? PER_MONTH : PER_DAY;
  const [least, most] = dates ? [by.at(String(low)), by.at(String(high))] : [Number(low), Number(high)];
  const now = (value ?? {}) as Record<string, string | number | null | undefined>;
  const at = (v: string | number | null | undefined, or: number) => (v === null || v === undefined || v === "" ? or : Math.min(most, Math.max(least, dates ? by.at(String(v)) : Number(v))));
  const [from, to] = [at(dates ? now.from : now.min, least), at(dates ? now.to : now.max, most)];
  const [held, setHeld] = useState<[number, number]>([from, to]);
  useEffect(() => setHeld([from, to]), [from, to]);
  const whole = dates || (Number.isInteger(least) && Number.isInteger(most));
  const step = whole ? Math.max(1, Math.round((most - least) / 500)) : (most - least) / 200;
  const range = ([a, b]: [number, number]) => (dates ? { from: a <= least ? null : by.from(a), to: b >= most ? null : by.to(b) } : { min: a <= least ? null : a, max: b >= most ? null : b });
  const send = () => {
    if (held[0] === from && held[1] === to) return;
    set(held[0] <= least && held[1] >= most ? null : range(held));
  };
  const said = (n: number) => (dates ? periodText(locale, by.from(n), by.grain) : numberText(locale, n));
  const part = (n: number) => ((n - least) / (most - least || 1)) * 100;
  const end = (i: 0 | 1) => (
    <input type="range" min={least} max={most} step={step} value={held[i]} aria-label={`${name}: ${say(locale, i ? "to" : "from")}`} aria-valuetext={said(held[i])}
      onChange={(e) => {
        const n = Number(e.target.value);
        // The far end can always be reached, whatever the steps come to.
        const v = most - n < step ? most : n;
        setHeld(([a, b]) => (i ? [a, Math.max(a, v)] : [Math.min(b, v), b]));
      }}
      onPointerUp={send} onKeyUp={send} onBlur={send} />
  );
  return (
    <span className="hv-slicer-slide">
      <span className="hv-slicer-line" style={{ "--from": `${part(held[0])}%`, "--to": `${part(held[1])}%` } as CSSProperties}>
        {end(0)}
        {end(1)}
      </span>
      <span className="hv-slicer-span"><span>{said(held[0])}</span><span>{said(held[1])}</span></span>
    </span>
  );
}
