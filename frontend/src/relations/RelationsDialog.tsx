import { $tag } from "../words";
import React, { useEffect, useMemo, useState, type CSSProperties } from "react";
import { api, type FoundRelation, type RelationFile } from "../api";
import FocusTrap from "../FocusTrap";

const table = (column: string) => column.slice(0, column.lastIndexOf("."));
const field = (column: string) => column.slice(column.lastIndexOf(".") + 1);
const count = (n: number) => n.toLocaleString($tag());
const WHY: Record<string, string> = {
  join: "Your models join them",
  made: "It is made from that column",
  name: "They have the same name",
};

/** What a suggestion was tried on, in one line. */
function tried(f: FoundRelation): string {
  const said = [WHY[f.why] ?? ""];
  said.push(f.missing ? `${count(f.missing)} of ${count(f.values)} values are not found there` : `all ${count(f.values)} values are found there`);
  if (f.filled < f.rows) said.push(`${count(f.rows - f.filled)} of ${count(f.rows)} rows say nothing, and are left out when somebody presses one`);
  return `${said.join(", ")}.`;
}

/**
 * The relations between tables, and the ones havn suggests. A press in one chart reaches the charts on other tables
 * along the ones that are on. `why` is what sent somebody here: a card that did not follow.
 */
export default function RelationsDialog({ why, onChange, onClose }: { why?: string | null; onChange?: () => void; onClose: () => void }) {
  const [file, setFile] = useState<RelationFile | null>(null);
  const [found, setFound] = useState<{ relations: FoundRelation[]; columns: { column: string; of: string }[] } | null>(null);
  const [looking, setLooking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const look = async () => {
    setLooking(true);
    setError(null);
    try {
      setFound(await api.suggestRelations());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLooking(false);
    }
  };
  useEffect(() => {
    api.relations().then((f) => {
      setFile(f);
      if (!f.relations.length && !f.problems.length) void look();
    }, (e) => setError(e.message));
  }, []);

  /** Writes the file and tells the dashboard, which reads its numbers again. */
  async function save(next: Pick<RelationFile, "relations" | "columns">): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      setFile(await api.saveRelations({ ...next, stamp: file?.stamp }));
      onChange?.();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  if (!file) return <Shell onClose={onClose}>{error ? <p role="alert" style={st.error}>{error}</p> : <p style={st.text}>Loading</p>}</Shell>;
  const turnOn = async (chosen: FoundRelation[], columns: { column: string; of: string }[] = []) => {
    const ok = await save({
      relations: [...file.relations, ...chosen.map((f) => ({ many: f.many, one: f.one, active: true }))],
      columns: { ...file.columns, ...Object.assign({}, ...chosen.map((f) => f.columns)), ...Object.fromEntries(columns.map((c) => [c.column, c.of])) },
    });
    if (ok) setFound((was) => was && { relations: was.relations.filter((f) => !chosen.includes(f)), columns: was.columns.filter((c) => !columns.includes(c)) });
  };
  const change = (at: number, active: boolean | null) =>
    save({ columns: file.columns, relations: active === null ? file.relations.filter((_, i) => i !== at) : file.relations.map((r, i) => (i === at ? { ...r, active } : r)) });
  const more = (found?.relations.length ?? 0) + (found?.columns.length ?? 0);

  return (
    <Shell onClose={onClose}>
      <p style={st.text}>
        When somebody presses a customer in one chart, the charts on other tables follow along these. From the table with one row for each, to the ones with many. Saved in <code>{file.file}</code>, which can also be edited by hand.
      </p>
      {why && <p role="note" style={{ ...st.text, color: "var(--havn-text)" }}>{why}</p>}
      {file.problems.map((p) => <p key={p} role="alert" style={st.error}>{p}</p>)}
      {error && <p role="alert" style={st.error}>{error}</p>}
      <div style={st.list}>
        {file.relations.length > 0 && <h4 style={st.head}>Relations</h4>}
        {file.relations.map((r, i) => (
          <div key={`${r.many} ${r.one}`} style={st.row}>
            <label style={st.pair}>
              <input type="checkbox" checked={r.active} disabled={busy} onChange={(e) => change(i, e.target.checked)} style={st.tick} />
              <Pair many={r.many} one={r.one} off={!r.active} />
            </label>
            <button type="button" style={st.plain} disabled={busy} onClick={() => change(i, null)} aria-label={`Remove the relation from ${r.many} to ${r.one}`}>Remove</button>
          </div>
        ))}
        {Object.keys(file.columns).length > 0 && <h4 style={st.head}>The same thing in another table</h4>}
        {Object.entries(file.columns).map(([a, b]) => (
          <div key={a} style={st.row}>
            <span style={st.pair}><Pair many={a} one={b} same /></span>
            <button type="button" style={st.plain} disabled={busy} onClick={() => save({ relations: file.relations, columns: Object.fromEntries(Object.entries(file.columns).filter(([c]) => c !== a)) })} aria-label={`Remove ${a}`}>Remove</button>
          </div>
        ))}
        {adding && <NewRelation busy={busy} onAdd={async (r) => { if (await save({ columns: file.columns, relations: [...file.relations, { ...r, active: true }] })) setAdding(false); }} onCancel={() => setAdding(false)} />}

        {looking && <p style={{ ...st.text, padding: "8px 0" }}>Looking at the models and at the data</p>}
        {found && !looking && (
          <>
            <div style={{ display: "flex", alignItems: "center" }}>
              <h4 style={{ ...st.head, flex: 1 }}>{more ? "Suggested" : "No more relations were found."}</h4>
              {more > 1 && <button type="button" style={st.plain} disabled={busy} onClick={() => turnOn(found.relations, found.columns)}>Turn on all {more}</button>}
            </div>
            {found.relations.map((f) => (
              <div key={`${f.many} ${f.one}`} style={st.row}>
                <span style={{ ...st.pair, display: "block" }}>
                  <Pair many={f.many} one={f.one} />
                  <span style={st.note}>{tried(f)}{Object.keys(f.columns).length > 0 && ` Also ${Object.keys(f.columns).map(field).join(", ")}.`}</span>
                </span>
                <button type="button" style={st.on} disabled={busy} onClick={() => turnOn([f])} aria-label={`Turn on ${f.many} to ${f.one}`}>Turn on</button>
              </div>
            ))}
            {found.columns.map((c) => (
              <div key={c.column} style={st.row}>
                <span style={{ ...st.pair, display: "block" }}>
                  <Pair many={c.column} one={c.of} same />
                  <span style={st.note}>It is a copy of that column.</span>
                </span>
                <button type="button" style={st.on} disabled={busy} onClick={() => turnOn([], [c])} aria-label={`Turn on ${c.column}`}>Turn on</button>
              </div>
            ))}
          </>
        )}
      </div>
      <div style={st.footer}>
        {!adding && <button type="button" style={st.cancel} onClick={() => setAdding(true)}>Add by hand</button>}
        {!looking && <button type="button" style={st.cancel} onClick={look}>Look for relations</button>}
        <span style={{ flex: 1 }} />
        <button type="button" style={st.save} onClick={onClose}>Done</button>
      </div>
    </Shell>
  );
}

function Shell({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  return (
    <FocusTrap labelledBy="havn-relations-title" className="" style={st.overlay} onClick={(e: React.MouseEvent) => e.target === e.currentTarget && onClose()} onEscape={onClose}>
      <div style={st.panel}>
        <h3 id="havn-relations-title" style={st.heading}>Relations between tables</h3>
        {children}
      </div>
    </FocusTrap>
  );
}

function Pair({ many, one, same, off }: { many: string; one: string; same?: boolean; off?: boolean }) {
  return (
    <span style={{ ...st.names, opacity: off ? 0.55 : 1 }}>
      <span><span style={st.of}>{table(many)}.</span>{field(many)}</span>
      <span style={st.arrow}>{same ? "is the same as" : "many to one"}</span>
      <span><span style={st.of}>{table(one)}.</span>{field(one)}</span>
    </span>
  );
}

/** Two tables and a column in each. */
function NewRelation({ busy, onAdd, onCancel }: { busy: boolean; onAdd: (r: { many: string; one: string }) => void; onCancel: () => void }) {
  const [tables, setTables] = useState<string[]>([]);
  const [many, setMany] = useState(["", ""]);
  const [one, setOne] = useState(["", ""]);
  useEffect(() => {
    api.listTables().then((all: { schema: string; name: string }[]) => setTables(all.map((t) => `${t.schema}.${t.name}`).filter((t) => !t.startsWith("landing.") && !t.startsWith("_"))), () => {});
  }, []);
  const ready = many.every(Boolean) && one.every(Boolean) && many[0] !== one[0];
  return (
    <form style={st.form} onSubmit={(e) => { e.preventDefault(); if (ready) onAdd({ many: many.join("."), one: one.join(".") }); }}>
      <Column label="Many rows for each" tables={tables} value={many} onChange={setMany} />
      <Column label="One row for each" tables={tables} value={one} onChange={setOne} />
      <div style={{ display: "flex", gap: 8 }}>
        <button type="submit" style={{ ...st.on, opacity: ready && !busy ? 1 : 0.5 }} disabled={!ready || busy}>Add</button>
        <button type="button" style={st.plain} onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function Column({ label, tables, value: [at, column], onChange }: { label: string; tables: string[]; value: string[]; onChange: (v: string[]) => void }) {
  const [columns, setColumns] = useState<string[]>([]);
  const [schema, name] = useMemo(() => at.split("."), [at]);
  useEffect(() => {
    if (!name) return undefined;
    let gone = false;
    api.describeTable(schema, name).then((d: { columns?: { name: string }[] }) => { if (!gone) setColumns((d.columns ?? []).map((c) => c.name)); }, () => {});
    return () => { gone = true; };
  }, [schema, name]);
  return (
    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
      <span style={{ ...st.note, width: 130 }}>{label}</span>
      <select aria-label={`${label}: table`} style={st.select} value={at} onChange={(e) => onChange([e.target.value, ""])}>
        <option value="">Choose a table</option>
        {tables.map((t) => <option key={t} value={t}>{t}</option>)}
      </select>
      <select aria-label={`${label}: column`} style={st.select} value={column} disabled={!at} onChange={(e) => onChange([at, e.target.value])}>
        <option value="">Choose a column</option>
        {columns.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    </div>
  );
}

const button: CSSProperties = { borderRadius: 6, padding: "6px 14px", cursor: "pointer", fontSize: 13, whiteSpace: "nowrap" };
const st: Record<string, CSSProperties> = {
  overlay: { position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 },
  panel: { background: "var(--havn-bg)", border: "1px solid var(--havn-border)", borderRadius: 12, width: 760, maxWidth: "94vw", maxHeight: "86vh", display: "flex", flexDirection: "column", color: "var(--havn-text)" },
  heading: { margin: 0, padding: "16px 20px 0", fontSize: 16, fontWeight: 600 },
  text: { margin: 0, padding: "6px 20px 0", fontSize: 12.5, lineHeight: 1.5, color: "var(--havn-text-secondary)" },
  error: { margin: 0, padding: "6px 20px 0", fontSize: 12.5, color: "var(--havn-red)" },
  list: { flex: 1, overflow: "auto", padding: "4px 20px 12px" },
  head: { margin: "14px 0 4px", fontSize: 12.5, fontWeight: 600 },
  row: { display: "flex", alignItems: "center", gap: 10, padding: "7px 0", borderBottom: "1px solid var(--havn-border)" },
  pair: { display: "flex", alignItems: "center", gap: 8, flex: 1, minWidth: 0 },
  names: { display: "inline-flex", flexWrap: "wrap", gap: "2px 8px", fontSize: 13, overflowWrap: "anywhere" },
  of: { color: "var(--havn-text-secondary)" },
  arrow: { color: "var(--havn-accent)", fontSize: 12 },
  note: { display: "block", fontSize: 12, color: "var(--havn-text-secondary)", marginTop: 2 },
  tick: { accentColor: "var(--havn-accent)" },
  form: { display: "flex", flexDirection: "column", gap: 8, padding: "12px 0" },
  select: { background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: 6, padding: "6px 8px", fontSize: 13, flex: 1, minWidth: 180 },
  footer: { display: "flex", gap: 8, padding: "12px 20px", borderTop: "1px solid var(--havn-border)" },
  plain: { ...button, background: "none", border: "none", color: "var(--havn-text-secondary)", padding: "6px 4px", textDecoration: "underline" },
  on: { ...button, background: "none", border: "1px solid var(--havn-accent)", color: "var(--havn-accent)" },
  cancel: { ...button, background: "none", border: "1px solid var(--havn-border)", color: "var(--havn-text-secondary)", padding: "8px 14px" },
  save: { ...button, background: "var(--havn-accent)", color: "var(--havn-on-accent)", border: "none", padding: "8px 18px", fontWeight: 600 },
};
