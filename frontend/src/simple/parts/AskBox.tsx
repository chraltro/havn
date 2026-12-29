import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useCopy } from "../context";
import Undecided from "../pages/Undecided";
import type { Known } from "../start";
import Button from "./Button";
import Heading from "./Heading";
import Sentence from "./Sentence";

interface Props {
  ready: { id: string; text: string }[];
  busy: boolean;
  /** Said under the heading, before there is any answer to look at. */
  lead?: string;
  /** Another way to a number, for those who use it. */
  children?: ReactNode;
  onAsk: (ask: Known["ask"]) => void;
}

/** The question first: typed, or one of the ready ones. */
export default function AskBox({ ready, busy, lead, children, onAsk }: Props) {
  const { t } = useCopy();
  const [text, setText] = useState("");
  const [empty, setEmpty] = useState(false);
  const says = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  // Sent here to ask something: the cursor is in the field.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).has("ask")) field.current?.focus();
  }, []);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (text.trim()) onAsk({ text: text.trim() });
    else {
      setEmpty(true);
      field.current?.focus();
    }
  };
  return (
    <section className="sv-ask">
      <Heading name={t("ask.title")} tab="havn" />
      {lead && <p className="sv-lead">{lead}</p>}
      <form className="sv-ask-row" onSubmit={submit} aria-busy={busy}>
        <Sentence
          field={field}
          aria-label={t("ask.title")}
          placeholder={t("ask.example")}
          value={text}
          disabled={busy}
          aria-describedby={empty ? says : undefined}
          onChange={(now) => {
            setText(now);
            setEmpty(false);
          }}
        />
        <Button kind="primary" type="submit" disabled={busy}>
          {t("ask.send")}
        </Button>
      </form>
      {empty && (
        <p className="sv-field-error" id={says} role="alert">
          {t("ask.empty")}
        </p>
      )}
      {(ready.length > 0 || !!children) && (
        <ul className="sv-ask-ready" aria-label={t("ask.ready")}>
          {children && <li>{children}</li>}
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
