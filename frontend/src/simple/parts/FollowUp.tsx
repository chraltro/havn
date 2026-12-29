import { useId, useRef, useState, type FormEvent } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { ReplyTo } from "../types";
import { useStart } from "../pages/useStart";
import { Waits } from "./AskBox";
import Button from "./Button";
import Sentence from "./Sentence";

interface Props {
  slug: string;
  disabled: boolean;
  onText?: (some: boolean) => void;
  /** What the numbers on the page say to it, where nothing new has to be worked out. */
  onReply?: (reply: ReplyTo | null) => void;
  /** The stretch of time the page is shown for, and the one that was asked for in words. */
  time?: string | null;
  onTime?: (id: string) => void;
  autoFocus?: boolean;
}

/**
 * Under a saved answer: what to change in it, or what to ask next. The answer itself is not touched until the new one is approved.
 * `onText` is told whether something is written: sending it is then the next thing to do on the page.
 */
export default function FollowUp({ slug, disabled, onText, onReply, time, onTime, autoFocus }: Props) {
  const { locale, t } = useCopy();
  const [asking, setAsking] = useState(false);
  const id = useId();
  const [text, setText] = useState(() => new URLSearchParams(window.location.search).get("ask") ?? "");
  const field = useRef<HTMLTextAreaElement>(null);
  const { start, starting, problem, waiting, takeBack } = useStart(null);
  const off = disabled || starting || asking || !!waiting;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (off) return;
    const said = text.trim();
    if (!said) return field.current?.focus();
    if (onReply) {
      setAsking(true);
      // When it cannot be read, the question goes on as any other.
      const got = await simple.reply(slug, said, locale, time).catch(() => null);
      setAsking(false);
      onReply(got?.reply ?? null);
      if (got?.time) onTime?.(got.time);
      if (got?.reply || got?.time) {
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
      {waiting && <Waits onTakeBack={takeBack} />}
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </section>
  );
}
