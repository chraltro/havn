/**
 * A question asked where there was no network. It is kept in this browser until it is sent, also when the page is
 * loaded again in between, and it goes when the person signs out or takes it back.
 */
import type { Known } from "./start";

const KEY = "havn_question";
/** What nobody sent the same day is not sent by itself. */
const FOR_MS = 12 * 3_600_000;

export interface KeptQuestion {
  ask: NonNullable<Known["ask"]>;
  /** The saved answer it goes on from. */
  answer?: string;
  look?: boolean;
  at: number;
  /** The conversation begun for it, and the step it answers: so that it is asked once, also when only the reply was lost. */
  session?: string;
  step?: string;
}

export function keptQuestion(): KeptQuestion | null {
  try {
    const got = JSON.parse(localStorage.getItem(KEY) ?? "null");
    return got?.ask && Date.now() - got.at < FOR_MS ? got : null;
  } catch {
    return null;
  }
}

export function keepQuestion(q: KeptQuestion | null) {
  try {
    if (q) localStorage.setItem(KEY, JSON.stringify(q));
    else localStorage.removeItem(KEY);
  } catch {
    // Not kept: it is still sent from the page it was asked on.
  }
}
