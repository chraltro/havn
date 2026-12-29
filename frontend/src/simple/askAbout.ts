import { simple } from "./api";
import type { Locale, ReplyTo } from "./types";

export const LOOK_EVERY_MS = 1000;
/** A reply that has not come after this long is not waited for. */
const LONGEST_MS = 180_000;

/** What became of it: a reply in words, or that it is an order to change the answer. */
export interface Told {
  reply: ReplyTo | null;
  change: boolean;
}

/** What somebody wrote under a saved answer, read by the server's background job. */
export async function askAbout(slug: string, text: string, locale: Locale, time?: string | null, gone: () => boolean = () => false): Promise<Told> {
  const made = await simple.create("ask_about", locale, { source: slug });
  let { step } = await simple.answer(made.session.id, { step_id: made.step.id, action: "continue", values: time ? { time } : {}, text });
  const until = Date.now() + LONGEST_MS;
  while (step.pending && !gone() && Date.now() < until) {
    await new Promise((done) => setTimeout(done, LOOK_EVERY_MS));
    ({ step } = await simple.session(made.session.id));
  }
  return { reply: step.props.reply ?? null, change: !!step.props.change };
}
