import { useCopy } from "../context";
import { dayText, when } from "../format";
import type { NotLoaded } from "../types";

/** That yesterday is not loaded yet and when it will be, so that nobody takes the day before for it. */
export default function Late({ of, busy, onLoad }: { of: NotLoaded; busy?: boolean; onLoad?: () => void }) {
  const { locale, t } = useCopy();
  const year = String(new Date().getFullYear());
  return (
    <p className="sv-late">
      <span>
        {t("late.day", { day: dayText(locale, of.day, year) })}
        {of.at && ` ${t("late.next", { when: when(locale, of.at) })}`}
      </span>{" "}
      {onLoad && (
        <button type="button" className="sv-textlink" disabled={busy} onClick={onLoad}>
          {t("sources.load")}
        </button>
      )}
    </p>
  );
}
