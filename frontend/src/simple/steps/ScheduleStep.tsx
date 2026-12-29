import { useState } from "react";
import { useCopy } from "../context";
import Asleep from "../parts/Asleep";
import StepShell, { type StepProps } from "./StepShell";

export default function ScheduleStep(p: StepProps) {
  const { t } = useCopy();
  const { options, timezone, scheduler_runs } = p.step.props;
  const [selected, setSelected] = useState<string>(p.step.props.selected);
  return (
    <StepShell {...p} notReady={!selected} answer={() => ({ values: { selected } })}>
      <fieldset className="sv-rows sv-options" disabled={p.sending}>
        <legend className="sv-sr">{p.step.title}</legend>
        {options.map((o: { id: string; label: string }) => (
          <label key={o.id} className="sv-option">
            <input type="radio" name="schedule" checked={selected === o.id} onChange={() => setSelected(o.id)} />
            <span className="sv-option-name">{o.label}</span>
          </label>
        ))}
      </fieldset>
      {p.fieldErrors.selected && <p className="sv-field-error">{p.fieldErrors.selected}</p>}
      <p className="sv-small">{t("schedule.zone", { zone: timezone })}</p>
      {scheduler_runs === false && selected !== "manual" && <Asleep />}
    </StepShell>
  );
}
