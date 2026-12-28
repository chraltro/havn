import { useId, useRef, useState, type FormEvent } from "react";
import { useCopy } from "../context";
import { useStart } from "../pages/useStart";
import Button from "./Button";
import Sentence from "./Sentence";

/** Under a saved answer: what to change in it, or what to ask next. The answer itself is not touched until the new one is approved. */
export default function FollowUp({ slug, disabled }: { slug: string; disabled: boolean }) {
  const { t } = useCopy();
  const id = useId();
  const [text, setText] = useState("");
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
          onChange={setText}
        />
        <Button type="submit" disabled={off}>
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
