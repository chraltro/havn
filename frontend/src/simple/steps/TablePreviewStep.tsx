import { useState, type ReactNode } from "react";
import { useCopy } from "../context";
import { whole } from "../format";
import DataTable from "../parts/DataTable";
import Field from "../parts/Field";
import Mark from "../parts/Mark";
import type { Table } from "../types";
import { leftIn } from "./drafts";
import StepShell, { type StepProps } from "./StepShell";

interface Option {
  id: string;
  label: string;
}

/** Where a cell is. The sheet only when several are put together. */
interface Place {
  row: number;
  sheet?: string;
}

interface Choice {
  key: string;
  label: string;
  kind: string;
  misfits: Record<string, number>;
  /** Holds the numbers that say who a person is. */
  birth?: boolean;
  filled?: number;
  /** The first cells that cannot be read, by kind. `text` is null in a private column. */
  unread?: Record<string, (Place & { text: string | null })[]>;
  /** In how many ways the ones that can be read are written, by kind. */
  ways?: Record<string, number>;
  /** Hours and minutes as they are written, and the number they are read as. */
  hours?: [string, number];
  without?: Place[];
  spellings?: string[][];
}

/** What a file looks like before it is loaded, and what the user can say about it. */
interface Choices {
  choices: Choice[];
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
  <Covered table={p.step.props as Table}>
    {(table) => <DataTable still inFull table={table} label={p.step.title} hiddenWords="table.hidden_model" />}
  </Covered>
);

const COVER = "•••••";

/** Private columns are covered until somebody asks for them: a preview fills the screen before anybody has. */
function Covered({ table, children }: { table: Table; children: (table: Table) => ReactNode }) {
  const { t } = useCopy();
  const [open, setOpen] = useState(false);
  const covered = table.columns.filter((c) => c.private);
  const shown =
    open || !covered.length
      ? table
      : {
          ...table,
          columns: table.columns.map((c) => (c.private ? { ...c, type: "VARCHAR" } : c)),
          rows: table.rows.map((r) => r.map((v, i) => (table.columns[i].private && v !== null ? COVER : v))),
        };
  return (
    <>
      {covered.length > 0 && (
        <p className="sv-inline sv-covered">
          <span className="sv-small">
            {t(open ? "file.uncovered" : "file.covered", { columns: covered.map((c) => c.label ?? c.name).join(", ") })}
          </span>
          <button type="button" className="sv-textlink" aria-expanded={open} onClick={() => setOpen(!open)}>
            {t(open ? "file.cover" : "file.uncover")}
          </button>
        </p>
      )}
      <div className="sv-wide">{children(shown)}</div>
    </>
  );
}

function FilePreview(p: StepProps) {
  const { locale, t } = useCopy();
  const { choices, kinds, header, notes } = p.step.props as Choices;
  const rows = whole(locale, (p.step.props as Table).row_count);
  const [picked, setPicked] = useState<Record<string, string>>(() => {
    const before = leftIn(p.session.id, p.step)?.values?.kinds;
    return Object.fromEntries(choices.map((c) => [c.key, before?.[c.key] ?? c.kind]));
  });
  const placed = (list: Place[]) =>
    t("file.rows", { rows: list.map((u) => (u.sheet ? `${u.sheet} ${u.row}` : String(u.row))).join(", ") });
  /** The cells that are lost, so that they can be found and put right in the file. */
  const cells = (list: NonNullable<Choice["unread"]>[string], lost: number) => {
    if (!list.length) return "";
    const seen = list.every((u) => u.text === null)
      ? placed(list)
      : list.map((u) => t("file.cell", { row: u.sheet ? `${u.sheet} ${u.row}` : u.row, text: u.text ?? COVER })).join(", ");
    return `${seen}${lost > list.length ? " …" : "."}`;
  };
  const said = (c: Choice, kind: string, lost: number): string[] => {
    if (kind === "skip") return c.birth ? [t("file.birth")] : [];
    const out: string[] = [];
    const ways = c.ways?.[kind] ?? 0;
    if (!lost && ways > 1) out.push(t("file.ways", { ways, total: whole(locale, c.filled ?? 0) }));
    if (kind === "number" && c.hours) out.push(t("file.hours", { from: c.hours[0], to: c.hours[1].toLocaleString(locale === "nb" ? "nb-NO" : "en-GB") }));
    if (c.without?.length) out.push(`${t("file.without", { count: c.without.length })} ${placed(c.without)}.`);
    if (kind === "text") if (c.spellings?.length) out.push(t("file.spellings", { words: c.spellings.map((s) => s.join(" / ")).join(", ") }));
    return out.length ? [out.join(" ")] : [];
  };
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
                      {t(picked[c.key] === "date" ? "file.not_dates" : "file.not_numbers", { count: whole(locale, lost), total: rows })}{" "}
                      {cells(c.unread?.[picked[c.key]] ?? [], lost)}
                    </span>
                  </span>
                )}
                {said(c, picked[c.key], lost).map((line) => (
                  <span key={line} className="sv-small sv-said">
                    {line}
                  </span>
                ))}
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
