import { useId, useRef, useState, type FormEvent } from "react";
import { useCopy } from "../context";
import { useStart } from "../pages/useStart";
import Button from "./Button";
import Sentence from "./Sentence";

/**
 * Under a saved answer: what to change in it, or what to ask next. The answer itself is not touched until the new one is approved.
 * `onText` is told whether something is written: sending it is then the next thing to do on the page.
 */
export default function FollowUp({ slug, disabled, onText }: { slug: string; disabled: boolean; onText?: (some: boolean) => void }) {
  const { t } = useCopy();
  const id = useId();
  const [text, setText] = useState(() => new URLSearchParams(window.location.search).get("ask") ?? "");
  const field = useRef<HTMLTextAreaElement>(null);
  const { start, starting, problem } = useStart(null);
  const off = disabled || starting;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (off) return;
    if (text.trim()) start("new_question", { answer: slug, ask: { text: text.trim() } });
    else field.current?.focus();
  };
  return (
    <section className="sv-follow">
      <label htmlFor={id}>
        {t("follow.title")}
      </label>
      <form className="sv-ask-row" onSubmit={submit} aria-busy={starting}>
        <Sentence
          field={field}
          id={id}
          placeholder={t("follow.example")}
          value={text}
          disabled={off}
          onChange={(to) => {
            setText(to);
            onText?.(!!to.trim());
          }}
        />
        <Button type="submit" kind={text.trim() ? "primary" : "secondary"} disabled={off}>
          {t("follow.send")}
        </Button>
      </form>
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </section>
  );
}
