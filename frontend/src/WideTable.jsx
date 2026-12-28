import React, { useEffect, useRef, useState } from "react";

/**
 * A table that may have more columns than there is room for. It then scrolls
 * inside its own box, so the page around it stays put and no column is out of
 * reach. On a phone the box always scrolls (shell/phone.css); on a wider window
 * only while the table is wider than it, because a box that scrolls keeps the
 * table's sticky header from following the page.
 */
export default function WideTable(props) {
  const box = useRef(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const look = () => setWide(el.firstElementChild.offsetWidth > el.clientWidth + 1);
    const watch = new ResizeObserver(look);
    watch.observe(el);
    watch.observe(el.firstElementChild);
    return () => watch.disconnect();
  }, []);
  return (
    <div className="havn-table-scroll" ref={box} style={wide ? { overflowX: "auto" } : undefined}>
      <table {...props} />
    </div>
  );
}
