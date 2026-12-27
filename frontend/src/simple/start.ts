import { simple } from "./api";
import { navigate } from "./route";
import { markMine } from "./mine";
import { keepDraft } from "./steps/drafts";
import type { Locale } from "./types";
import { seedSession } from "./useWizard";

export interface Known {
  /** Typed in, for the person to read over and send. */
  text?: string;
  /** Sent at once: a question in their own words, or the id of a ready one. */
  ask?: { text: string } | { ready: string };
  source?: string;
  /** The dashboard to change. */
  dashboard?: string;
  /** The saved answer to go on from. */
  answer?: string;
}

/** Start a conversation and open it, with what is known already. */
export async function start(kind: string, locale: Locale, { text, ask, ...about }: Known = {}) {
  let payload = await simple.create(kind, locale, about);
  markMine(payload.session.id);
  if (ask) {
    const ready = "ready" in ask;
    payload = await simple.answer(payload.session.id, {
      step_id: payload.step.id,
      action: "continue",
      values: { selected: ready ? [ask.ready] : [] },
      text: ready ? null : ask.text,
    });
  }
  if (text) keepDraft(payload.step.id, "text", text);
  seedSession(payload);
  navigate(`/simple/new/${encodeURIComponent(payload.session.id)}`);
}
