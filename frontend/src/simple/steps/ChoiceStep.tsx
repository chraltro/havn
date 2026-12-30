import { useId, useState } from "react";
import { useCopy } from "../context";
import Button from "../parts/Button";
import Field from "../parts/Field";
import Mark from "../parts/Mark";
import { leftIn, useDraft } from "./drafts";
import StepShell, { type StepProps } from "./StepShell";

interface Option {
  id: string;
  label: string;
  description?: string;
  /** What is lost when it is left out. */
  without?: string;
  /** Kept folded away together with the others of its group. */
  group?: string;
}

/** From this many on, ticking them one by one is work. */
const MANY = 5;
/** From this many on, looking through them is work too. */
const LONG = 12;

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
  const [before] = useState(() => leftIn(p.session.id, step));
  const [selected, setSelected] = useState<string[]>(before?.values?.selected ?? step.props.selected ?? []);
  const [text, setText] = useDraft(step.id, "text", before?.text ?? step.props.text ?? "");
  const extra = step.props.toggle as { name: string; label: string; help?: string; value: boolean } | undefined;
  const [on, setOn] = useState<boolean>(!!((extra && before?.values?.[extra.name]) ?? extra?.value));
  const free = step.free_text.enabled;
  // What can be written instead, after something that could not be done.
  const tries: string[] = step.props.tries ?? [];
  const typed = text.trim();
  // Pressing the primary action with nothing chosen or typed says what it waits for.
  const [nudged, setNudged] = useState(false);
  const nudge = nudged && !typed && !(multiple && selected.length) ? t(options.length ? "choice.pick_or_type" : "choice.type_first") : undefined;
  const [find, setFind] = useState("");
  const sought = find.trim().toLowerCase();
  const fits = (o: Option) => !sought || [o.label, o.description, o.id, o.group].some((w) => w?.toLowerCase().includes(sought));
  const first = options.filter((o) => !o.group);
  const groups = [...new Set(options.flatMap((o) => o.group ?? []))];
  const toggle = (o: string) => setSelected((now) => (now.includes(o) ? now.filter((x) => x !== o) : [...now, o]));

  // Where pressing an option is the answer, the button that sends has nothing to send before something is typed.
  const actions = multiple || typed || !options.length ? step.actions : step.actions.filter((a) => a.kind !== "primary" || a.href);

  const list = (some: Option[]) => (
    <ul className="sv-rows sv-options">
      {some.map((o) => (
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
  );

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
      {multiple && (options.length > LONG || !!groups.length) && (
        <input
          type="search"
          className="sv-table-find"
          value={find}
          placeholder={t("choice.find")}
          aria-label={t("choice.find")}
          onChange={(e) => setFind(e.target.value)}
        />
      )}
      {multiple && sought && !options.some(fits) && <p role="status">{t("choice.no_match", { words: find.trim() })}</p>}
      {multiple ? (
        <>
          {list(first.filter(fits))}
          {groups.map((g) => {
            const own = options.filter((o) => o.group === g);
            const shown = own.filter(fits);
            const picked = own.filter((o) => selected.includes(o.id)).length;
            if (!shown.length) return null;
            return (
              <details key={`${g}${sought && "?"}`} className="sv-group" open={!!sought || undefined}>
                <summary>
                  {t("choice.group", { group: g, count: shown.length })}
                  {!!picked && <span className="sv-small">{t("choice.group_picked", { picked })}</span>}
                </summary>
                {own.length > MANY && !sought && (
                  <Button
                    small
                    kind="quiet"
                    disabled={sending}
                    onClick={() => {
                      const ids = own.map((o) => o.id);
                      setSelected((now) => (picked === own.length ? now.filter((x) => !ids.includes(x)) : [...new Set([...now, ...ids])]));
                    }}
                  >
                    {t(picked === own.length ? "choice.none" : "choice.all")}
                  </Button>
                )}
                {list(shown)}
              </details>
            );
          })}
        </>
      ) : (
        options.length > 0 && (
          <ul className="sv-rows sv-options sv-act">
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
          said={!options.length}
          error={fieldErrors.text ?? fieldErrors.selected ?? nudge}
          disabled={sending}
        />
      )}
      {!!tries.length && (
        <p className="sv-ask-ready sv-tries">
          <span className="sv-small">{t("choice.tries")}</span>
          {tries.map((words) => (
            <button key={words} type="button" className="sv-textlink" disabled={sending} onClick={() => setText(words)}>
              {words}
            </button>
          ))}
        </p>
      )}
    </StepShell>
  );
}
