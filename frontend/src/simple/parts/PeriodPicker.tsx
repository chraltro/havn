import { periodText } from "../../charts/format";
import { useCopy } from "../context";
import { PERIODS, type Period } from "../dashboards";

interface Props {
  period: Period;
  /** The one just chosen, while its numbers are on their way. */
  chosen: string;
  onPick: (id: string) => void;
}

/** One period for every tile. */
export default function PeriodPicker({ period, chosen, onPick }: Props) {
  const { locale, t } = useCopy();
  const month = (PERIODS as readonly string[]).includes(chosen) ? "" : chosen;
  // A month from an earlier visit may have left the data since.
  const months = month && !period.months.includes(month) ? [month, ...period.months] : period.months;
  return (
    <div className="sv-periods" role="group" aria-label={t("period.label")}>
      {PERIODS.map((id) => (
        <button key={id} type="button" className="sv-btn sv-btn-row" aria-pressed={chosen === id} onClick={() => onPick(id)}>
          {t(`period.${id}`)}
        </button>
      ))}
      {months.length > 0 && (
        <select
          className="sv-btn sv-btn-row"
          aria-label={t("period.one_month")}
          data-on={month ? "" : undefined}
          value={month}
          onChange={(e) => e.target.value && onPick(e.target.value)}
        >
          <option value="" disabled hidden>
            {t("period.one_month")}
          </option>
          {months.map((m) => (
            <option key={m} value={m}>
              {periodText(locale, m, "month")}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
