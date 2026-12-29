import { useContext, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { BarContext } from "../context";

interface Props {
  /** The count or state the actions depend on. */
  left?: ReactNode;
  /** One line above the actions: a lost connection, a failed update. */
  note?: ReactNode;
  children?: ReactNode;
  /** The page is there for what is in the bar, so it does not leave while somebody reads on a phone held upright. */
  stays?: boolean;
}

/**
 * The actions of the current screen, in the bar on the window's bottom edge.
 * The bar itself belongs to SimpleApp: a step moves while it enters, and a
 * fixed element inside a moving one would move with it.
 */
export default function ActionBar({ left, note, children, stays }: Props) {
  const slot = useContext(BarContext);
  const bar = (
    <div className={`sv-bar-in${stays ? " sv-bar-stays" : ""}`}>
      {note && (
        <div className="sv-bar-note" role="alert">
          {note}
        </div>
      )}
      {left && <div className="sv-bar-left">{left}</div>}
      {children && <div className="sv-bar-actions">{children}</div>}
    </div>
  );
  return slot ? createPortal(bar, slot) : bar;
}
