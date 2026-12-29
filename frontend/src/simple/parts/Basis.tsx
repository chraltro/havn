import { useLayoutEffect, useRef, useState } from "react";
import { useCopy } from "../context";
/** How the number differs from what was asked. It stands at the number, never further down the page. */
export function Caveat({ text, short }: { text?: string | null; short?: boolean }) {
  const { t } = useCopy();
  const at = useRef<HTMLDivElement>(null);
  const [cut, setCut] = useState(false);
  const [open, setOpen] = useState(false);
  // Whether two lines hold it depends on the letters and the width.
  useLayoutEffect(() => {
    const it = at.current;
    if (!it || !short || open) return;
    const look = () => setCut(it.scrollHeight > it.clientHeight + 1);
    look();
    if (typeof ResizeObserver === "undefined") return;
    const seen = new ResizeObserver(look);
    seen.observe(it);
    return () => seen.disconnect();
  }, [text, short, open]);
  if (!text) return null;
  // A sentence that stops in the middle can say something else, so the first one is there with all of it.
  const first = text.match(/^.+?[.!?](?=\s+[A-ZÆØÅ])/)?.[0] ?? text;
  if (!short || open || (cut && first === text)) return <p className="sv-caveat">{text}</p>;
  return (
    <div className="sv-caveat">
      <div ref={at} className="sv-two-lines" aria-hidden="true">
        {text}
      </div>
      {cut ? (
        <>
          {first}{" "}
          <button type="button" className="sv-textlink" aria-expanded={false} onClick={() => setOpen(true)}>
            {t("caveat.more")}
          </button>
        </>
      ) : (
        text
      )}
    </div>
  );
}
