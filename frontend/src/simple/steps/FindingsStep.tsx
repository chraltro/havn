import { useEffect, useId, useRef, type FormEvent } from "react";
import { useCopy } from "../context";
import Button from "../parts/Button";
import DataTable from "../parts/DataTable";
import Disclosure from "../parts/Disclosure";
import Link from "../parts/Link";
import Mark from "../parts/Mark";
import Noted, { Remember } from "../parts/Noted";
import Sentence from "../parts/Sentence";
import { useStart } from "../pages/useStart";
import type { Noted as Said, Table } from "../types";
import { useDraft } from "./drafts";
import StepShell, { type StepProps } from "./StepShell";

interface Finding {
  text: string;
  /** What to ask to get the number as an answer of its own. */
  question: string;
  /** The rows it was written from, or null when the reader may not see them. */
  table: Table | null;
}

interface Turn {
  asked: string | null;
  items: Finding[];
  /** That there is no answer, or fewer findings than were asked for. */
  said: string | null;
  noted?: Said | null;
}

const ASK = "wrong";

/**
 * An answer in words: a list of sentences, each with the numbers behind it folded under it.
 * What is asked on the page is answered under what stands there, and knows what that says.
 */
export default function FindingsStep(p: StepProps) {
  const { t } = useCopy();
  const { start, starting, problem } = useStart(null);
  const { step, sending, send } = p;
  const turns: Turn[] = step.props.turns;
  const about: { title: string; href: string } | null = step.props.about;
  const newest = useRef<HTMLElement>(null);
  useEffect(() => {
    // The page opens at its top. The answer that came now stands further down.
    if (turns.length > 1) newest.current?.scrollIntoView?.({ block: "start" });
  }, [turns.length]);
  const [text, setText] = useDraft(step.id, "ask", "");
  const form = useId();
  const field = useRef<HTMLTextAreaElement>(null);
  const ask = (e: FormEvent) => {
    e.preventDefault();
    if (sending) return;
    if (text.trim()) send(ASK, () => ({ text: text.trim() }));
    else field.current?.focus();
  };
  const action = step.actions.find((a) => a.id === ASK);
  return (
    <>
      <StepShell {...p} flat apart={ASK}>
        {about && (
          <p className="sv-small sv-asked-from">
            {t("findings.about")}{" "}
            <Link className="sv-textlink" href={about.href}>
              {about.title}
            </Link>
          </p>
        )}
        {turns.map((turn, i) => (
          <section key={i} className="sv-turn" ref={i === turns.length - 1 ? newest : undefined}>
            {i > 0 && <h2>{turn.asked}</h2>}
            {turn.said && <p className="sv-lead">{turn.said}</p>}
            {turn.items.length > 0 && (
              <ul className="sv-findings">
                {turn.items.map((f) => (
                  <li key={f.text}>
                    <p>{f.text}</p>
                    {f.table && (
                      <Disclosure label={t("findings.numbers")} openLabel={t("findings.numbers_hide")}>
                        <DataTable table={f.table} label={f.question} still />
                        <Button small disabled={sending || starting} onClick={() => start("new_question", { ask: { text: f.question } })}>
                          {t("findings.chart")}
                        </Button>
                      </Disclosure>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <Noted noted={turn.noted} />
            {i === turns.length - 1 && <Remember noted={turn.noted} />}
          </section>
        ))}
        {problem && (
          <p className="sv-line sv-error" role="alert">
            {problem}
          </p>
        )}
        <div className="sv-follow">
          <label htmlFor={`${form}-ask`}>{action?.label}</label>
          <div className="sv-ask-row">
            <Sentence
              id={`${form}-ask`}
              form={form}
              field={field}
              placeholder={step.free_text.placeholder ?? undefined}
              value={text}
              disabled={sending}
              onChange={setText}
            />
            <Button type="submit" form={form} kind={text.trim() ? "primary" : "secondary"} disabled={sending}>
              {t("follow.send")}
            </Button>
          </div>
        </div>
        {step.props.kept && (
          <p className="sv-line" role="status">
            <Mark tone="pass" />
            <span>{t("findings.kept")}</span>
          </p>
        )}
        <p className="sv-small sv-dated">{t("findings.may_differ")}</p>
      </StepShell>
      {/* A form cannot stand in another one, and the step is one. */}
      <form id={form} onSubmit={ask} hidden />
    </>
  );
}
