import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import FocusTrap from "../../FocusTrap";
import { useCopy } from "../context";
import { useBackCloses } from "../useBackCloses";
import { useKeys } from "./useKeys";
import { usePullDown } from "./usePullDown";

/** As long as the slowest of them in boards.css. */
const GONE_MS = 200;

interface Props {
  title: string;
  /** The question has the whole window on a phone; the menu comes up from the bottom. */
  kind: "ask" | "menu";
  onClose: () => void;
  children: ReactNode;
}

/** What comes up over the boards. Closed with its button, Escape, the phone's Back, a press beside it, or by pulling it down. */
export default function Sheet({ title, kind, onClose, children }: Props) {
  const { t } = useCopy();
  const id = useId();
  const [leaving, setLeaving] = useState(false);
  const keys = useKeys();
  const box = useRef<HTMLDivElement>(null);
  const gone = useRef(onClose);
  gone.current = onClose;
  const close = () => setLeaving(true);
  useBackCloses(!leaving, close);
  useEffect(() => {
    if (!leaving) return;
    const timer = setTimeout(() => gone.current(), GONE_MS);
    return () => clearTimeout(timer);
  }, [leaving]);
  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("sv-locked");
    return () => root.classList.remove("sv-locked");
  }, []);
  usePullDown(box, box, close);
  return createPortal(
    <div className={`sv hb hb-over hb-over-${kind}${keys ? "" : " hb-quiet"}`} data-leaving={leaving ? "" : undefined} onClick={(e) => e.target === e.currentTarget && close()}>
      <FocusTrap className="hb-sheet-trap" labelledBy={id} onEscape={close}>
        <div ref={box} className="hb-sheet">
          <h2 id={id} className="sv-sr">
            {title}
          </h2>
          {children}
          <button type="button" className="hb-close" onClick={close}>
            {t("action.close")}
          </button>
        </div>
      </FocusTrap>
    </div>,
    document.body,
  );
}
