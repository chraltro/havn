import { useId, useState } from "react";
import { useCopy } from "../context";
import Button from "../parts/Button";
import Field from "../parts/Field";
import Mark from "../parts/Mark";
import { useDraft } from "./drafts";
import StepShell, { type StepProps } from "./StepShell";

interface Option {
  id: string;
  label: string;
  description?: string;
  /** What is lost when it is left out. */
  without?: string;
}

/** From this many on, ticking them one by one is work. */
const MANY = 5;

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
  const extra = step.props.toggle as { name: string; label: string; help?: string; value: boolean } | undefined;
  const [on, setOn] = useState(!!extra?.value);
  const free = step.free_text.enabled;
  const typed = text.trim();
  // Pressing the primary action with nothing chosen or typed says what it waits for.
  const [nudged, setNudged] = useState(false);
  const nudge = nudged && !typed && !(multiple && selected.length) ? t(options.length ? "choice.pick_or_type" : "choice.type_first") : undefined;
  const toggle = (o: string) => setSelected((now) => (now.includes(o) ? now.filter((x) => x !== o) : [...now, o]));

  // Where pressing an option is the only answer, the button that sends has nothing to send.
  const actions = multiple || free ? step.actions : step.actions.filter((a) => a.kind !== "primary");

  return (
    <StepShell
      {...p}
      step={{ ...step, actions }}
      notReady={multiple ? !selected.length && !typed : !typed}
      onNotReady={() => setNudged(true)}
      answer={() => ({ values: { selected: multiple ? selected : [], ...(extra && { [extra.name]: on }) }, text: typed || null })}
    >
      {multiple && options.length > MANY && (
        <p className="sv-inline sv-pick">
          <span className="sv-small">{t("choice.picked", { count: selected.length, total: options.length })}</span>
          <Button small kind="quiet" disabled={sending || selected.length === options.length} onClick={() => setSelected(options.map((o) => o.id))}>
            {t("choice.all")}
          </Button>
          <Button small kind="quiet" disabled={sending || !selected.length} onClick={() => setSelected([])}>
            {t("choice.none")}
          </Button>
        </p>
      )}
      {multiple ? (
        <ul className="sv-rows sv-options">
          {options.map((o) => (
            <li key={o.id}>
              <label className="sv-option">
                <input type="checkbox" checked={selected.includes(o.id)} disabled={sending} onChange={() => toggle(o.id)} />
                <span className="sv-option-name">{o.label}</span>
                {o.description && <span className="sv-option-text">{o.description}</span>}
              </label>
              {o.without && !selected.includes(o.id) && (
                <p className="sv-line sv-without" role="status">
                  <Mark tone="warn" />
                  <span>{o.without}</span>
                </p>
              )}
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
      {extra && (
        <label className="sv-option">
          <input type="checkbox" checked={on} disabled={sending} onChange={() => setOn(!on)} />
          <span className="sv-option-name">{extra.label}</span>
          {extra.help && <span className="sv-option-text">{extra.help}</span>}
        </label>
      )}
      {fieldErrors.selected && !free && (
        <p className="sv-field-error" role="alert">
          {fieldErrors.selected}
        </p>
      )}
      {free && (
        <Field
          field={{ name: "text", type: "sentence", label: options.length ? t("choice.other") : step.title, placeholder: step.free_text.placeholder ?? undefined }}
          value={text}
          onChange={setText}
          error={fieldErrors.text ?? fieldErrors.selected ?? nudge}
          disabled={sending}
        />
      )}
    </StepShell>
  );
}
