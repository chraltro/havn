import DataTable from "../parts/DataTable";
import Field, { type FieldSpec } from "../parts/Field";
import Mark from "../parts/Mark";
import StepShell, { type StepProps } from "./StepShell";
import { useFields } from "./useFields";

const NOTE = { success: "pass", warn: "warn", problem: "fail" } as Record<string, "pass" | "warn" | "fail">;

export default function ComposeStep(p: StepProps) {
  const children: any[] = p.step.props.children;
  const fields: FieldSpec[] = children.filter((c) => c.kind === "field");
  const { values, set, answer } = useFields(p.step.id, fields, p.fieldErrors);
  return (
    <StepShell {...p} answer={answer}>
      {children.map((c, i) => {
        if (c.kind === "text") return <p key={i}>{c.value}</p>;
        if (c.kind === "note")
          return (
            <p key={i} className="sv-line">
              {NOTE[c.tone] && <Mark tone={NOTE[c.tone]} />}
              <span>{c.value}</span>
            </p>
          );
        if (c.kind === "table") {
          const columns = c.columns.map((x: any) => (typeof x === "string" ? { name: x } : x));
          return (
            <div key={i} className="sv-wide">
              <DataTable table={{ columns, rows: c.rows, row_count: c.rows.length, truncated: false }} label={p.step.title} />
            </div>
          );
        }
        return (
          <Field
            key={c.name}
            field={c}
            value={values[c.name]}
            onChange={(v) => set(c.name, v)}
            error={p.fieldErrors[c.name]}
            disabled={p.sending}
          />
        );
      })}
    </StepShell>
  );
}
