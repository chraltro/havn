import { useState } from "react";

/*
 * What stands in the fields of the step on the screen, outside React: signing
 * in again after the session ran out takes the whole view down and puts it
 * back. One step at a time, in memory only, and never a secret.
 */
let kept: { step: string; values: Record<string, string> } = { step: "", values: {} };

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
