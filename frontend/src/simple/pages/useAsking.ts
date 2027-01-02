import { wasCancelled } from "../mine";
import { navigate } from "../route";
import type { Home } from "../types";
import { useStart } from "./useStart";

const sameWords = (text: string) => text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean).join(" ");
/** An answer that is not saved is not kept up to date: the day after, it is worked out again. */
const isToday = (at: string) => new Date(at).toDateString() === new Date().toDateString();

/** What a person can ask and has asked, and asking it: what was answered before is opened, and not worked out again. */
export function useAsking(data: Home | null, resume = true) {
  const starter = useStart(data, resume);
  const recent = (data?.recent ?? []).filter((a) => !a.id || !wasCancelled(a.id));
  const before = (text: string) => recent.find((a) => !a.changed && !a.deleted && a.text && sameWords(a.text) === sameWords(text) && (a.slug || isToday(a.at)));
  const ask = (known: Parameters<typeof starter.start>[1] & object) => {
    const there = known.ask && "text" in known.ask ? before(known.ask.text) : undefined;
    if (there) navigate(there.slug ? `/simple/a/${encodeURIComponent(there.slug)}` : `/simple/new/${encodeURIComponent(there.id!)}`);
    else starter.start("new_question", known);
  };
  const ready = (data?.ready ?? []).filter((r) => !recent.some((a) => a.text && sameWords(a.text) === sameWords(r.text)));
  const empty = !!data && !data.sources.length && !data.answers.length && !data.has_data;
  return { ...starter, ask, recent, ready, empty, canAsk: !!data?.can_ask && !empty };
}
