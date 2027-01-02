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
  /** Whoever asks has asked something before. */
  asked?: boolean;
  /** The question that waits for the network, and how to take it back. */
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

type Ready = Pick<Props, "ready" | "onAsk"> & { busy: boolean };

/** The ready questions, each with one press. */
const readyOnes = ({ ready, busy, onAsk }: Ready) =>
  ready.map((r) => (
    <li key={r.id}>
      <button type="button" className="sv-textlink" disabled={busy} onClick={() => onAsk(r.ask ? { text: r.ask } : { ready: r.id })}>
        {r.text}
      </button>
    </li>
  ));

/** On a phone the ready questions stand with what was asked before, for whoever has asked something. */
export function ReadyOnPhone(props: Ready) {
  const { t } = useCopy();
  if (!props.ready.length) return null;
  return (
    <>
      <p className="sv-small sv-hint sv-ask-more">{t("ask.or")}</p>
      <ul className="sv-ask-ready sv-ask-more" aria-label={t("ask.ready")}>
        {readyOnes(props)}
      </ul>
    </>
  );
}

/** The question first: typed, or one of the ready ones. */
/** What stands there unsent: somebody who looks at another page first finds it again. In memory only. */
let typed = "";

export default function AskBox({ ready, busy, first, lead, children, asked, onAsk, waiting, onTakeBack }: Props) {
  const { t } = useCopy();
  const [text, setText] = useState(() => (waiting && "text" in waiting.ask ? waiting.ask.text : typed));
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
    if (text.trim()) {
      typed = "";
      onAsk({ text: text.trim() });
    } else {
      setEmpty(true);
      field.current?.focus();
    }
  };
  const ways = readyOnes({ ready, busy: busy || !!waiting, onAsk });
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
            setText((typed = now));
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
        <ul className="sv-ask-ready" data-asked={asked ? "" : undefined} aria-label={t("ask.ready")}>
          {ways}
        </ul>
      )}
      {!asked && ways.length > ON_PHONE && (
        <div className="sv-ask-before sv-ask-more">
          <Disclosure label={t("ask.more")}>
            <ul className="sv-ask-ready sv-ask-more" aria-label={t("ask.ready")}>
              {ways.slice(ON_PHONE)}
            </ul>
          </Disclosure>
        </div>
      )}
      <Undecided />
    </section>
  );
}
