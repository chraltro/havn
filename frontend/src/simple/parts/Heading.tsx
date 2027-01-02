import { useContext, useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { usePanel } from "../boards/context";
import { InsideContext } from "../context";

/** Whether the reader moves by the keyboard: the title then shows that it is where they are. */
let keyed = false;
if (typeof document !== "undefined") {
  document.addEventListener("keydown", (e) => e.key === "Tab" && (keyed = true), true);
  document.addEventListener("pointerdown", () => (keyed = false), true);
}

interface Props {
  children?: ReactNode;
  name: string;
  hidden?: boolean;
  /** The window's title when it is not the screen's own: a browser names a saved PDF after it. */
  tab?: string;
}

/** A screen's title. It takes focus when the screen appears, which also announces it. */
export default function Heading({ children, name, hidden, tab }: Props) {
  const ref = useRef<HTMLHeadingElement>(null);
  // A board beside the one that is looked at is not where the reader is.
  const on = usePanel()?.on !== false;
  useLayoutEffect(() => {
    if (!on) return;
    ref.current?.toggleAttribute("data-here", keyed);
    ref.current?.focus({ preventScroll: true });
  }, [on]);
  const inside = useContext(InsideContext);
  useEffect(() => {
    if (!inside && on) document.title = tab ?? `${name} · havn`;
  }, [name, tab, inside, on]);
  if (inside) return <h2 className="sv-inside-title">{children || name}</h2>;
  return (
    <h1 ref={ref} tabIndex={-1} className={hidden ? "sv-sr" : undefined}>
      {children || name}
    </h1>
  );
}
