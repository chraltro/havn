import { createContext, useContext, useLayoutEffect, useRef } from "react";

export interface Line {
  /** Left out where the chart shows one number per place. */
  name?: string;
  value: string;
  /** The same in full, and how much of the whole it is. */
  exact?: string;
  share?: string;
  /** How much of the whole it is, where `value` says that already. */
  of?: string;
  color?: string;
  /** There is no number for this one here. */
  none?: boolean;
  /** What the others come to. */
  total?: boolean;
}

interface Props {
  x: number;
  y: number;
  width: number;
  height: number;
  head: string;
  lines: Line[];
}

const GAP = 10;
const said = (l: Line) => (l.share ? `${l.value} (${l.share})` : l.value);

/** What the numbers of the chart are counted in, "stopp" or "kr", for the label of a mark. The axis and the bars leave it to the line above them. */
export const CountedIn = createContext<string | null>(null);
/** `text` with that word after it, unless it is there already or `text` is no number. */
export const inWords = (text: string, word: string | null): string => (word && /\d$/.test(text) ? `${text}\u00a0${word}` : text);

/** The ones with a number, where there are any: a name that is not in this place says nothing about it. */
export const told = (lines: Line[]) => (lines.length > 3 && lines.some((l) => !l.none && l.color) ? lines.filter((l) => !l.none) : lines);

/** The box at the pointer. It stays inside the drawing, and out from under the finger. */
export default function Tooltip({ x, y, width, height, head, lines: all }: Props) {
  const lines = told(all);
  const lone = lines.length === 1 && !lines[0].name;
  const counted = useContext(CountedIn);
  const tall = lone ? 52 : 34 + lines.length * 19;
  const over = y - tall - GAP >= 0;
  const top = over ? y - tall - GAP : Math.max(0, Math.min(y - tall / 2, height - tall));
  const box = useRef<HTMLDivElement>(null);
  // How wide it is depends on what it says, so it is placed once that is known.
  useLayoutEffect(() => {
    const it = box.current;
    if (!it) return;
    const wide = it.offsetWidth;
    const at = over ? x - wide / 2 : x < width / 2 ? x + GAP * 1.6 : x - GAP * 1.6 - wide;
    it.style.left = `${Math.max(0, Math.min(at, width - wide))}px`;
  });
  return (
    <div ref={box} className="hv-tip" style={{ maxWidth: Math.max(width, 120), ...(over ? { bottom: `calc(100% - ${y - GAP}px)` } : { top }) }} aria-hidden="true">
      {lone ? (
        <>
          <b>{lines[0].share ? `${inWords(lines[0].value, counted)} (${lines[0].share})` : inWords(lines[0].value, counted)}</b>
          <span>{head}</span>
        </>
      ) : (
        <>
          <span>{head}</span>
          <dl>
            {lines.map((l, i) => (
              <div key={i}>
                {l.color && <i style={{ background: l.color }} />}
                <dt>{l.name}</dt>
                <dd>{said(l)}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}
