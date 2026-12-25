import { useRef, useState, type FormEvent } from "react";
import { useCopy } from "../context";
import Undecided from "../pages/Undecided";
import type { Known } from "../start";
import Button from "./Button";
import Heading from "./Heading";

interface Props {
  ready: { id: string; text: string }[];
  busy: boolean;
  /** Said under the heading, before there is any answer to look at. */
  lead?: string;
  onAsk: (ask: Known["ask"]) => void;
}

/** The question first: typed, or one of the ready ones. */
export default function AskBox({ ready, busy, lead, onAsk }: Props) {
  const { t } = useCopy();
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (text.trim()) onAsk({ text: text.trim() });
    else field.current?.focus();
  };
  return (
    <section className="sv-ask">
      <Heading name={t("ask.title")} tab="havn" />
      {lead && <p className="sv-lead">{lead}</p>}
      <form className="sv-ask-row" onSubmit={submit} aria-busy={busy}>
        <input
          ref={field}
          type="text"
          aria-label={t("ask.title")}
          placeholder={t("ask.example")}
          value={text}
          maxLength={2000}
          autoComplete="off"
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
        />
        <Button kind="primary" type="submit" disabled={busy}>
          {t("ask.send")}
        </Button>
      </form>
      {ready.length > 0 && (
        <ul className="sv-ask-ready" aria-label={t("ask.ready")}>
          {ready.map((r) => (
            <li key={r.id}>
              <button type="button" className="sv-textlink" disabled={busy} onClick={() => onAsk({ ready: r.id })}>
                {r.text}
              </button>
            </li>
          ))}
        </ul>
      )}
      <Undecided />
    </section>
  );
}
