import { useEffect, useId, useRef, useState } from "react";
import { inWindow, useDismiss } from "../a11y";

/**
 * A button with a list under it, for what a page can do and nobody needs in
 * front of them all day. Every line may say in a few words what it is for.
 *
 * `items`: { label, about, onPick, onPreload, active, on, danger, off }. A falsy one is left out,
 * and with none at all there is no button. `on` makes a line something that is on or off.
 * `floating` puts the list above whatever would cut it off, such as a table that scrolls.
 */
export function Menu({ items, label, title, className = "", align = "left", head, disabled, floating = false, children }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const opener = useRef(null);
  const list = useRef(null);
  const id = useId();
  useDismiss(open, () => setOpen(false), [box], opener);
  useEffect(() => {
    if (open) list.current?.querySelector("[role^=menuitem]")?.focus({ preventScroll: true });
  }, [open]);
  useEffect(() => {
    if (!open || !floating) return undefined;
    const close = (e) => { if (!list.current?.contains(e.target)) setOpen(false); };
    window.addEventListener("scroll", close, true);
    return () => window.removeEventListener("scroll", close, true);
  }, [open, floating]);
  const all = items.filter(Boolean);
  if (!all.length) return null;
  const place = (el) => {
    list.current = el;
    if (el && floating) {
      // Above everything, where the browser can: a cell that stays in place would otherwise cover it.
      if (el.showPopover && !el.matches(":popover-open")) { el.popover = "manual"; el.showPopover(); }
      const at = opener.current.getBoundingClientRect();
      Object.assign(el.style, { position: "fixed", top: `${at.bottom + 6}px`, left: align === "right" ? "auto" : `${at.left}px`, right: align === "right" ? `${document.documentElement.clientWidth - at.right}px` : "auto" });
    }
    inWindow(el);
  };
  const onKeyDown = (e) => {
    if (e.key === "Tab") setOpen(false);
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const lines = [...list.current.querySelectorAll("[role^=menuitem]:not(:disabled)")];
    const now = lines.indexOf(document.activeElement);
    const to = { ArrowDown: now + 1, ArrowUp: now - 1, Home: 0, End: -1 }[e.key];
    lines.at(to % lines.length)?.focus();
  };
  return (
    <span className="havn-pop" ref={box}>
      <button
        ref={opener} type="button" disabled={disabled} className={`havn-pop-open ${className}`} aria-label={title} title={title}
        aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}
      >
        {children ?? label}
      </button>
      {open && (
        <div
          id={id} role="menu" aria-label={title || (typeof label === "string" ? label : undefined)} onKeyDown={onKeyDown}
          ref={place} className="havn-pop-list" data-align={align}
        >
          {head && <div className="havn-pop-head">{head}</div>}
          {all.map((x) => (
            <button
              key={x.label} type="button" role={x.on === undefined ? "menuitem" : "menuitemcheckbox"} aria-checked={x.on} disabled={x.off}
              aria-current={x.active ? "page" : undefined} className={x.danger ? "havn-pop-danger" : undefined} tabIndex={-1}
              onMouseEnter={x.onPreload} onFocus={x.onPreload}
              onClick={() => { setOpen(false); opener.current?.focus({ preventScroll: true }); x.onPick(); }}
            >
              <span>{x.label}{x.on !== undefined && <span className="havn-pop-on" aria-hidden="true">{x.on ? "\u2713" : ""}</span>}</span>
              {x.about && <small>{x.about}</small>}
            </button>
          ))}
        </div>
      )}
    </span>
  );
}
