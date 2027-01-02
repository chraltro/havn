import { useEffect, useRef, useState } from "react";
import { useCopy } from "../context";

/** A long text on two lines, and a way to the rest of it where there is more. */
export default function Short({ text }: { text: string }) {
  const { t } = useCopy();
  const own = useRef<HTMLSpanElement>(null);
  const [cut, setCut] = useState(false);
  const [whole, setWhole] = useState(false);
  useEffect(() => {
    const el = own.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setCut((was) => (el.hasAttribute("data-short") ? el.scrollHeight > el.clientHeight + 2 : was)));
    watch.observe(el);
    return () => watch.disconnect();
  }, [text]);
  return (
    <>
      <span ref={own} className="sv-short" data-short={whole ? undefined : ""}>{text}</span>
      {cut && (
        <button
          type="button"
          className="sv-textlink"
          aria-expanded={whole}
          onClick={(e) => {
            e.stopPropagation();
            setWhole(!whole);
          }}
        >
          {t(whole ? "text.less" : "text.rest")}
        </button>
      )}
    </>
  );
}
