import { useId, useState } from "react";
import { tr, type StringId } from "../simple/strings";
import type { Locale } from "../simple/types";
import type { JudgeRow } from "./api";
import { headOf, isDay, monthName, monthOf, wordsOf, type Shown } from "./cells";

export interface Said {
  reason: string;
  /** The columns in which other rows have to be like this one, when it is said of all of them. */
  same?: string[];
  month_of?: string | null;
}

interface Props {
  locale: Locale;
  answer: "fine" | "wrong";
  busy: boolean;
  /** All but the one that names the row, with where they stand in it. */
  columns: Shown[];
  waits: JudgeRow[];
  /** The one row it is about. Without it there are several, and nothing is said of others like them. */
  row?: JudgeRow;
  /** What there is to say already. */
  suggested?: string;
  onSave: (said: Said) => void;
  onCancel: () => void;
}

/** Why a row is fine, or what has to be done about it, and whether that holds for others too. */
export default function JudgeForm({ locale, answer, busy, columns, waits, row, suggested = "", onSave, onCancel }: Props) {
  const t = (id: StringId, values?: Record<string, string | number>) => tr(locale, id, values);
  const id = useId();
  const others = columns.filter((c) => !isDay(c.type));
  const day = columns.find((c) => isDay(c.type) && row?.cells[c.i] != null);
  const [reason, setReason] = useState(suggested);
  const [like, setLike] = useState(false);
  const [same, setSame] = useState(() => others.filter((c) => /^(VARCHAR|ENUM)/.test(c.type ?? "")).map((c) => c.name));
  const [monthly, setMonthly] = useState(false);
  const alike = row
    ? waits.filter((r) => others.every((c) => !same.includes(c.name) || String(r.cells[c.i]) === String(row.cells[c.i])) && (!monthly || !day || monthOf(r.cells[day.i]) === monthOf(row.cells[day.i])))
    : [];
  const nothing = like && !same.length && !monthly;
  const ready = (answer === "wrong" || reason.trim()) && !nothing;
  return (
    <form
      className="hv-judge-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready && !busy) onSave({ reason: reason.trim(), ...(like && { same, month_of: monthly ? day?.name : null }) });
      }}
      onKeyDown={(e) => e.key === "Escape" && onCancel()}
    >
      <label htmlFor={id}>{t(answer === "fine" ? "judge.why" : "judge.what")}</label>
      <input id={id} type="text" autoFocus maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
      {row && answer === "fine" && (
        <label className="hv-judge-check">
          <input type="checkbox" checked={like} onChange={(e) => setLike(e.target.checked)} />
          {t("judge.like")}
        </label>
      )}
      {like && row && (
        <fieldset>
          <legend>{t("judge.alike")}</legend>
          {others.map((c) => (
            <label key={c.name} className="hv-judge-check">
              <input type="checkbox" checked={same.includes(c.name)} onChange={(e) => setSame(e.target.checked ? [...same, c.name] : same.filter((n) => n !== c.name))} />
              <span>{headOf(locale, c)}: {wordsOf(locale, row.cells[c.i], c, c.places)}</span>
            </label>
          ))}
          {day && (
            <label className="hv-judge-check">
              <input type="checkbox" checked={monthly} onChange={(e) => setMonthly(e.target.checked)} />
              <span>{t("judge.month", { month: monthName(locale, monthOf(row.cells[day.i])) })}</span>
            </label>
          )}
          <p className="hv-judge-soft" role="status">{nothing ? t("judge.pick_one") : t("judge.covers", { count: alike.length })}</p>
        </fieldset>
      )}
      <span className="hv-judge-acts">
        <button type="submit" className="hv-looks-btn hv-looks-main" disabled={busy || !ready}>{t("judge.save")}</button>
        <button type="button" className="hv-looks-btn" onClick={onCancel}>{t("judge.cancel")}</button>
      </span>
    </form>
  );
}
