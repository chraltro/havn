import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { askAbout } from "../askAbout";
import { useCopy } from "../context";
import type { ReplyTo } from "../types";
import { useStart } from "../pages/useStart";
import { Waits } from "./AskBox";
import Button from "./Button";
import Mark from "./Mark";
import Sentence from "./Sentence";

interface Props {
  /** Words put in the box for the person to send, or to change first. */
  fill?: { text: string } | null;
  slug: string;
  disabled: boolean;
  onText?: (some: boolean) => void;
  /** What is said to a question or an objection. The figures stay as they are. */
  onReply?: (reply: ReplyTo | null) => void;
  /** The stretch of time the page is shown for. */
  time?: string | null;
  autoFocus?: boolean;
}

/**
 * Under a saved answer: what to change in it, or what to ask next. The answer itself is not touched until the new one is approved.
 * `onText` is told whether something is written: sending it is then the next thing to do on the page.
 */
export default function FollowUp({ slug, disabled, onText, onReply, time, autoFocus, fill }: Props) {
  const { locale, t } = useCopy();
  const [asking, setAsking] = useState(false);
  const id = useId();
  const [text, setText] = useState(() => new URLSearchParams(window.location.search).get("ask") ?? "");
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!fill) return;
    setText(fill.text);
    onText?.(true);
    field.current?.focus();
    field.current?.scrollIntoView?.({ block: "center" });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- each press is one time
  }, [fill]);
  const [reading, setReading] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  const { start, starting, problem, waiting, takeBack } = useStart(null);
  const off = disabled || starting || asking || !!waiting;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (off) return;
    const said = text.trim();
    if (!said) return field.current?.focus();
    if (onReply) {
      setAsking(true);
      setNote(null);
      setReading(true);
      const told = await askAbout(slug, said, locale, time, () => !here.current).catch(() => null);
      if (!here.current) return;
      setReading(false);
      setAsking(false);
      if (!told?.change && !told?.reply) return setNote(t("reply.none"));
      onReply(told?.reply ?? null);
      // The figures only move for an order to change them. Everything else is answered in words over them.
      if (!told?.change) {
        setText("");
        onText?.(false);
        return;
      }
    }
    start("new_question", { answer: slug, ask: { text: said } });
  };
  return (
    <section className="sv-follow">
      <label htmlFor={id}>
        {t("follow.title")}
      </label>
      <form className="sv-ask-row" onSubmit={submit} aria-busy={starting || asking}>
        <Sentence
          field={field}
          id={id}
          placeholder={t("follow.example")}
          value={text}
          disabled={off}
          autoFocus={autoFocus}
          onChange={(to) => {
            setText(to);
            onText?.(!!to.trim());
          }}
        />
        <Button type="submit" kind={text.trim() ? "primary" : "secondary"} disabled={off}>
          {t("follow.send")}
        </Button>
      </form>
      {reading && (
        <p className="sv-line" role="status">
          <Mark tone="run" />
          <span>{t("reply.reading")}</span>
        </p>
      )}
      {note && <p role="status">{note}</p>}
      {waiting && <Waits onTakeBack={takeBack} />}
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </section>
  );
}
