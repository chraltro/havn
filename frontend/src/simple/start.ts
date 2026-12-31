import { simple, StatusError } from "./api";
import { navigate } from "./route";
import { markMine } from "./mine";
import { keepDraft } from "./steps/drafts";
import type { Locale, Payload } from "./types";
import { seedSession } from "./useWizard";

export interface Known {
  /** Typed in, for the person to read over and send. */
  text?: string;
  /** Sent at once: a question in their own words, or the id of a ready one. */
  ask?: { text: string } | { ready: string };
  source?: string;
  /** The dashboard to change. */
  dashboard?: string;
  /** Make a dashboard of what there is, with nothing to choose first. */
  at_once?: boolean;
  /** The saved answer to go on from. */
  answer?: string;
  /** Look in the data for what is asked about the answer, which stays as it is. */
  look?: boolean;
}

/** How far a start has come, so that one that lost its network goes on from there. */
export interface Begun {
  session?: string;
  step?: string;
}

async function begin(kind: string, locale: Locale, about: Omit<Known, "text" | "ask" | "look">, begun: Begun): Promise<Payload> {
  if (begun.session) {
    const again = await simple.session(begun.session).catch((e) => {
      if (e instanceof StatusError) return null;
      throw e;
    });
    if (again) return again;
  }
  const payload = await simple.create(kind, locale, about);
  Object.assign(begun, { session: payload.session.id, step: payload.step.id });
  markMine(payload.session.id);
  return payload;
}

/** Start a conversation and open it, with what is known already. */
export async function start(kind: string, locale: Locale, { text, ask, look, ...about }: Known = {}, begun: Begun = {}, onBegun?: () => void) {
  let payload = await begin(kind, locale, about, begun);
  onBegun?.();
  // Past its first step the question has arrived, and only the word back was lost.
  if (ask && payload.step.id === begun.step) {
    const ready = "ready" in ask;
    payload = await simple
      .answer(payload.session.id, {
        step_id: payload.step.id,
        action: "continue",
        values: { selected: ready ? [ask.ready] : [], ...(look && { look }) },
        text: ready ? null : ask.text,
      })
      .catch((e) => {
        if (e instanceof StatusError && e.status === 409 && e.body?.step) return e.body as Payload;
        throw e;
      });
  }
  if (text) keepDraft(payload.step.id, "text", text);
  seedSession(payload);
  navigate(`/simple/new/${encodeURIComponent(payload.session.id)}`);
}
