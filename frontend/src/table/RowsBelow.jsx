import React, { useLayoutEffect, useState } from "react";
import { formatNumber } from "./cells";

/**
 * Says how many rows are below what the box shows, and scrolls on when
 * pressed. A scroll bar is not enough: many systems hide it until it is used.
 */
export function RowsBelow({ box, children }) {
  const [below, setBelow] = useState({ rows: 0, foot: 0, step: 0 });

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const look = () => {
      const row = el.querySelector("tbody tr")?.offsetHeight || 0;
      const rest = el.scrollHeight - el.clientHeight - el.scrollTop;
      const foot = el.querySelector("tfoot, [data-totals]")?.offsetHeight || 0;
      // Less than half a row hidden is a border or a rounding, not a row.
      const rows = row && rest > row / 2 ? Math.ceil(rest / row - 0.25) : 0;
      const bar = el.offsetHeight - el.clientHeight;
      setBelow((was) => (was.rows === rows && was.foot === foot + bar ? was : { rows, foot: foot + bar, step: el.clientHeight - foot - 2 * row }));
    };
    look();
    el.addEventListener("scroll", look, { passive: true });
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(look);
    watch?.observe(el);
    if (el.firstElementChild) watch?.observe(el.firstElementChild);
    return () => {
      el.removeEventListener("scroll", look);
      watch?.disconnect();
    };
  }, [box, children]);

  if (!below.rows) return null;
  return (
    <button
      type="button"
      className="havn-rows-below"
      style={{ ...st.more, bottom: below.foot + 6 }}
      onClick={() => box.current?.scrollBy({ top: Math.max(below.step, 28), behavior: "smooth" })}
    >
      {formatNumber(below.rows)} more row{below.rows === 1 ? "" : "s"} <span aria-hidden="true">↓</span>
    </button>
  );
}

const st = {
  more: {
    position: "absolute", left: "50%", transform: "translateX(-50%)", zIndex: 5, padding: "2px 10px", fontSize: 11.5,
    fontFamily: "inherit", color: "var(--havn-text)", background: "var(--havn-bg-secondary)", cursor: "pointer",
    border: "1px solid var(--havn-border-light)", borderRadius: 999, boxShadow: "0 1px 4px rgba(0,0,0,0.25)", whiteSpace: "nowrap",
  },
};
