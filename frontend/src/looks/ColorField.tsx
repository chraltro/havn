import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useBrand } from "../charts/brand";
import { useLanguage } from "../simple/language";
import { tr } from "../simple/strings";
import type { Locale } from "../simple/types";
import "./looks.css";

/** `#rrggbb` for a colour written that way, short or without its `#`; null for anything else. */
export function hexOf(text: string): string | null {
  const t = text.trim().toLowerCase().replace(/^#/, "");
  if (/^[0-9a-f]{3}$/.test(t)) return `#${[...t].map((c) => c + c).join("")}`;
  return /^[0-9a-f]{6}$/.test(t) ? `#${t}` : null;
}

interface PanelProps {
  value: string;
  onPick: (hex: string) => void;
  /** The browser's own field reports every shade on the way; a page that saves each change waits for the last. */
  settled?: boolean;
  locale?: Locale;
  /** The colours that stand first; those of the look the page stands on when left out. */
  colors?: string[];
  close?: () => void;
}

/** The colours of the look first, a field for the code, and the browser's own way of mixing one. */
export function ColorChoices({ value, onPick, settled, locale = "en", colors, close }: PanelProps) {
  const brand = useBrand();
  const first = colors ?? brand?.colors ?? [];
  const [code, setCode] = useState(value);
  useEffect(() => setCode(value), [value]);
  const good = hexOf(code);
  const id = useId();
  const mixer = useRef<HTMLInputElement>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  useEffect(() => {
    const el = mixer.current!;
    const event = settled ? "change" : "input";
    const said = () => pick.current(el.value);
    el.addEventListener(event, said);
    return () => el.removeEventListener(event, said);
  }, [settled]);
  const use = () => {
    if (!good) return;
    onPick(good);
    close?.();
  };
  return (
    <div className="hv-colors">
      {first.length > 0 && (
        <div className="hv-colors-first" role="group" aria-label={brand?.name && !colors ? brand.name : tr(locale, "looks.colours")}>
          {first.map((c) => (
            <button
              key={c}
              type="button"
              className="hv-chip"
              style={{ background: c }}
              aria-label={c}
              title={c}
              aria-pressed={c === hexOf(value)}
              onClick={() => {
                onPick(c);
                close?.();
              }}
            />
          ))}
        </div>
      )}
      <label htmlFor={`${id}-code`}>{tr(locale, "looks.code")}</label>
      <span className="hv-colors-row">
        <input
          id={`${id}-code`}
          type="text"
          spellCheck={false}
          autoComplete="off"
          value={code}
          aria-invalid={!good}
          onChange={(e) => setCode(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            e.stopPropagation();
            use();
          }}
        />
        <button type="button" disabled={!good} onClick={use}>
          {tr(locale, "looks.use")}
        </button>
      </span>
      <label className="hv-colors-row">
        <input ref={mixer} type="color" defaultValue={hexOf(value) ?? "#808080"} key={hexOf(value) && settled ? value : "one"} />
        <span>{tr(locale, "looks.mix")}</span>
      </label>
    </div>
  );
}

interface FieldProps extends Omit<PanelProps, "onPick" | "close"> {
  onChange: (hex: string) => void;
  "aria-label"?: string;
  style?: CSSProperties;
  className?: string;
  /** No colour is chosen: the field shows the one in use, and says that nobody chose it. */
  unset?: boolean;
  /** Open from the start: somebody has just asked for it. */
  begin?: boolean;
}

/** A colour in a form. It opens the colours of the look, a field for the code and a mixer beside it. */
export default function ColorField({ value, onChange, settled, locale: said, colors, style, className, unset, begin = false, ...rest }: FieldProps) {
  const chosen = useLanguage(undefined);
  const locale = said ?? chosen ?? "en";
  const at = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(begin);
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    if (!open) return setPlace(null);
    const [from, size] = [at.current!.getBoundingClientRect(), box.current!.getBoundingClientRect()];
    const under = from.bottom + 6 + size.height <= window.innerHeight - 8;
    setPlace({ left: Math.max(8, Math.min(from.left, window.innerWidth - size.width - 8)), top: Math.max(8, under ? from.bottom + 6 : from.top - 6 - size.height) });
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => !box.current?.contains(e.target as Node) && e.target !== at.current && setOpen(false);
    const moved = (e: Event) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", away, true);
    window.addEventListener("scroll", moved, true);
    window.addEventListener("resize", moved);
    box.current?.querySelector<HTMLElement>("button, input")?.focus();
    return () => {
      document.removeEventListener("pointerdown", away, true);
      window.removeEventListener("scroll", moved, true);
      window.removeEventListener("resize", moved);
    };
  }, [open]);
  const close = () => {
    setOpen(false);
    at.current?.focus();
  };
  return (
    <>
      <input
        {...rest}
        ref={at}
        type="color"
        className={className}
        style={{ ...style, ...(unset ? { opacity: 0.55 } : {}) }}
        title={unset ? tr(locale, "looks.unset") : value}
        aria-haspopup="dialog"
        aria-expanded={open}
        value={hexOf(value) ?? "#808080"}
        // The browser's own field is one of the choices in the box, and not the only one.
        onClick={(e) => {
          e.preventDefault();
          setOpen(!open);
        }}
        onChange={(e) => onChange(e.target.value)}
      />
      {open &&
        createPortal(
          <div
            ref={box}
            className="hv-colors-box"
            role="dialog"
            aria-label={rest["aria-label"] ?? tr(locale, "looks.colours")}
            style={place ?? { left: 0, top: 0, visibility: "hidden" }}
            // The box stands in what it was opened from, which has its own answer to a press and to Escape.
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
            onPointerDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => {
              if (e.key !== "Escape") return;
              e.stopPropagation();
              close();
            }}
          >
            <ColorChoices value={unset ? "" : value} onPick={onChange} settled={settled} locale={locale} colors={colors} close={close} />
          </div>,
          document.body,
        )}
    </>
  );
}

/** Up to eight colours in the order they are given out. */
export function ColorRow({ colors, onChange, locale = "en", label }: { colors: string[]; onChange: (colors: string[]) => void; locale?: Locale; label: string }) {
  return (
    <span className="hv-color-row" role="group" aria-label={label}>
      {colors.map((c, i) => (
        <span key={i} className="hv-color-one">
          <ColorField
            settled
            value={c}
            colors={[]}
            locale={locale}
            aria-label={tr(locale, "looks.number", { count: i + 1 })}
            onChange={(hex) => onChange(colors.map((o, j) => (j === i ? hex : o)))}
          />
          <button type="button" aria-label={tr(locale, "looks.remove_colour", { count: i + 1 })} title={tr(locale, "looks.remove_colour", { count: i + 1 })} onClick={() => onChange(colors.filter((_, j) => j !== i))}>
            &times;
          </button>
        </span>
      ))}
      {colors.length < 8 && (
        <button type="button" className="hv-color-add" onClick={() => onChange([...colors, NEXT.find((c) => !colors.includes(c))!])}>
          {tr(locale, "looks.add_colour")}
        </button>
      )}
    </span>
  );
}

/** What a new colour in a row begins as, before somebody chooses. */
const NEXT = ["#12355b", "#e4572e", "#8a95a5", "#2e8b57", "#f2b134", "#6c4a9e", "#1f9ed1", "#a23b52"];
