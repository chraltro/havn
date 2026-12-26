import { useEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import Heading from "./Heading";

interface Props {
  title: string;
  /** Absent for someone who may not rename it. */
  rename?: (title: string) => void;
}

/** The answer's name, which can be typed over where it stands. Enter or leaving the field keeps it, Escape does not. */
export default function AnswerTitle({ title, rename }: Props) {
  const { t } = useCopy();
  const [name, setName] = useState<string | null>(null);
  const again = useRef<HTMLButtonElement>(null);
  const was = useRef(false);
  const dropped = useRef(false);
  // The field is gone, and the keyboard with it.
  useEffect(() => {
    if (was.current && name === null && document.activeElement === document.body) again.current?.focus();
    was.current = name !== null;
  }, [name]);
  const save = () => {
    const next = name?.trim();
    if (!dropped.current && next && next !== title) rename?.(next);
    setName(null);
  };
  return (
    <div className="sv-titlerow">
      <Heading name={title} hidden={name !== null} />
      {name !== null ? (
        <input
          className="sv-title-input"
          aria-label={t("answer.name")}
          value={name}
          maxLength={120}
          autoFocus
          onFocus={(e) => e.target.select()}
          onChange={(e) => setName(e.target.value)}
          onBlur={save}
          onKeyDown={(e) => {
            dropped.current = e.key === "Escape";
            if (e.key !== "Enter" && e.key !== "Escape") return;
            // Or the same press would open it again: the button takes the keyboard back at once.
            e.preventDefault();
            e.currentTarget.blur();
          }}
        />
      ) : (
        rename && (
          <button ref={again} type="button" className="sv-textlink sv-small" onClick={() => setName(title)}>
            {t("answer.rename")}
          </button>
        )
      )}
    </div>
  );
}
