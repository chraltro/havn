import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Noted as Said } from "../types";
import Button from "./Button";
import Field from "./Field";
import Link from "./Link";

type Key = "notes.kept_all" | "notes.kept_own" | "notes.kept_suggested";

/** Write a note down, and say on the page that it is, or why it could not be. */
function useKeeping() {
  const { t, why } = useCopy();
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Key | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const keep = async (what: Promise<unknown>, said: Key) => {
    setBusy(true);
    setProblem(null);
    try {
      await what;
      setDone(said);
    } catch (e) {
      setProblem(why(e));
    }
    setBusy(false);
  };
  const said = done ? (
    <p className="sv-small" role="status">
      {t(done)}{" "}
      <Link className="sv-textlink" href="/simple/notes">
        {t("notes.see")}
      </Link>
    </p>
  ) : (
    problem && (
      <p className="sv-line sv-error" role="alert">
        {problem}
      </p>
    )
  );
  return { busy, done: done !== null, keep, said };
}

const forEveryone = (noted: Said): Key => (noted.can_write ? "notes.kept_all" : "notes.kept_suggested");

/** Over an answer that was put right: an offer to remember it. Nothing is written down without a press. */
export function Remember({ noted }: { noted: Said | null | undefined }) {
  const { locale, t } = useCopy();
  const [text, setText] = useState(noted?.remember?.text ?? "");
  const { busy, done, keep, said } = useKeeping();
  if (!noted?.remember) return null;
  const off = busy || !text.trim();
  const add = (whose: "everyone" | "own") =>
    keep(simple.addNote(whose, text, locale), whose === "own" || noted.alone ? "notes.kept_own" : forEveryone(noted));
  return (
    <section className="sv-panel sv-reply sv-noprint">
      {!done && (
        <>
          <Field
            field={{ name: "note", label: t("notes.remember"), type: "text", required: true }}
            value={text}
            onChange={(v) => setText(String(v))}
          />
          <span className="sv-actions">
            <Button small disabled={off} onClick={() => add("everyone")}>
              {t(noted.alone ? "notes.yes" : noted.can_write ? "notes.for_all" : "notes.suggest")}
            </Button>
            {!noted.alone && !noted.remember.counts && (
              <Button small disabled={off} onClick={() => add("own")}>
                {t("notes.for_me")}
              </Button>
            )}
          </span>
        </>
      )}
      {said}
    </section>
  );
}

/**
 * Under an answer: the notes it follows, and one of the person's own it could not follow, because that would change
 * what a number means.
 */
export default function Noted({ noted }: { noted: Said | null | undefined }) {
  const { locale, t } = useCopy();
  const { busy, done, keep, said } = useKeeping();
  if (!noted || !(noted.followed.length || noted.against.length)) return null;
  const give = (id: string) => keep(simple.changeNote("own", id, { for_everyone: true }, locale), forEveryone(noted));
  return (
    <div className="sv-noted sv-small sv-noprint">
      {noted.followed.length > 0 && (
        <>
          <p>{t("notes.followed")}</p>
          <ul>
            {noted.followed.map((n) => (
              <li key={n.id}>
                <Link className="sv-textlink" href={`/simple/notes?note=${n.id}`}>
                  {n.text}
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
      {!done &&
        noted.against.map((n) => (
          <p key={n.id}>
            {t("notes.against", { text: n.text })}{" "}
            <button type="button" className="sv-textlink" disabled={busy} onClick={() => give(n.id)}>
              {t(noted.can_write ? "notes.to_all" : "notes.suggest")}
            </button>
          </p>
        ))}
      {said}
    </div>
  );
}
