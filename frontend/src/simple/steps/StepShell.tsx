import { useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useCopy } from "../context";
import type { Session, Step } from "../types";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import Mark from "../parts/Mark";
import Sentence from "../parts/Sentence";
import { LeavingContext } from "../parts/StepFrame";
import type { Tell } from "../tellWhenReady";
import type { Send } from "../useWizard";
import { answeredStep, leaveStep, useDraft } from "./drafts";

export interface StepProps {
  step: Step;
  session: Session;
  sending: boolean;
  /** The server cannot be reached, so what the step says is from before that. */
  offline?: boolean;
  fieldErrors: Record<string, string>;
  send: Send;
  cancel: () => void;
  /** Lines above the actions that belong to the session, not to the step. */
  note?: ReactNode;
  /** A line under the step that belongs to the page around it. */
  after?: ReactNode;
  /** Whether the browser may say when the work is done, for somebody who has waited long. */
  tell?: Tell | null;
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
  /** The primary action was pressed while it had nothing to send. */
  onNotReady?: () => void;
  /** An action that needs a sentence from the user first, and the words for the way back from it. */
  asks?: { action: string; back: string };
  /** An action the step has a place for itself, away from the bar. */
  apart?: string;
  /** What the step shows stands on the page itself, not in a panel. */
  flat?: boolean;
}

/** What every step shares: title, place in the flow, error, form and the actions in the bar. */
export default function StepShell(props: ShellProps) {
  const { step, session, sending, send, children, left, note, after, answer, notReady, onNotReady, asks, apart, flat } = props;
  const { t } = useCopy();
  const leaving = useContext(LeavingContext);
  const [asking, setAsking] = useState(false);
  const [text, setText] = useDraft(step.id, "ask", "");
  const off = sending || leaving;
  const primary = step.actions.find((a) => a.kind === "primary" && !a.href);
  const ask = asking && asks ? step.actions.find((a) => a.id === asks.action) : undefined;

  // What the form holds when the answer is sent, also when it is sent again.
  const now = useRef({ answer, text });
  now.current = { answer, text };

  // A step that comes back with an error, or with no connection, had its
  // fields and buttons disabled meanwhile, and the keyboard fell to the page.
  const form = useRef<HTMLFormElement>(null);
  const held = useRef<Element | null>(null);
  const wasSending = useRef(false);
  useEffect(() => {
    if (wasSending.current && !sending && document.activeElement === document.body) {
      const to = form.current?.querySelector<HTMLElement>("[aria-invalid]") ?? (held.current?.isConnected ? held.current : null);
      ((to as HTMLElement | null) ?? form.current?.querySelector<HTMLElement>("h1"))?.focus();
    }
    wasSending.current = sending;
  }, [sending]);
  const wasAsking = useRef(false);
  useEffect(() => {
    if (wasAsking.current && !asking) document.querySelector<HTMLElement>(`[data-sv-action="${asks?.action}"]`)?.focus();
    wasAsking.current = asking;
  }, [asking, asks?.action]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (off) return;
    held.current = document.activeElement;
    if (ask) {
      if (text.trim()) send(ask.id, () => ({ text: now.current.text.trim() }));
    } else if (notReady) {
      form.current?.querySelector<HTMLElement>("input[type=text], textarea")?.focus();
      onNotReady?.();
    } else if (primary) {
      answeredStep(session.id, step);
      send(primary.id, () => now.current.answer?.() ?? {});
    }
  };

  const act = (action: string) => {
    if (action === asks?.action) return setAsking(true);
    if (action === "back") leaveStep(session.id, step, answer?.());
    send(action);
  };

  return (
    <form ref={form} id={FORM_ID} className="sv-page" onSubmit={submit} noValidate aria-busy={sending}>
      <div className="sv-titlerow">
        <Heading name={step.title} />
        {step.progress && !["result", "proposal", "findings"].includes(step.component) && <span>{t("step.of", step.progress)}</span>}
      </div>
      {step.error && (
        <p className="sv-line sv-error" role="alert">
          <Mark tone="fail" />
          <span>{step.error}</span>
        </p>
      )}
      {step.body && <p className="sv-lead">{step.body}</p>}
      {flat ? children : <div className="sv-panel">{children}</div>}
      {after}
      {ask ? (
        <ActionBar
          note={note}
          left={
            // Where the button was pressed, and not at the far end of the page.
            <div className="sv-bar-ask">
              <label htmlFor="sv-bar-ask">{ask.label}</label>
              <Sentence id="sv-bar-ask" form={FORM_ID} placeholder={step.free_text.placeholder ?? undefined} value={text} onChange={setText} disabled={off} autoFocus />
            </div>
          }
        >
          <Button disabled={off} onClick={() => setAsking(false)}>
            {asks!.back}
          </Button>
          <Button kind="primary" type="submit" form={FORM_ID} disabled={off || !text.trim()}>
            {t("follow.send")}
          </Button>
        </ActionBar>
      ) : (
        <ActionBar left={left} note={note}>
          {step.actions
            .filter((a) => a.id !== apart)
            .sort((a, b) => ORDER[a.kind] - ORDER[b.kind])
            .map((a) =>
              a.href ? (
                <ButtonLink key={a.id} kind={a.kind} href={a.href}>
                  {a.label}
                </ButtonLink>
              ) : a === primary ? (
                <Button key={a.id} kind="primary" type="submit" form={FORM_ID} disabled={off || (notReady && !step.free_text.enabled)}>
                  {a.label}
                </Button>
              ) : (
                <Button key={a.id} kind={a.kind} disabled={off} data-sv-action={a.id} onClick={() => act(a.id)}>
                  {a.label}
                </Button>
              ),
            )}
        </ActionBar>
      )}
    </form>
  );
}
