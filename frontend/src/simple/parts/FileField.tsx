import { useId, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { FieldSpec } from "./Field";

interface Props {
  field: FieldSpec;
  session: string;
  /** The name of the file the server has, or "". */
  value: string;
  onUploaded: (name: string) => void;
  onBusy: (busy: boolean) => void;
  error?: string;
  disabled?: boolean;
}

/** A file, sent as soon as it is chosen, so a file the server refuses is known before the form is sent. */
export default function FileField({ field, session, value, onUploaded, onBusy, error, disabled }: Props) {
  const { t } = useCopy();
  const id = useId();
  const [sending, setSending] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const problem = refused ?? (sending ? undefined : error);

  const pick = async (file: File | undefined) => {
    if (!file) return;
    setRefused(null);
    if (field.max_bytes && file.size > field.max_bytes) {
      setRefused(t("file.too_big", { megabytes: Math.floor(field.max_bytes / 1024 / 1024) }));
      return;
    }
    setSending(file.name);
    onBusy(true);
    try {
      onUploaded((await simple.upload(session, file)).name);
    } catch {
      setRefused(t("file.failed"));
    } finally {
      setSending(null);
      onBusy(false);
    }
  };

  return (
    <div className="sv-field">
      <label htmlFor={id}>{field.label}</label>
      {field.help && (
        <p id={`${id}-help`} className="sv-small">
          {field.help}
        </p>
      )}
      <div className="sv-file">
        <input
          id={id}
          type="file"
          name={field.name}
          accept={field.accept}
          disabled={disabled || !!sending}
          aria-describedby={[field.help && `${id}-help`, `${id}-file`, problem && `${id}-error`].filter(Boolean).join(" ")}
          aria-invalid={problem ? true : undefined}
          onChange={(e) => {
            pick(e.target.files?.[0]);
            // The same file can be chosen again after it was corrected.
            e.target.value = "";
          }}
        />
        <label htmlFor={id} className="sv-btn sv-btn-secondary">
          {t(value ? "file.change" : "file.choose")}
        </label>
        <span id={`${id}-file`} role="status">
          {sending ? t("file.sending", { name: sending }) : value || t("file.none")}
        </span>
      </div>
      {problem && (
        <p id={`${id}-error`} className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </div>
  );
}
