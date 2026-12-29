import { useState } from "react";
import type { Step } from "../types";

/*
 * What stands in the fields of the step on the screen, outside React: signing
 * in again after the session ran out takes the whole view down and puts it
 * back. One step at a time, in memory only, and never a secret.
 */
let kept: { step: string; values: Record<string, string> } = { step: "", values: {} };

/*
 * What stood in a step when its way back was pressed, by session and step, so
 * that coming to it again finds it as it was. In memory only, never a secret.
 */
const left = new Map<string, { values?: any; text?: string | null }>();
const placeOf = (session: string, step: Step) => `${session}/${step.state}/${step.title}`;

export function leaveStep(session: string, step: Step, answer: { values?: any; text?: string | null } | undefined) {
  if (!answer) return;
  const kept = (step.props.fields ?? []).filter((f: { type: string }) => f.type !== "secret" && f.type !== "file").map((f: { name: string }) => f.name);
  const fields = answer.values?.fields;
  left.set(
    placeOf(session, step),
    fields ? { values: { fields: Object.fromEntries(kept.filter((k: string) => k in fields).map((k: string) => [k, fields[k]])) } } : answer,
  );
}

/** The step was answered, so the server has it from here on. */
export const answeredStep = (session: string, step: Step) => left.delete(placeOf(session, step));

export const leftIn = (session: string, step: Step) => left.get(placeOf(session, step));

export function draftOf(step: string): Record<string, string> {
  return kept.step === step ? kept.values : {};
}

export function keepDraft(step: string, name: string, value: string) {
  kept = { step, values: { ...draftOf(step), [name]: value } };
}

/** `useState` for a text field that survives the view being put up again on the same step. */
export function useDraft(step: string, name: string, first: string) {
  const [value, setValue] = useState(() => draftOf(step)[name] ?? first);
  const set = (next: string) => {
    keepDraft(step, name, next);
    setValue(next);
  };
  return [value, set] as const;
}
