import DataTable from "../parts/DataTable";
import type { Table } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function TablePreviewStep(p: StepProps) {
  return (
    <StepShell {...p}>
      <div className="sv-wide">
        <DataTable table={p.step.props as Table} label={p.step.title} hiddenWords="table.hidden_model" />
      </div>
    </StepShell>
  );
}
