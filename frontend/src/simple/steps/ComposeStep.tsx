import { useCopy } from "../context";
import Field, { type FieldSpec } from "../parts/Field";
import Shown from "../parts/Shown";
import StepShell, { type StepProps } from "./StepShell";
import { leftIn } from "./drafts";
import { useFields } from "./useFields";

export default function ComposeStep(p: StepProps) {
  const { t } = useCopy();
  const children: any[] = p.step.props.children;
  const fields: FieldSpec[] = children.filter((c) => c.kind === "field");
  const { values, set, answer } = useFields(p.step.id, fields, p.fieldErrors, leftIn(p.session.id, p.step)?.values?.fields);
  // A step that can be changed in words asks for the words before it sends them.
  const change = p.step.free_text.enabled && p.step.actions.some((a) => a.id === "change" && !a.href);
  return (
    <StepShell {...p} answer={answer} asks={change ? { action: "change", back: t("change.back_preview") } : undefined}>
      {children.map((c, i) =>
        c.kind === "field" ? (
          <Field
            key={c.name}
            field={c}
            value={values[c.name]}
            onChange={(v) => set(c.name, v)}
            error={p.fieldErrors[c.name]}
            disabled={p.sending}
          />
        ) : (
          <Shown key={i} child={c} label={p.step.title} />
        ),
      )}
    </StepShell>
  );
}
