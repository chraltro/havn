import { useId, useState, type ReactNode } from "react";

interface Props {
  /** What the closed line says. */
  label: ReactNode;
  /** What it says when open, if that differs. */
  openLabel?: ReactNode;
  /** The words that open and close a line that says something by itself. */
  words?: { open: string; close: string };
  open?: boolean;
  children: ReactNode;
}

/** One line that opens what stands under it. What needs the reader's attention never goes in here. */
export default function Disclosure({ label, openLabel, words, open: first = false, children }: Props) {
  const id = useId();
  const [open, setOpen] = useState(first);
  return (
    <div className="sv-fold">
      <button type="button" className={`sv-fold-line${words ? "" : " sv-fold-plain"}`} aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <span>{(open && openLabel) || label}</span>
        {words && <span className="sv-fold-word">{open ? words.close : words.open}</span>}
      </button>
      <div id={id} hidden={!open} className="sv-fold-body">
        {open && children}
      </div>
    </div>
  );
}
