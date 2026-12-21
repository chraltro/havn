import { useId, useState } from "react";
import { useCopy } from "../context";
import Field from "../parts/Field";
import { useDraft } from "./drafts";
import StepShell, { type StepProps } from "./StepShell";

interface Option {
  id: string;
  label: string;
  description?: string;
}

/**
 * One option: pressing it answers. Several: checkboxes and the primary action.
 * Free text goes with the primary action either way.
 */
export default function ChoiceStep(p: StepProps) {
  const { step, sending, fieldErrors, send } = p;
  const { t } = useCopy();
  const id = useId();
  const options: Option[] = step.props.options;
  const multiple = !!step.props.multiple;
  const [selected, setSelected] = useState<string[]>(step.props.selected ?? []);
  const [text, setText] = useDraft(step.id, "text", step.props.text ?? "");
  const free = step.free_text.enabled;
  const typed = text.trim();
  const toggle = (o: string) => setSelected((now) => (now.includes(o) ? now.filter((x) => x !== o) : [...now, o]));

  return (
    <StepShell
      {...p}
      notReady={multiple ? !selected.length && !typed : !typed}
      answer={() => ({ values: { selected: multiple ? selected : [] }, text: typed || null })}
    >
      {multiple ? (
        <ul className="sv-rows sv-options">
          {options.map((o) => (
            <li key={o.id}>
              <label className="sv-option">
                <input type="checkbox" checked={selected.includes(o.id)} disabled={sending} onChange={() => toggle(o.id)} />
                <span className="sv-option-name">{o.label}</span>
                {o.description && <span className="sv-option-text">{o.description}</span>}
              </label>
            </li>
          ))}
        </ul>
      ) : (
        options.length > 0 && (
          <ul className="sv-rows sv-options">
            {options.map((o) => (
              <li key={o.id}>
                <button
                  type="button"
                  className="sv-option"
                  disabled={sending}
                  aria-describedby={o.description ? `${id}-${o.id}` : undefined}
                  aria-label={o.label}
                  onClick={() => send(step.actions.find((a) => a.kind === "primary")?.id ?? "continue", { selected: [o.id] })}
                >
                  <span className="sv-option-name">{o.label}</span>
                  {o.description && (
                    <span className="sv-option-text" id={`${id}-${o.id}`}>
                      {o.description}
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )
      )}
      {fieldErrors.selected && !free && (
        <p className="sv-field-error" role="alert">
          {fieldErrors.selected}
        </p>
      )}
      {free && (
        <Field
          field={{ name: "text", label: t("choice.other"), placeholder: step.free_text.placeholder ?? undefined }}
          value={text}
          onChange={setText}
          error={fieldErrors.text ?? fieldErrors.selected}
          disabled={sending}
        />
      )}
    </StepShell>
  );
}
