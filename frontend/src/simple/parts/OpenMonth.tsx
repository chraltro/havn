import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { period, sentence } from "../format";
import Button from "./Button";

/** Said beside "Prepare": the month the report is about is not locked, and can be locked here. */
export default function OpenMonth({ month }: { month: string }) {
  const { locale, t, why } = useCopy();
  const [state, setState] = useState<"open" | "busy" | "locked">("open");
  const [error, setError] = useState<string | null>(null);
  const name = period(locale, `${month}-01`, "month");
  const lock = async () => {
    setState("busy");
    setError(null);
    try {
      const kept = await simple.lockMonths(month, locale);
      setState(kept.month === month ? "locked" : "open");
    } catch (e) {
      setError(why(e));
      setState("open");
    }
  };
  return (
    <div className="sv-drafts sv-noprint" role="status">
      <p className="sv-small">{state === "locked" ? t("report.month_locked", { month: sentence(name) }) : t("report.month_open", { month: sentence(name) })}</p>
      {state !== "locked" && (
        <Button small disabled={state === "busy"} onClick={lock}>
          {t("report.lock_month", { month: name })}
        </Button>
      )}
      {error && <p className="sv-small">{error}</p>}
    </div>
  );
}
