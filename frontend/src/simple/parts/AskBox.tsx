import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useCopy } from "../context";
import Undecided from "../pages/Undecided";
import type { KeptQuestion } from "../keptQuestion";
import type { Known } from "../start";
import Button from "./Button";
import Disclosure from "./Disclosure";
import Heading from "./Heading";
import Link from "./Link";
import Mark from "./Mark";
import Sentence from "./Sentence";

interface Props {
  /** One with `ask` is asked in those words; the others are ready to be calculated. */
  ready: { id: string; text: string; ask?: string }[];
  busy: boolean;
  /** Given to somebody who has not asked anything before: whether it is Claude who gets the question. */
  first?: boolean;
  /** Said under the heading, before there is any answer to look at. */
  lead?: string;
  /** Another way to a number, for those who use it. */
  children?: ReactNode;
  onAsk: (ask: Known["ask"]) => void;
  /** The question that waits for the network, and how to take it back. */
  /** What was asked before, for whoever has asked something. */
  before?: ReactNode;
  waiting?: KeptQuestion | null;
  onTakeBack?: () => void;
}

/** So many ready questions stand under the field on a phone; the others are one press away. */
const ON_PHONE = 2;

/** Said where a question was asked without network. */
export function Waits({ onTakeBack }: { onTakeBack?: () => void }) {
  const { t } = useCopy();
  return (
    <p className="sv-line sv-waits" role="status">
      <Mark tone="wait" />
      <span>{t("ask.waiting")}</span>
      <button type="button" className="sv-textlink" onClick={onTakeBack}>
        {t("ask.take_back")}
      </button>
    </p>
  );
}

/** The question first: typed, or one of the ready ones. */
export default function AskBox({ ready, busy, first, lead, children, before, onAsk, waiting, onTakeBack }: Props) {
  const { t } = useCopy();
  const [text, setText] = useState(() => (waiting && "text" in waiting.ask ? waiting.ask.text : ""));
  const [empty, setEmpty] = useState(false);
  const says = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  // Sent here to ask something: the cursor is in the field.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).has("ask")) field.current?.focus();
  }, []);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy || waiting) return;
    if (text.trim()) onAsk({ text: text.trim() });
    else {
      setEmpty(true);
      field.current?.focus();
    }
  };
  const ways = ready.map((r) => (
    <li key={r.id}>
      <button type="button" className="sv-textlink" disabled={busy || !!waiting} onClick={() => onAsk(r.ask ? { text: r.ask } : { ready: r.id })}>
        {r.text}
      </button>
    </li>
  ));
  // Who has asked before knows how, and has the numbers further up instead.
  const onPhone = before ? 0 : ON_PHONE;
  if (children) ways.push(<li key="own">{children}</li>);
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
          disabled={busy || !!waiting}
          aria-describedby={empty ? says : undefined}
          onChange={(now) => {
            setText(now);
            setEmpty(false);
          }}
        />
        <Button kind="primary" type="submit" disabled={busy || !!waiting}>
          {t("ask.send")}
        </Button>
      </form>
      {first !== undefined && (
        <p className="sv-small sv-hint">
          {t(first ? "ask.sent" : "ask.sent_other")}{" "}
          <Link className="sv-textlink" href="/simple/data">
            {t("ask.sent_more")}
          </Link>
        </p>
      )}
      {waiting && <Waits onTakeBack={onTakeBack} />}
      {empty && (
        <p className="sv-field-error" id={says} role="alert">
          {t("ask.empty")}
        </p>
      )}
      {ways.length > 0 && (
        <ul className="sv-ask-ready" data-asked={before ? "" : undefined} aria-label={t("ask.ready")}>
          {ways}
        </ul>
      )}
      {(before || ways.length > ON_PHONE) && (
        <div className={before ? "sv-ask-before" : "sv-ask-before sv-ask-more"}>
          <Disclosure label={t(before ? "recent.title" : "ask.more")}>
            {before}
            {before && ways.length > onPhone && <p className="sv-small sv-hint sv-ask-more">{t("ask.or")}</p>}
            {ways.length > onPhone && (
              <ul className="sv-ask-ready sv-ask-more" aria-label={t("ask.ready")}>
                {ways.slice(onPhone)}
              </ul>
            )}
          </Disclosure>
        </div>
      )}
      <Undecided />
    </section>
  );
}
