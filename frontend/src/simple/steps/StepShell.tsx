import { useContext, useState, type FormEvent, type ReactNode } from "react";
import { useCopy } from "../context";
import type { Session, Step } from "../types";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import Mark from "../parts/Mark";
import { LeavingContext } from "../parts/StepFrame";

export interface StepProps {
  step: Step;
  session: Session;
  sending: boolean;
  fieldErrors: Record<string, string>;
  send: (action: string, values?: unknown, text?: string | null) => void;
  cancel: () => void;
  /** Lines above the actions that belong to the session, not to the step. */
  note?: ReactNode;
}

export const FORM_ID = "sv-step";
const ORDER = { quiet: 0, secondary: 1, primary: 2 };

interface ShellProps extends StepProps {
  children?: ReactNode;
  left?: ReactNode;
  /** The primary action's values and free text, read when it is pressed. */
  answer?: () => { values?: unknown; text?: string | null };
  /** The primary action has nothing to send yet. */
  notReady?: boolean;
  /** An action that needs a sentence from the user first, and the words for the way back from it. */
  asks?: { action: string; back: string };
}

/** What every step shares: title, place in the flow, error, form and the actions in the bar. */
export default function StepShell(props: ShellProps) {
  const { step, sending, send, children, left, note, answer, notReady, asks } = props;
  const { t } = useCopy();
  const leaving = useContext(LeavingContext);
  const [asking, setAsking] = useState(false);
  const [text, setText] = useState("");
  const off = sending || leaving;
  const primary = step.actions.find((a) => a.kind === "primary" && !a.href);
  const ask = asking && asks ? step.actions.find((a) => a.id === asks.action) : undefined;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (off) return;
    if (ask) {
      if (text.trim()) send(ask.id, {}, text.trim());
    } else if (primary && !notReady) {
      const a = answer?.();
      send(primary.id, a?.values, a?.text);
    }
  };

  return (
    <form id={FORM_ID} className="sv-page" onSubmit={submit} noValidate aria-busy={sending}>
      <div className="sv-titlerow">
        <Heading name={step.title} />
        {step.progress && <span>{t("step.of", step.progress)}</span>}
      </div>
      {step.error && (
        <p className="sv-line sv-error" role="alert">
          <Mark tone="fail" />
          <span>{step.error}</span>
        </p>
      )}
      {step.body && <p className="sv-lead">{step.body}</p>}
      {ask ? (
        <Field
          field={{ name: "text", label: ask.label, placeholder: step.free_text.placeholder ?? undefined }}
          value={text}
          onChange={setText}
          disabled={off}
          autoFocus
        />
      ) : (
        children
      )}
      {ask ? (
        <ActionBar note={note}>
          <Button disabled={off} onClick={() => setAsking(false)}>
            {asks!.back}
          </Button>
          <Button kind="primary" type="submit" form={FORM_ID} disabled={off || !text.trim()}>
            {ask.label}
          </Button>
        </ActionBar>
      ) : (
        <ActionBar left={left} note={note}>
          {[...step.actions]
            .sort((a, b) => ORDER[a.kind] - ORDER[b.kind])
            .map((a) =>
              a.href ? (
                <ButtonLink key={a.id} kind={a.kind} href={a.href}>
                  {a.label}
                </ButtonLink>
              ) : a === primary ? (
                <Button key={a.id} kind="primary" type="submit" form={FORM_ID} disabled={off || notReady}>
                  {a.label}
                </Button>
              ) : (
                <Button key={a.id} kind={a.kind} disabled={off} onClick={() => (a.id === asks?.action ? setAsking(true) : send(a.id))}>
                  {a.label}
                </Button>
              ),
            )}
        </ActionBar>
      )}
    </form>
  );
}
