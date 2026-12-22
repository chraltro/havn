import Field, { type FieldSpec } from "../parts/Field";
import StepShell, { type StepProps } from "./StepShell";
import { useFields } from "./useFields";

interface Guide {
  title: string;
  steps: { text: string; link?: { label: string; url: string } }[];
}

export default function FormStep(p: StepProps) {
  const fields: FieldSpec[] = p.step.props.fields;
  const guide: Guide | undefined = p.step.props.guide;
  const { values, set, answer } = useFields(p.step.id, fields, p.fieldErrors);
  return (
    <StepShell {...p} answer={answer}>
      {guide && (
        <section className="sv-section sv-guide">
          <h2>{guide.title}</h2>
          <ol>
            {guide.steps.map((s, i) => (
              <li key={i}>
                {s.text}
                {s.link && (
                  <>
                    {" "}
                    <a href={s.link.url} target="_blank" rel="noreferrer">
                      {s.link.label}
                    </a>
                  </>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}
      {fields.map((f) => (
        <Field
          key={f.name}
          field={f}
          value={values[f.name]}
          onChange={(v) => set(f.name, v)}
          error={p.fieldErrors[f.name]}
          disabled={p.sending}
        />
      ))}
    </StepShell>
  );
}
