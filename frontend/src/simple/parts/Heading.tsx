import { useEffect, useRef, type ReactNode } from "react";

/** A screen's title. It takes focus when the screen appears, which also announces it. */
export default function Heading({ children, name, hidden }: { children?: ReactNode; name: string; hidden?: boolean }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    document.title = `${name} · havn`;
  }, [name]);
  return (
    <h1 ref={ref} tabIndex={-1} className={hidden ? "sv-sr" : undefined}>
      {children ?? name}
    </h1>
  );
}
