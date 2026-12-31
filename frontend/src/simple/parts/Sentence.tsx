import { useLayoutEffect, useRef, type RefObject, type TextareaHTMLAttributes } from "react";

interface Props extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "value" | "onChange"> {
  value: string;
  onChange: (text: string) => void;
  field?: RefObject<HTMLTextAreaElement | null>;
}

/** A field for a sentence: all of it is visible, however long it is. Enter sends it, as in a field of one line. */
export default function Sentence({ value, onChange, field, maxLength = 2000, ...rest }: Props) {
  const own = useRef<HTMLTextAreaElement>(null);
  const ref = field ?? own;
  useLayoutEffect(() => {
    const el = ref.current;
    // Where the browser does it by itself there is nothing to measure.
    if (!el || (typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content"))) return;
    el.style.height = "auto";
    // An empty field is as tall as what it suggests, which not every browser counts.
    const { placeholder } = el;
    if (!el.value) el.value = placeholder;
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
    if (!value) el.value = "";
  }, [ref, value, rest.placeholder]);
  return (
    <textarea
      {...rest}
      ref={ref}
      rows={1}
      className="sv-sentence"
      value={value}
      maxLength={maxLength}
      autoComplete="off"
      enterKeyHint="send"
      onChange={(e) => {
        // What stands under the field stays where it is while somebody empties it.
        if (e.target.value.length < value.length) e.target.style.minHeight = `${e.target.offsetHeight}px`;
        onChange(e.target.value.replace(/\s*[\r\n]+\s*/g, " "));
      }}
      onKeyDown={(e) => {
        if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
        e.preventDefault();
        // As the browser does it for a field of one line: with the form's button, and not while that is off.
        const form = e.currentTarget.form;
        const send = [...(form?.elements ?? [])].find((x): x is HTMLButtonElement => x instanceof HTMLButtonElement && x.type === "submit");
        if (!send?.disabled) form?.requestSubmit(send);
      }}
    />
  );
}
