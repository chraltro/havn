import { useEffect, useState, type CSSProperties } from "react";
import { Choose } from "../charts/Held";
import { plainColor } from "../charts/style";
import type { ChartConfig } from "../charts/types";
import { tr } from "../simple/strings";
import type { Locale } from "../simple/types";
import ColorField from "./ColorField";

type Scale = NonNullable<ChartConfig["valueColors"]>;

/** As engine/dashboards/look.py has them (SCALED): between green and red the usual yellow is brown. */
const [GREEN, YELLOW, RED] = ["light-dark(#2b9348, #3fb160)", "light-dark(#f0b400, #f5c542)", "light-dark(#d62839, #f0525f)"];
const READY = { up: [GREEN, YELLOW, RED], down: [RED, YELLOW, GREEN] };
const MOST = 7;

/** What somebody has typed as a number: "1 500 000", "1,500,000" and "2,5" are all ones. */
const numberIn = (said: string) => (said.trim() ? Number(said.replace(/\s/g, "").replace(/,(?=\d{3}(\D|$))/g, "").replace(",", ".")) : NaN);

const same = (a: string[], b: string[]) => a.length === b.length && a.every((c, i) => c === b[i]);

interface Props {
  value: ChartConfig["valueColors"];
  locale: Locale;
  onChange: (scale: Scale | null) => void;
  /** How a list, a field and a button look where this stands. */
  look: Partial<Record<"row" | "of" | "select" | "swatch" | "input" | "button", { className?: string; style?: CSSProperties }>>;
}

/** Colours that follow the number: a ready scale, or colours of one's own, and where each of them begins. */
export default function ValueColors({ value, locale, onChange, look }: Props) {
  const colors = value?.colors ?? [];
  const settled = colors.slice(1).map((_, i) => (value?.limits?.[i] === undefined ? "" : value.limits![i].toLocaleString(locale === "nb" ? "nb-NO" : "en-GB", { maximumFractionDigits: 10 })));
  const [typed, setTyped] = useState(settled);
  const known = settled.join("|");
  useEffect(() => setTyped(known ? known.split("|") : []), [known, colors.length]);
  const now = !colors.length ? "" : same(colors, READY.up) ? "up" : same(colors, READY.down) ? "down" : "own";
  /** The limits count when there is one between each of the colours. */
  const limitsOf = (said: string[], n: number) => {
    const all = said.slice(0, n - 1).map(numberIn);
    return all.length === n - 1 && all.every(Number.isFinite) ? all : null;
  };
  const say = (next: string[], said = typed) => onChange({ colors: next, limits: limitsOf(said, next.length) });
  return (
    <>
      <label {...look.row}>
        <span {...look.of}>{tr(locale, "scale.follow")}</span>
        <Choose
          {...look.select}
          value={now}
          onChange={(e) => {
            const chosen = e.target.value;
            if (chosen === "up" || chosen === "down") say(READY[chosen]);
            else if (!chosen) onChange(null);
          }}
        >
          <option value="">{tr(locale, "scale.none")}</option>
          <option value="up">{tr(locale, "scale.up")}</option>
          <option value="down">{tr(locale, "scale.down")}</option>
          {now === "own" && <option value="own">{tr(locale, "scale.own")}</option>}
        </Choose>
      </label>
      {colors.length > 0 && (
        <div className="hv-steps">
          {colors.map((c, i) => (
            <div key={i}>
              <ColorField
                settled
                locale={locale}
                {...look.swatch}
                aria-label={tr(locale, "scale.colour", { number: i + 1 })}
                value={plainColor(c) ?? "#808080"}
                onChange={(hex) => say(colors.map((was, at) => (at === i ? hex : was)))}
              />
              {i === 0 ? (
                <span>{tr(locale, "scale.lowest")}</span>
              ) : (
                <label>
                  <span>{tr(locale, "scale.from")}</span>
                  <input
                    type="text"
                    inputMode="decimal"
                    {...look.input}
                    value={typed[i - 1] ?? ""}
                    placeholder={tr(locale, i === colors.length - 1 ? "scale.highest" : "scale.between")}
                    onChange={(e) => setTyped(colors.slice(1).map((_, at) => (at === i - 1 ? e.target.value : (typed[at] ?? ""))))}
                    onBlur={() => typed.join("|") !== known && say(colors)}
                    onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                  />
                </label>
              )}
              {colors.length > 2 && (
                <button
                  type="button"
                  {...look.button}
                  aria-label={tr(locale, "scale.remove", { number: i + 1 })}
                  onClick={() => say(colors.filter((_, at) => at !== i), typed.filter((_, at) => at !== Math.max(0, i - 1)))}
                >
                  &times;
                </button>
              )}
            </div>
          ))}
          {colors.length < MOST && (
            <button type="button" {...look.button} onClick={() => say([...colors, colors[colors.length - 1]], [...typed, ""])}>
              {tr(locale, "scale.add")}
            </button>
          )}
          {typed.some((s) => s.trim()) && !limitsOf(typed, colors.length) && <p>{tr(locale, "scale.all")}</p>}
        </div>
      )}
    </>
  );
}
