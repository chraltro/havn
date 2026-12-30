import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { when } from "../format";
import type { Explanation as Text } from "../types";
import Button from "./Button";

export const EXPLAIN_POLL_MS = 1500;

/** The sentence under the number, written by whoever is on the page. */
export interface OwnWords {
  open: boolean;
  set: (open: boolean) => void;
  /** Empty words are the page's own sentence again. */
  save: (text: string) => Promise<void>;
}

function Words({ start, own }: { start: string; own: OwnWords }) {
  const { t } = useCopy();
  const [text, setText] = useState(start);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await own.save(text.trim());
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="sv-field sv-writing">
      <textarea aria-label={t("explain.edit")} rows={3} maxLength={2000} autoFocus value={text} disabled={busy} onChange={(e) => setText(e.target.value)} />
      <p className="sv-small sv-hint">{t("explain.edit_help")}</p>
      <div className="sv-draft-choice">
        <Button small disabled={busy} onClick={save}>
          {t("explain.edit_save")}
        </Button>
        <Button small kind="quiet" disabled={busy} onClick={() => own.set(false)}>
          {t("action.cancel")}
        </Button>
      </div>
    </div>
  );
}

/** What the numbers say: the language model's text, or `fallback`, the page's own sentence. */
export default function Explanation({ text, fallback, writing, onWrite, own }: {
  text?: Text | null;
  fallback: ReactNode;
  writing?: boolean;
  /** Given when the text can be written, or written again. */
  onWrite?: () => void;
  /** Given to someone who may write it themselves. */
  own?: OwnWords;
}) {
  const { locale, t } = useCopy();
  if (own?.open) return <Words start={text?.text ?? (typeof fallback === "string" ? fallback : "")} own={own} />;
  return (
    <>
      {text?.other_numbers && fallback && <p className="sv-cap">{fallback}</p>}
      <p className={text?.other_numbers ? undefined : "sv-cap"}>{text ? text.text : fallback}</p>
      {(text || onWrite || writing) && (
        <p className="sv-small sv-by" role="status">
          {writing ? (
            t("explain.writing")
          ) : text ? (
            <>
              {text.own ? t(text.other_numbers ? "explain.other_numbers" : "explain.own", { who: text.by ?? "", when: when(locale, text.written_at) }).replace(/ {2,}/, " ") : t("explain.by", { who: text.by ?? t("explain.model"), when: when(locale, text.written_at) })}{" "}
              {own && (
                <button type="button" className="sv-textlink sv-noprint" onClick={() => own.set(true)}>
                  {t("explain.edit")}
                </button>
              )}
            </>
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
