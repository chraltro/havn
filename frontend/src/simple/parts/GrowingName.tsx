import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

interface Props {
  label: string;
  className: string;
  name: string;
  maxLength: number;
  placeholder?: string;
  autoFocus?: boolean;
  /** The name that was typed, trimmed, when it is another one. */
  save: (name: string) => void;
  /** Whether nothing at all is a name too: it gives the thing its own name back. */
  empty?: boolean;
  /** All of the old name is marked, so that the first key writes a new one. */
  marked?: boolean;
  /** Set to true by a button that leaves the name as it was. */
  drop?: RefObject<boolean>;
  /** The field is left, saved or not. */
  done?: () => void;
}

/**
 * A name typed over where it stands. All of it is in sight, on as many lines as it takes, and the mark stands
 * after it, so the first key adds to the name and does not replace it, except when it is `marked`. Enter or leaving it saves, Escape does not.
 */
export default function GrowingName({ label, className, name, maxLength, placeholder, autoFocus, marked, drop, save, empty, done }: Props) {
  const [text, setText] = useState(name);
  const field = useRef<HTMLTextAreaElement>(null);
  const own = useRef(false);
  const dropped = drop ?? own;
  useEffect(() => setText(name), [name]);
  useLayoutEffect(() => {
    const el = field.current!;
    const fit = () => {
      el.style.height = "0";
      el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    let width = el.clientWidth;
    const seen = new ResizeObserver(() => {
      if (el.clientWidth !== width) fit();
      width = el.clientWidth;
    });
    seen.observe(el);
    return () => seen.disconnect();
  }, [text]);
  return (
    <textarea
      ref={field}
      rows={1}
      className={className}
      aria-label={label}
      value={text}
      placeholder={placeholder}
      maxLength={maxLength}
      autoFocus={autoFocus}
      onFocus={(e) => autoFocus && e.target.setSelectionRange(marked ? 0 : e.target.value.length, e.target.value.length)}
      onChange={(e) => setText(e.target.value.replace(/\n/g, " "))}
      onBlur={() => {
        const next = text.trim();
        if (dropped.current || (!next && !empty)) setText(name);
        else if (next !== name) save(next);
        dropped.current = false;
        done?.();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Enter" && e.key !== "Escape") return;
        dropped.current = e.key === "Escape";
        // Or the same press would work on the button that takes the keyboard next.
        e.preventDefault();
        e.currentTarget.blur();
      }}
    />
  );
}
