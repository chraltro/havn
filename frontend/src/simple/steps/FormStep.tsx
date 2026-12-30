import { useEffect, useState } from "react";
import { useCopy } from "../context";
import { DataUseFold } from "../parts/DataUse";
import FileField from "../parts/FileField";
import Field, { type FieldSpec } from "../parts/Field";
import StepShell, { type StepProps } from "./StepShell";
import { leftIn } from "./drafts";
import { useFields } from "./useFields";

interface Guide {
  title: string;
  steps: { text: string; link?: { label: string; url: string } }[];
}

/** `Salgsbudsjett_2026.xlsx` is Salgsbudsjett 2026. */
const titleOf = (file: string) =>
  file.replace(/\.[^.]*$/, "").replace(/[_\s]+/g, " ").trim().replace(/^./, (c) => c.toUpperCase());

export default function FormStep(p: StepProps) {
  const { t } = useCopy();
  const fields: FieldSpec[] = p.step.props.fields;
  const guide: Guide | undefined = p.step.props.guide;
  const { values, set, answer } = useFields(p.step.id, fields, p.fieldErrors, leftIn(p.session.id, p.step)?.values?.fields);
  const [uploading, setUploading] = useState(false);
  // With several files each has the name of its file, and there is none to write.
  const [others, setOthers] = useState<string[]>(() => fields.find((f) => f.type === "file")?.more ?? []);
  // An error is about what was sent, so it goes when the field changes.
  const [changed, setChanged] = useState<string[]>([]);
  useEffect(() => setChanged([]), [p.fieldErrors]);
  const change = (name: string, value: string) => {
    setChanged((now) => [...now, name]);
    set(name, value);
  };
  const errorOf = (f: FieldSpec) => (changed.includes(f.name) ? undefined : p.fieldErrors[f.name]);
  const uploaded = (from: FieldSpec, name: string, more: string[]) => {
    change(from.name, name);
    setOthers(more);
    // A name nobody has typed follows the file, also when the file is changed.
    for (const f of fields) if (f.from_file === from.name && (more.length > 0 || ["", titleOf(values[from.name])].includes(values[f.name].trim()))) change(f.name, titleOf(name));
  };
  return (
    <StepShell {...p} answer={answer} notReady={uploading}>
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
      {fields.map((f) =>
        f.type === "file" ? (
          <FileField
            key={f.name}
            field={f}
            session={p.session.id}
            value={values[f.name]}
            more={others}
            onUploaded={(name, more) => uploaded(f, name, more)}
            onBusy={setUploading}
            error={errorOf(f)}
            disabled={p.sending}
          />
        ) : f.from_file && others.length > 0 && !p.fieldErrors[f.name] ? (
          <p key={f.name} className="sv-small">
            {t("file.each_named")}
          </p>
        ) : (
          <Field
            key={f.name}
            field={f}
            value={values[f.name]}
            onChange={(v) => change(f.name, v)}
            error={errorOf(f)}
            disabled={p.sending}
          />
        ),
      )}
      {fields.some((f) => f.type === "file") && <DataUseFold file />}
    </StepShell>
  );
}
