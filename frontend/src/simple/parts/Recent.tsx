import { useState } from "react";
import { useCopy } from "../context";
import { when } from "../format";
import type { Asked } from "../types";
import Link from "./Link";

const FIRST = 5;

/** What somebody has asked before, the last first: a press opens the answer, and nothing is worked out again. */
export default function Recent({ asked, discard, putBack }: { asked: Asked[]; discard: (id: string) => void; putBack: (slug: string) => void }) {
  const { locale, t } = useCopy();
  const [all, setAll] = useState(false);
  return (
    <>
      <ul className="sv-rows sv-recent">
        {asked.slice(0, all ? undefined : FIRST).map((a) => {
          const text = a.text ?? t(a.private ? "recent.private" : "recent.nameless");
          return (
            <li key={a.id ?? a.slug ?? a.deleted}>
              {a.deleted ? <span>{text}</span> : <Link className="sv-textlink" href={a.slug ? `/simple/a/${encodeURIComponent(a.slug)}` : `/simple/new/${encodeURIComponent(a.id!)}`}>{text}</Link>}
              <span className="sv-small">
                {a.deleted ? t("recent.deleted") : a.id && !a.kept ? t("recent.unsaved") : when(locale, a.at)}
                {a.id && !a.kept && (
                  <button type="button" className="sv-textlink" aria-label={t("recent.discard", { text })} onClick={() => discard(a.id!)}>
                    {t("action.discard")}
                  </button>
                )}
                {a.deleted && (
                  <button type="button" className="sv-textlink" aria-label={t("bin.back_named", { title: text })} onClick={() => putBack(a.deleted!)}>
                    {t("tile.undo")}
                  </button>
                )}
              </span>
            </li>
          );
        })}
      </ul>
      {asked.length > FIRST && (
        <button type="button" className="sv-textlink sv-small" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? t("home.open_fewer") : t("home.open_more", { count: asked.length - FIRST })}
        </button>
      )}
    </>
  );
}
