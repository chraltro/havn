import type { AnchorHTMLAttributes, MouseEvent } from "react";
import { isSimplePath, rememberView } from "../entry";
import { navigate } from "../route";

/**
 * A link inside the simple view moves without a page load. The engineer view
 * is a different application: that link is an ordinary one, and following it
 * makes it the view "/" opens from then on.
 */
export default function Link({ href, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
  const click = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented) return;
    const inside = isSimplePath(href.split("?")[0]);
    if (!inside) rememberView("engineer");
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !inside) return;
    e.preventDefault();
    navigate(href);
    window.scrollTo?.(0, 0);
  };
  return <a href={href} onClick={click} {...rest} />;
}
