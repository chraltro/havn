import { useCopy } from "../context";
import { useStart } from "../pages/useStart";
import type { Answer } from "../types";
import Button from "./Button";
import Mark from "./Mark";

/** Somebody changed the models of an answer after its words were written: what it counts now, and a way to new words. */
export default function ChangedSince({ slug, changed, can }: { slug: string; changed: NonNullable<Answer["changed"]>; can: boolean }) {
  const { t } = useCopy();
  const { start, starting, problem } = useStart(null);
  return (
    <div className="sv-line sv-note">
      <Mark tone="warn" />
      <span>
        {changed.year ? t("changed.year", { year: changed.year }) : t("changed.text")} {changed.now}
      </span>
      {can && (
        <Button small disabled={starting} onClick={() => start("new_question", { answer: slug, ask: { text: changed.ask } })}>
          {t("changed.write")}
        </Button>
      )}
      {problem && (
        <span className="sv-field-error" role="alert">
          {problem}
        </span>
      )}
    </div>
  );
}
