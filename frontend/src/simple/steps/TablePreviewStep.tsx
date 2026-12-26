import { useState } from "react";
import { useCopy } from "../context";
import { whole } from "../format";
import DataTable from "../parts/DataTable";
import Field from "../parts/Field";
import Mark from "../parts/Mark";
import type { Table } from "../types";
import StepShell, { type StepProps } from "./StepShell";

interface Option {
  id: string;
  label: string;
}

/** What a file looks like before it is loaded, and what the user can say about it. */
interface Choices {
  choices: { key: string; label: string; kind: string; misfits: Record<string, number> }[];
  kinds: Option[];
  /** Not there for sheets that are put together: each has its own. */
  header?: { value: string; options: Option[] };
  notes: { tone: string; text: string }[];
}

const NOTE = { warn: "warn", problem: "fail" } as Record<string, "warn" | "fail">;

export default function TablePreviewStep(p: StepProps) {
  return p.step.props.choices ? (
    <FilePreview {...p} />
  ) : (
    <StepShell {...p}>
      <Preview {...p} />
    </StepShell>
  );
}

const Preview = (p: StepProps) => (
  <div className="sv-wide">
    <DataTable table={p.step.props as Table} label={p.step.title} hiddenWords="table.hidden_model" />
  </div>
);

function FilePreview(p: StepProps) {
  const { locale, t } = useCopy();
  const { choices, kinds, header, notes } = p.step.props as Choices;
  const rows = whole(locale, (p.step.props as Table).row_count);
  const [picked, setPicked] = useState(() => Object.fromEntries(choices.map((c) => [c.key, c.kind])));
  return (
    <StepShell
      {...p}
      step={{ ...p.step, actions: p.step.actions.filter((a) => a.id !== "reread") }}
      answer={() => ({ values: { kinds: picked } })}
    >
      {notes.map((n) => (
        <p key={n.text} className="sv-line">
          {NOTE[n.tone] && <Mark tone={NOTE[n.tone]} />}
          <span>{n.text}</span>
        </p>
      ))}
      <Preview {...p} />
      {header && (
        <Field
          field={{ name: "header", label: t("file.header"), type: "select", required: true, options: header.options }}
          value={header.value}
          // Choosing another row reads the file again at once: the button for it would only repeat the choice.
          onChange={(v) => p.send("reread", { header: v })}
          disabled={p.sending}
        />
      )}
      <section className="sv-section">
        <h2>{t("file.columns")}</h2>
        <ul className="sv-rows sv-kinds">
          {choices.map((c) => {
            const lost = c.misfits[picked[c.key]] ?? 0;
            return (
              <li key={c.key}>
                <span className="sv-col">{c.label}</span>
                <select
                  aria-label={t("file.kind_of", { column: c.label })}
                  value={picked[c.key]}
                  disabled={p.sending}
                  onChange={(e) => setPicked({ ...picked, [c.key]: e.target.value })}
                >
                  {kinds.map((k) => (
                    <option key={k.id} value={k.id}>
                      {k.label}
                    </option>
                  ))}
                </select>
                {lost > 0 && (
                  <span className="sv-line" role="status">
                    <Mark tone="warn" />
                    <span>
                      {t(picked[c.key] === "date" ? "file.not_dates" : "file.not_numbers", { count: whole(locale, lost), total: rows })}
                    </span>
                  </span>
                )}
              </li>
            );
          })}
        </ul>
        {p.fieldErrors.kinds && (
          <p className="sv-field-error" role="alert">
            {p.fieldErrors.kinds}
          </p>
        )}
      </section>
    </StepShell>
  );
}
