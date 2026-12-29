import { useId, useState, type ReactNode } from "react";
import { useBackCloses } from "../useBackCloses";

interface Props {
  /** What the closed line says. */
  label: ReactNode;
  /** What it says when open, if that differs. */
  openLabel?: ReactNode;
  /** The words that open and close a line that says something by itself. */
  words?: { open: string; close: string };
  open?: boolean;
  /** The phone's Back closes it. */
  back?: boolean;
  /** Printed also when it is closed. */
  print?: boolean;
  children: ReactNode;
}

/** One line that opens what stands under it. What needs the reader's attention never goes in here. */
export default function Disclosure({ label, openLabel, words, open: first = false, back = false, print, children }: Props) {
  const id = useId();
  const [open, setOpen] = useState(first);
  useBackCloses(back && open, () => setOpen(false));
  return (
    <div className="sv-fold" data-print={print ? "" : undefined}>
      <button type="button" className={`sv-fold-line${words ? "" : " sv-fold-plain"}`} aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <span>{(open && openLabel) || label}</span>
        {words && <span className="sv-fold-word">{open ? words.close : words.open}</span>}
      </button>
      <div id={id} hidden={!open} className="sv-fold-body">
        {(open || print) && children}
      </div>
    </div>
  );
}
