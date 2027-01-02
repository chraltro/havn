import { useEffect, useId, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import { useCopy } from "../context";
import { EASE, reducedMotion } from "../motion";
import { useBackCloses } from "../useBackCloses";
import { FieldContext, type Picked } from "./context";
import { useKeys } from "./useKeys";
import { usePullDown } from "./usePullDown";

const GROW_MS = 320;
const SHRINK_MS = 240;

const move = (el: Element | null | undefined, frames: Keyframe[], duration: number, more: KeyframeAnimationOptions = {}) => el?.animate?.(frames, { duration, easing: EASE, fill: "both", ...more });

interface Props {
  /** The field on the board it grows from, and shrinks back to. */
  from: HTMLElement;
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  /** What is done with it, at the end. */
  foot?: ReactNode;
  /** Closes it the way its button does. */
  handle?: RefObject<(() => void) | null>;
}

/** The ground of a field, laid over the window. Only `transform` is moved, which a phone does without drawing anything again. */
const placed = (from: HTMLElement, by = 0) => {
  const at = from.getBoundingClientRect();
  return `translate(${at.left}px, ${at.top - by}px) scale(${at.width / window.innerWidth}, ${at.height / window.innerHeight})`;
};

/** What an element says of itself, as React wants it. */
const own = (style: CSSStyleDeclaration | undefined): CSSProperties => Object.fromEntries(Array.from((style ?? []) as ArrayLike<string>).map((k) => [k.startsWith("--") ? k : k.replace(/-(\w)/g, (_, c) => c.toUpperCase()), style!.getPropertyValue(k)]));

/**
 * A field that has grown to the whole window. Its ground stretches, its heading travels, and the rest comes in under it.
 * It can be closed at any moment, also while it grows: with the button, Escape, the phone's Back, or by pulling it down.
 */
export default function Grown({ from, title, onClose, children, foot, handle }: Props) {
  const { t } = useCopy();
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const ground = useRef<HTMLDivElement>(null);
  const roll = useRef<HTMLDivElement>(null);
  const [leaving, setLeaving] = useState(false);
  const [picked, pick] = useState<Picked | null>(null);
  const field = useMemo(() => ({ open: true, picked, pick }), [picked]);
  const keys = useKeys();
  const pulled = useRef(0);
  const shut = useRef(onClose);
  shut.current = onClose;

  useLayoutEffect(() => {
    if (reducedMotion() || !ground.current?.animate) return;
    from.style.visibility = "hidden";
    move(ground.current, [{ transform: placed(from) }, { transform: "none" }], GROW_MS);
    const [was, now] = [from.querySelector("h2"), roll.current?.querySelector("h2")].map((el) => el?.getBoundingClientRect());
    if (was && now) move(roll.current!.querySelector("h2"), [{ transform: `translate(${was.left - now.left}px, ${was.top - now.top}px)` }, { transform: "none" }], GROW_MS);
    move(roll.current?.querySelector(".hb-grown-body"), [{ opacity: 0, transform: "translateY(18px)" }, { opacity: 1, transform: "none" }], 280, { delay: 90 });
    return () => void (from.style.visibility = "");
  }, [from]);

  const close = () => {
    if (leaving) return;
    setLeaving(true);
    from.style.visibility = "";
    if (reducedMotion() || !ground.current?.animate || !from.isConnected) return shut.current();
    const by = pulled.current;
    box.current!.style.transform = "";
    move(roll.current, [{ opacity: 1, transform: `translateY(${by}px)` }, { opacity: 0, transform: `translateY(${by}px)` }], 110);
    const last = move(ground.current, [{ transform: `translateY(${by}px)`, opacity: 1 }, { transform: placed(from), opacity: 1, offset: 0.85 }, { transform: placed(from), opacity: 0 }], SHRINK_MS);
    // A window that is not drawn finishes no animation.
    const over = setTimeout(() => shut.current(), SHRINK_MS + 200);
    void last?.finished.then(() => (clearTimeout(over), shut.current()), () => {});
  };
  const now = useRef(close);
  now.current = close;
  useBackCloses(!leaving, () => now.current());

  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("sv-locked");
    return () => root.classList.remove("sv-locked");
  }, []);

  usePullDown(roll, box, (by) => {
    pulled.current = by;
    close();
  });
  useImperativeHandle(handle, () => () => now.current());

  // It keeps the colours it had on the board: its own, its dashboard's, or those its place gives it.
  const [dress] = useState(() => {
    const board = from.closest<HTMLElement>(".sv-board");
    return { board: board?.classList.contains("sv-themed") ? " sv-themed-in" : "", tone: [...from.classList].filter((c) => c.startsWith("hb-")).join(" "), styles: [board?.style, from.style].map(own) };
  });
  return createPortal(
    <FieldContext.Provider value={field}>
      <FocusTrap className={`sv hb hb-grown${keys ? "" : " hb-quiet"}${dress.board}`} labelledBy={id} onEscape={close}>
        <div ref={box} className="hb-grown-box" inert={leaving} style={dress.styles[0]}>
         <div className={`hb-grown-in ${dress.tone}`} style={dress.styles[1]}>
          <div ref={ground} className="hb-ground" />
          <div ref={roll} className="hb-roll">
            <div className="hb-width">
              <h2 id={id}>{title}</h2>
              <button type="button" className="hb-close" onClick={close}>
                {t("action.close")}
              </button>
              <div className="sv-tile hb-grown-body">
                {children}
                {foot && <div className="hb-grown-foot">{foot}</div>}
              </div>
            </div>
          </div>
         </div>
        </div>
      </FocusTrap>
    </FieldContext.Provider>,
    document.body,
  );
}
