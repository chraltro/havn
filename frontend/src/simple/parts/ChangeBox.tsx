import { useRef, useState, type FormEvent } from "react";
import { useCopy } from "../context";
import Button from "./Button";

interface Props {
  busy: boolean;
  onAsk: (text: string) => void;
}

/** What to change on the dashboard, in the reader's own words. Nothing happens to it before they have seen what will. */
export default function ChangeBox({ busy, onAsk }: Props) {
  const { t } = useCopy();
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (text.trim()) onAsk(text.trim());
    else field.current?.focus();
  };
  return (
    <section className="sv-changebox">
      <h2 id="sv-change">{t("dash.say")}</h2>
      <form className="sv-ask-row" onSubmit={submit} aria-busy={busy}>
        <input
          ref={field}
          type="text"
          aria-labelledby="sv-change"
          placeholder={t("dash.say_example")}
          value={text}
          maxLength={2000}
          autoComplete="off"
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit" disabled={busy}>
          {t("dash.say_send")}
        </Button>
      </form>
    </section>
  );
}
