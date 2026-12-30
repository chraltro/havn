import { useId } from "react";
import { useCopy } from "../context";
import PasswordInput from "../../PasswordInput";
import Sentence from "./Sentence";

export interface FieldSpec {
  name: string;
  label: string;
  type?: string;
  help?: string;
  required?: boolean;
  placeholder?: string;
  options?: ({ id: string; label: string } | string)[];
  value?: string | number;
  /** For a file: the endings the browser offers, and the size the server takes. */
  accept?: string;
  max_bytes?: number;
  /** Whether several can be chosen at once, and the names of those the server has after the first. */
  multiple?: boolean;
  more?: string[];
  /** What a password manager is to do with a secret. */
  autocomplete?: string;
  /** The file field whose name this one starts out with. */
  from_file?: string;
}

interface Props {
  field: FieldSpec;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  disabled?: boolean;
  autoFocus?: boolean;
  maxLength?: number;
  /** The page says the label right over it already. */
  said?: boolean;
}

export default function Field({ field, value, onChange, error, disabled, autoFocus, maxLength = 2000, said }: Props) {
  const { t } = useCopy();
  const id = useId();
  const described = [field.help && `${id}-help`, error && `${id}-error`].filter(Boolean).join(" ") || undefined;
  const common = {
    id,
    name: field.name,
    value,
    disabled,
    autoFocus,
    "aria-describedby": described,
    "aria-invalid": error ? true : undefined,
    "aria-required": field.required || undefined,
  };
  return (
    <div className="sv-field">
      <label htmlFor={id} className={said ? "sv-sr" : undefined}>
        {field.label}
        {field.required === false && <span className="sv-optional"> ({t("field.optional")})</span>}
      </label>
      {field.help && (
        <p id={`${id}-help`} className="sv-small">
          {field.help}
        </p>
      )}
      {field.type === "select" ? (
        <select {...common} onChange={(e) => onChange(e.target.value)}>
          {!(field.required && value) && <option value="">{t("field.select")}</option>}
          {(field.options ?? []).map((o) => {
            const option = typeof o === "string" ? { id: o, label: o } : o;
            return (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            );
          })}
        </select>
      ) : field.type === "sentence" ? (
        <Sentence {...common} value={value} maxLength={maxLength} placeholder={field.placeholder} onChange={onChange} />
      ) : field.type === "secret" ? (
        <PasswordInput
          {...common}
          words={{ show: t("field.eye_show"), hide: t("field.eye_hide") }}
          maxLength={maxLength}
          autoComplete={field.autocomplete ?? "new-password"}
          spellCheck={false}
          placeholder={field.placeholder}
          onChange={(e) => onChange(e.target.value)}
        />
      ) : (
        <input
          {...common}
          maxLength={maxLength}
          type="text"
          inputMode={field.type === "number" ? "decimal" : field.type === "url" ? "url" : undefined}
          autoComplete="off"
          spellCheck={field.type === "url" ? false : undefined}
          placeholder={field.placeholder}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
      {error && (
        <p id={`${id}-error`} className="sv-field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
