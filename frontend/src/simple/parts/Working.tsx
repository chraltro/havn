import { useEffect } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Home } from "../types";
import { ButtonLink } from "./Button";
import Mark from "./Mark";

export const LOOK_EVERY_MS = 3000;
type Open = Home["open_sessions"][number];

/** The questions that are being worked out, and the data that is being loaded. */
export default function Working({ running, reload }: { running: Open[]; reload: () => void }) {
  const { t } = useCopy();
  const ids = running.map((s) => s.id).join(" ");
  useEffect(() => {
    if (!ids) return;
    let gone = false;
    let timer: ReturnType<typeof setTimeout>;
    const look = async () => {
      const got = await Promise.all(ids.split(" ").map((id) => simple.session(id).catch(() => null)));
      if (gone) return;
      if (got.some((p) => p && !p.step.pending)) reload();
      timer = setTimeout(look, LOOK_EVERY_MS);
    };
    timer = setTimeout(look, LOOK_EVERY_MS);
    return () => {
      gone = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids]);
  if (!running.length) return null;
  const words = (s: Open) => (s.about ? `: ${s.about}` : "");
  return (
    <ul className="sv-rows sv-open sv-working" role="status">
      {running.map((s) => (
        <li key={s.id}>
          <span className="sv-line">
            <Mark tone="run" />
            <span>
              {s.kind === "load_source" ? t("late.sources") : `${t("work.running")}${words(s)}`}
            </span>
          </span>
          <ButtonLink small href={`/simple/new/${encodeURIComponent(s.id)}`}>
            {t("work.follow")}
          </ButtonLink>
        </li>
      ))}
    </ul>
  );
}
