import { useState } from "react";
import ColumnPicker, { ColumnCount, decisionsOf } from "../parts/ColumnPicker";
import type { ReviewTable } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function ColumnReviewStep(p: StepProps) {
  const tables: ReviewTable[] = p.step.props.tables;
  const [decisions, setDecisions] = useState(() => decisionsOf(tables));
  return (
    <StepShell {...p} left={<ColumnCount decisions={decisions} />} answer={() => ({ values: { decisions } })}>
      {p.fieldErrors.decisions && (
        <p className="sv-field-error" role="alert">
          {p.fieldErrors.decisions}
        </p>
      )}
      <ColumnPicker tables={tables} decisions={decisions} onChange={setDecisions} disabled={p.sending} />
    </StepShell>
  );
}
