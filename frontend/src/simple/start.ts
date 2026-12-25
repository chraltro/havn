import { simple } from "./api";
import { navigate } from "./route";
import { keepDraft } from "./steps/drafts";
import type { Locale } from "./types";
import { seedSession } from "./useWizard";

/** Start a conversation and open it, with what is known already typed in. */
export async function start(kind: string, locale: Locale, { text, source }: { text?: string; source?: string } = {}) {
  const payload = await simple.create(kind, locale, source);
  if (text) keepDraft(payload.step.id, "text", text);
  seedSession(payload);
  navigate(`/simple/new/${encodeURIComponent(payload.session.id)}`);
}
