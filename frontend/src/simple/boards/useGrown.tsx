import { useRef, useState, type MouseEvent, type ReactNode } from "react";
import Link from "../parts/Link";
import { useCopy } from "../context";
import Grown from "./Grown";

const CONTROLS = "button, input, select, textarea, [role=slider], [contenteditable]";

interface Opened {
  title: ReactNode;
  /** The whole answer the field is made of. */
  href?: string | null;
  state?: unknown;
  children: ReactNode;
}

/**
 * A press on a field lets it grow to the whole window. The link in it is a link still: pressed with Ctrl it opens the
 * whole answer in another tab.
 */
export function useGrown(on: boolean) {
  const { t } = useCopy();
  const [from, setFrom] = useState<HTMLElement | null>(null);
  const close = useRef<(() => void) | null>(null);
  const press = on
    ? (e: MouseEvent<HTMLElement>) => {
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        if ((e.target as HTMLElement).closest(CONTROLS) || window.getSelection?.()?.toString()) return;
        e.preventDefault();
        e.stopPropagation();
        setFrom(e.currentTarget);
      }
    : undefined;
  const grown = ({ title, href, state, children }: Opened) =>
    from && (
      <Grown
        from={from}
        title={title}
        handle={close}
        onClose={() => setFrom(null)}
        foot={
          href && (
            <Link className="sv-btn" href={href} state={state}>
              {t("tile.open")}
            </Link>
          )
        }
      >
        {children}
      </Grown>
    );
  return { press, grown, close: () => close.current?.() };
}
