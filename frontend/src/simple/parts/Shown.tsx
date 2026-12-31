import { isCode } from "../../table/totals";
import ExportFileView, { type ViewKind } from "../../ExportFileView";
import { simple } from "../api";
import { useCopy } from "../context";
import DataTable from "./DataTable";
import Mark from "./Mark";

const NOTE = { success: "pass", warn: "warn", problem: "fail" } as Record<string, "pass" | "warn" | "fail">;

export interface ShownChild {
  kind: "heading" | "text" | "note" | "table" | "code" | "view";
  value?: string;
  tone?: string;
  /** What a line of text is about. Of a table that is a file: its name, and how many rows it has. */
  title?: string;
  caption?: string;
  label?: string;
  columns?: (string | { name: string; label?: string; type?: string })[];
  rows?: any[][];
  /** A file that is looked at: how it is shown, and where the preview keeps it. */
  view?: ViewKind;
  token?: string;
  file?: string;
  pages?: string[];
}

/** A file's columns are shown by the names the file gives them, and one of numbers is set as numbers. */
function fileColumns(names: string[], rows: any[][], file?: string) {
  // A spreadsheet shows a date the way it is written here. A text file has the characters themselves.
  const dated = !/\.(csv|tsv|txt|json)$/i.test(file ?? "");
  return names.map((label, i) => {
    const values = rows.map((r) => r[i]).filter((v) => v !== null && v !== undefined);
    const type = values.length && values.every((v) => typeof v === "number") ? "DOUBLE" : dated && values.length && values.every((v) => /^\d{4}-\d\d-\d\d$/.test(String(v))) ? "DATE" : "VARCHAR";
    // Account 6540 is a name, and is not to look like an amount.
    return { name: isCode(label, values) ? `c${i}_id` : `c${i}`, label: label || " ", type };
  });
}

/** One thing a step or a preview shows that is not a field: a line of text, a note, a table or the text of a file. */
export default function Shown({ child, label }: { child: ShownChild; label: string }) {
  const { t } = useCopy();
  const c = child;
  if (c.kind === "view" && c.token && c.file) {
    const token = c.token;
    return (
      <section className="sv-made">
        <h2 className="sv-made-name">{c.title}</h2>
        {c.caption && <p className="sv-small">{c.caption}</p>}
        <ExportFileView
          kind={c.view ?? "image"}
          name={c.file}
          load={() => simple.keptFile(token, c.file!)}
          pages={(c.pages ?? []).map((page) => () => simple.keptFile(token, page))}
          words={{ loading: t("exports.view_loading"), failed: t("exports.view_gone"), open: t("exports.view_open") }}
        />
      </section>
    );
  }
  if (c.kind === "heading") return <h2 className="sv-made-name">{c.value}</h2>;
  if (c.kind === "text" && c.title)
    return (
      <div className="sv-about-one">
        <h3>{c.title}</h3>
        <p>{c.value}</p>
      </div>
    );
  if (c.kind === "text") return <p>{c.value}</p>;
  if (c.kind === "note")
    return (
      <p className="sv-line">
        {NOTE[c.tone ?? ""] && <Mark tone={NOTE[c.tone ?? ""]} />}
        <span>{c.value}</span>
      </p>
    );
  if (c.kind === "code")
    return (
      <section className="sv-made">
        {c.label && <h2 className="sv-made-name">{c.label}</h2>}
        <pre className="sv-made-text" tabIndex={0}>
          {c.value}
        </pre>
      </section>
    );
  const rows = c.rows ?? [];
  if (c.title !== undefined) {
    const columns = fileColumns((c.columns ?? []).map(String), rows, c.title);
    return (
      <section className="sv-made">
        <h2 className="sv-made-name">{c.title}</h2>
        {c.caption && <p className="sv-small">{c.caption}</p>}
        {columns.length > 0 && rows.length > 0 && (
          <div className="sv-wide">
            <DataTable table={{ columns, rows, row_count: rows.length, truncated: false }} label={c.title} inFull />
          </div>
        )}
      </section>
    );
  }
  const columns = (c.columns ?? []).map((x) => (typeof x === "string" ? { name: x } : x));
  return (
    <div className="sv-wide">
      <DataTable table={{ columns, rows, row_count: rows.length, truncated: false }} label={label} />
    </div>
  );
}

