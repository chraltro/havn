import React, { useLayoutEffect, useState } from "react";
import { formatNumber } from "./cells";

/**
 * Says how many rows are below what the box shows, and scrolls on when
 * pressed. A scroll bar is not enough: many systems hide it until it is used.
 */
export function RowsBelow({ box, children }) {
  const [below, setBelow] = useState({ rows: 0, step: 0, over: false });

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const look = () => {
      const row = el.querySelector("tbody tr")?.offsetHeight || 0;
      const rest = el.scrollHeight - el.clientHeight - el.scrollTop;
      const foot = el.querySelector("tfoot, [data-totals]")?.offsetHeight || 0;
      // Less than half a row hidden is a border or a rounding, not a row.
      const rows = row && rest > row / 2 ? Math.ceil(rest / row - 0.25) : 0;
      const over = el.scrollHeight - el.clientHeight > row / 2;
      const step = el.clientHeight - foot - 2 * row;
      setBelow((was) => (was.rows === rows && was.over === over && was.step === step ? was : { rows, step, over }));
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

  if (!below.over && !below.rows) return null;
  // A line of its own, that stays when the end is reached: over the last row it hid a number.
  if (!below.rows) return <div style={st.line} />;
  return (
    <div style={st.line}><button
      type="button"
      className="havn-rows-below"
      style={st.more}
      onClick={() => box.current?.scrollBy({ top: Math.max(below.step, 28), behavior: "smooth" })}
    >
      {formatNumber(below.rows)} more row{below.rows === 1 ? "" : "s"} <span aria-hidden="true">↓</span>
    </button></div>
  );
}

const st = {
  line: { flex: "none", height: 24, display: "flex", alignItems: "flex-end", justifyContent: "center" },
  more: {
    padding: "1px 10px", fontSize: 11.5,
    fontFamily: "inherit", color: "var(--havn-text)", background: "var(--havn-bg-secondary)", cursor: "pointer",
    border: "1px solid var(--havn-border-light)", borderRadius: 999, whiteSpace: "nowrap",
  },
};
