import { useState } from "react";
import { useCopy } from "../context";
import Button from "./Button";
import DayField from "./DayField";

interface Props {
  dates: [string, string] | null;
  /** An empty list takes the days away. */
  save: (dates: string[]) => void;
  close: () => void;
}

/** The first and the last day a dashboard is on the front page instead of the usual one. */
export default function FrontDates({ dates, save, close }: Props) {
  const { t } = useCopy();
  const [from, setFrom] = useState(dates?.[0] ?? "");
  const [to, setTo] = useState(dates?.[1] ?? "");
  const wrong = !!from && !!to && to < from;
  return (
    <form
      className="sv-own-dates sv-front-dates"
      aria-label={t("dash.front_dates")}
      onSubmit={(e) => {
        e.preventDefault();
        if (from && to && !wrong) save([from, to]);
      }}
    >
      <p className="sv-small">{t("dash.front_dates_text")}</p>
      <DayField label={t("period.from")} autoFocus value={from} onChange={setFrom} />
      <DayField label={t("period.to")} value={to} aria-invalid={wrong || undefined} onChange={setTo} />
      <Button small type="submit" disabled={!from || !to || wrong}>
        {t("action.save")}
      </Button>
      {dates && (
        <Button small onClick={() => save([])}>
          {t("dash.front_dates_off")}
        </Button>
      )}
      <Button small kind="quiet" onClick={close}>
        {t("action.cancel")}
      </Button>
      {wrong && (
        <p className="sv-small" role="alert">
          {t("period.wrong")}
        </p>
      )}
    </form>
  );
}
