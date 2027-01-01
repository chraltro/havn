import type { AnchorHTMLAttributes, MouseEvent } from "react";
import { isSimplePath, rememberView } from "../entry";
import { navigate, readAhead } from "../route";

/**
 * A link inside the simple view moves without a page load. The engineer view
 * is a different application: that link is an ordinary one, and following it
 * makes it the view "/" opens for as long as the tab is open.
 */
export default function Link({ href, onClick, state, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string; state?: unknown }) {
  const click = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented) return;
    const inside = isSimplePath(href.split("?")[0]);
    if (!inside) rememberView("engineer");
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !inside) return;
    e.preventDefault();
    navigate(href, { top: true, state });
  };
  // What the page needs is asked for when somebody reaches for the link, not when they have pressed it.
  const reach = () => void readAhead(href);
  return <a href={href} onPointerEnter={reach} onPointerDown={reach} onFocus={reach} {...rest} onClick={click} />;
}
