import { useEffect, useState } from "react";
import type { FieldSpec } from "../parts/Field";
import { draftOf, keepDraft } from "./drafts";

/** Values of a server-described form. What was typed survives a refused answer, secrets do not. */
export function useFields(step: string, fields: FieldSpec[], errors: Record<string, string>, left?: Record<string, unknown>) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((f) => [f.name, f.type === "secret" ? "" : (draftOf(step)[f.name] ?? String(left?.[f.name] ?? f.value ?? ""))])),
  );
  useEffect(() => {
    if (!Object.keys(errors).length) return;
    setValues((now) => ({ ...now, ...Object.fromEntries(fields.filter((f) => f.type === "secret").map((f) => [f.name, ""])) }));
    // Only a new set of errors empties the secrets; typing a new one must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [errors]);
  const set = (name: string, value: string) => {
    if (fields.some((f) => f.name === name && f.type !== "secret")) keepDraft(step, name, value);
    setValues((now) => ({ ...now, [name]: value }));
  };
  const answer = () => ({
    values: {
      fields: Object.fromEntries(
        fields.map((f) => [f.name, f.type === "number" ? values[f.name].replace(/\s/g, "").replace(",", ".") : values[f.name]]),
      ),
    },
  });
  return { values, set, answer };
}
