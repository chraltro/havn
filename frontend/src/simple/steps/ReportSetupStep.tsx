import { useState } from "react";
import { useCopy } from "../context";
import Mark from "../parts/Mark";
import ReportForm, { chosen } from "../parts/ReportForm";
import type { ReportChoices } from "../types";
import { draftOf, keepDraft } from "./drafts";
import StepShell, { type StepProps } from "./StepShell";

/** The report the language model suggested, in the form a report is otherwise made with. */
export default function ReportSetupStep(p: StepProps) {
  const { t } = useCopy();
  const { id } = p.step;
  const props = p.step.props as ReportChoices & {
    asked?: string | null;
    period_note?: string | null;
    notes?: string[];
    cannot?: { title: string; why: string }[];
  };
  const [value, setValue] = useState<ReportChoices>(() => {
    const kept = draftOf(id).report;
    return kept ? JSON.parse(kept) : props;
  });
  const change = (next: ReportChoices) => {
    keepDraft(id, "report", JSON.stringify(next));
    setValue(next);
  };
  const wrong = p.fieldErrors.answers ?? p.fieldErrors.period;
  return (
    <StepShell {...p} answer={() => ({ values: chosen(value) })} notReady={!value.answers.some((a) => a.selected)}>
      {props.asked && <p className="sv-asked">{t("setup.asked", { text: props.asked })}</p>}
      <p>{t("setup.look_over")}</p>
      {!!props.cannot?.length && (
        <section className="sv-section">
          <h2>{t("setup.cannot")}</h2>
          {props.cannot.map((c) => (
            <p key={c.title} className="sv-line sv-note">
              <Mark tone="warn" />
              <span>
                {c.title}: {c.why}
              </span>
            </p>
          ))}
        </section>
      )}
      <ReportForm
        value={value}
        onChange={change}
        disabled={p.sending}
        periodNote={value.period === props.period ? props.period_note : null}
      />
      {props.notes?.map((n) => (
        <p key={n} className="sv-small">
          {n}
        </p>
      ))}
      {wrong && (
        <p className="sv-field-error" role="alert">
          {wrong}
        </p>
      )}
    </StepShell>
  );
}
