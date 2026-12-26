import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { when } from "../format";
import type { Explanation as Text } from "../types";

export const EXPLAIN_POLL_MS = 1500;

/** What the numbers say: the language model's text, or `fallback`, the page's own sentence. */
export default function Explanation({ text, fallback, writing, onWrite }: {
  text?: Text | null;
  fallback: ReactNode;
  writing?: boolean;
  /** Given when the text can be written, or written again. */
  onWrite?: () => void;
}) {
  const { locale, t } = useCopy();
  return (
    <>
      <p className="sv-cap">{text ? text.text : fallback}</p>
      {(text || onWrite || writing) && (
        <p className="sv-small sv-by" role="status">
          {writing ? (
            t("explain.writing")
          ) : text ? (
            t("explain.by", { who: text.by ?? t("explain.model"), when: when(locale, text.written_at) })
          ) : (
            <button type="button" className="sv-textlink" onClick={() => onWrite!()}>
              {t("explain.write")}
            </button>
          )}
        </p>
      )}
    </>
  );
}

/**
 * Have the text about a saved answer written, in a session of its own, and call `done` when it has ended.
 * `kind` is the session's; what `start` is given is what the text is about, else `slug`.
 */
export function useWriting(slug: string, done: () => Promise<void>, kind = "explain_answer") {
  const { locale } = useCopy();
  const [session, setSession] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  // Another answer, or another language: the text being written is not for this page.
  useEffect(() => {
    setSession(null);
    setFailed(false);
  }, [slug, locale]);

  const start = useCallback(async (about?: string) => {
    setFailed(false);
    setProblem(null);
    setSession("");
    try {
      const { session: made } = await simple.create(kind, locale, { source: about ?? slug });
      if (alive.current) setSession(made.id);
    } catch {
      if (alive.current) {
        setSession(null);
        setFailed(true);
      }
    }
  }, [slug, locale, kind]);

  useEffect(() => {
    if (!session) return;
    let over = false;
    const timer = setInterval(async () => {
      try {
        const { step } = await simple.session(session);
        if (over || step.pending) return;
        over = true;
        clearInterval(timer);
        const made = step.props.tone === "success";
        // The text is on the page before the line about writing it is gone.
        if (made) await done();
        if (!alive.current) return;
        setSession((now) => (now === session ? null : now));
        setFailed(!made);
        setProblem(step.error ?? null);
      } catch {
        if (over) return;
        over = true;
        clearInterval(timer);
        setSession(null);
        setFailed(true);
      }
    }, EXPLAIN_POLL_MS);
    return () => {
      over = true;
      clearInterval(timer);
    };
  }, [session, done]);

  return { start, writing: session !== null, failed, problem };
}
