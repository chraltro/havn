import { createContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { topInPlace } from "../topInPlace";
import { animate, ENTER_MS, HEIGHT_MS, LEAVE_MS, reducedMotion } from "../motion";

/** True for a step on its way out: its actions no longer belong to the current step. */
export const LeavingContext = createContext(false);

/** Shows one step at a time: the old one fades out, then the new one fades in and rises. */
export default function StepFrame({ id, children }: { id: string; children: ReactNode }) {
  const [shownId, setShownId] = useState(id);
  const last = useRef(children);
  const box = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const heightBefore = useRef(0);
  const leaving = shownId !== id;
  if (!leaving) last.current = children;

  useEffect(() => {
    if (!leaving) return;
    inner.current?.animate?.([{ opacity: 1 }, { opacity: 0 }], { duration: LEAVE_MS, fill: "forwards" });
    const timer = setTimeout(() => {
      heightBefore.current = box.current?.offsetHeight ?? 0;
      setShownId(id);
    }, LEAVE_MS);
    return () => clearTimeout(timer);
  }, [leaving, id]);

  useLayoutEffect(() => {
    if (!heightBefore.current || !box.current || !inner.current) return;
    window.scrollTo(0, 0);
    topInPlace();
    if (reducedMotion()) {
      animate(inner.current, [{ opacity: 0 }, { opacity: 1 }], ENTER_MS);
      return;
    }
    animate(box.current, [{ height: `${heightBefore.current}px` }, { height: `${inner.current.offsetHeight}px` }], HEIGHT_MS);
    animate(
      inner.current,
      [
        { opacity: 0, transform: "translateY(6px)" },
        { opacity: 1, transform: "none" },
      ],
      ENTER_MS,
    );
  }, [shownId]);

  return (
    <div ref={box}>
      <div ref={inner} key={shownId} inert={leaving}>
        <LeavingContext.Provider value={leaving}>{last.current}</LeavingContext.Provider>
      </div>
    </div>
  );
}
