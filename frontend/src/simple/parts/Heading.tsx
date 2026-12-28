import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";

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
  useLayoutEffect(() => {
    ref.current?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    document.title = tab ?? `${name} · havn`;
  }, [name, tab]);
  return (
    <h1 ref={ref} tabIndex={-1} className={hidden ? "sv-sr" : undefined}>
      {children ?? name}
    </h1>
  );
}
