import { useState } from "react";
import { DataUseFold } from "../parts/DataUse";
import ColumnPicker, { ColumnCount, decisionsOf, outOf, peopleOf } from "../parts/ColumnPicker";
import type { ReviewTable } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function ColumnReviewStep(p: StepProps) {
  const tables: ReviewTable[] = p.step.props.tables;
  const [decisions, setDecisions] = useState(() => decisionsOf(tables));
  const [people, setPeople] = useState(() => peopleOf(tables));
  const [out, setOut] = useState(() => outOf(tables));
  return (
    <StepShell {...p} left={<ColumnCount decisions={decisions} out={out} />} answer={() => ({ values: { decisions, people, leave_out: out } })}>
      {p.fieldErrors.decisions && (
        <p className="sv-field-error" role="alert">
          {p.fieldErrors.decisions}
        </p>
      )}
      <ColumnPicker
        tables={tables}
        decisions={decisions}
        onChange={setDecisions}
        people={people}
        onPeople={setPeople}
        out={out}
        onOut={setOut}
        disabled={p.sending}
      />
      <DataUseFold />
    </StepShell>
  );
}
