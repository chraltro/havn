import { useId, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { FieldSpec } from "./Field";

interface Props {
  field: FieldSpec;
  session: string;
  /** The name of the file the server has, or "", and of those after it. */
  value: string;
  more?: string[];
  onUploaded: (name: string, more: string[]) => void;
  onBusy: (busy: boolean) => void;
  error?: string;
  disabled?: boolean;
}

/** A file or several, sent as soon as they are chosen, so one the server refuses is known before the form is sent. */
export default function FileField({ field, session, value, more = [], onUploaded, onBusy, error, disabled }: Props) {
  const { t } = useCopy();
  const id = useId();
  const [sending, setSending] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const problem = refused ?? (sending ? undefined : error);

  const pick = async (files: File[]) => {
    if (!files.length) return;
    setRefused(null);
    const big = field.max_bytes ? files.find((f) => f.size > field.max_bytes!) : undefined;
    if (big) {
      const megabytes = Math.floor(field.max_bytes! / 1024 / 1024);
      setRefused(files.length > 1 ? t("file.one_too_big", { name: big.name, megabytes }) : t("file.too_big", { megabytes }));
      return;
    }
    const empty = files.find((f) => f.size === 0);
    if (empty) {
      setRefused(t("file.empty", { name: empty.name }));
      return;
    }
    onBusy(true);
    const there: string[] = [];
    try {
      for (const file of files) {
        setSending(files.length > 1 ? t("file.sending_of", { name: file.name, at: there.length + 1, of: files.length }) : t("file.sending", { name: file.name }));
        there.push((await simple.upload(session, file, there.length > 0)).name);
      }
    } catch (e) {
      const said = files.length > 1 && (e as { status?: number }).status === 400 ? (e as Error).message : "";
      setRefused(said || (files.length > 1 ? t("file.some_failed", { name: files[there.length].name }) : t("file.failed")));
    } finally {
      if (there.length) onUploaded(there[0], there.slice(1));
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
          multiple={field.multiple}
          disabled={disabled || !!sending}
          aria-describedby={[field.help && `${id}-help`, `${id}-file`, problem && `${id}-error`].filter(Boolean).join(" ")}
          aria-invalid={problem ? true : undefined}
          onChange={(e) => {
            pick([...(e.target.files ?? [])]);
            // The same file can be chosen again after it was corrected.
            e.target.value = "";
          }}
        />
        <label htmlFor={id} className="sv-btn sv-btn-secondary">
          {t(field.multiple ? (value ? "file.change_some" : "file.choose_some") : value ? "file.change" : "file.choose")}
        </label>
        <span id={`${id}-file`} role="status">
          {sending ?? (value ? [value, ...more].join(", ") : t("file.none"))}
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
