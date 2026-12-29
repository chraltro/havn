import React, { useEffect, useState } from "react";
import { api } from "./api";
import FocusTrap from "./FocusTrap";
import { styles } from "./shell/styles";

/**
 * Dialog for creating new SQL or Python models, notebooks, ingest scripts, unit tests or contracts.
 * `about` is the model that is open, which a test or a contract is for until another is chosen.
 */

// What each model language can be materialized as. A Python model's rows
// only exist once its function has run, so it cannot be a view.
const MATERIALIZATIONS = {
  model: ["table", "view"],
  python: ["table", "incremental"],
};
const ABOUT_A_MODEL = ["test", "contract"];
const SELECT = { width: "100%", padding: "6px", background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "4px" };

const contractFor = (model) => {
  const name = model.split(".").pop();
  return `contracts:\n  - name: ${name}\n    description: What the people who use this table can count on\n    model: ${model}\n    severity: error\n    assertions:\n      - row_count > 0\n      # - unique(id)\n      # - no_nulls(id)\n`;
};

export default function NewModelDialog({ onClose, onCreated, about = "", start = "model" }) {
  const [type, setType] = useState(start); // "model", "python", "notebook", "ingest", "test", "contract"
  const [models, setModels] = useState([]);
  const [model, setModel] = useState(about);
  useEffect(() => {
    if (!ABOUT_A_MODEL.includes(type) || models.length) return;
    api.listModels().then((all) => {
      const names = (all || []).map((m) => m.full_name || `${m.schema}.${m.name}`).sort();
      setModels(names);
      setModel((now) => now || names[0] || "");
    }).catch((e) => setError(e.message));
  }, [type]); // eslint-disable-line react-hooks/exhaustive-deps
  const [name, setName] = useState("");
  const [schema, setSchema] = useState("bronze");
  const [materialized, setMaterialized] = useState("table");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState(null);

  const handleCreate = async () => {
    if (ABOUT_A_MODEL.includes(type) ? !model : !name.trim()) {
      setError(ABOUT_A_MODEL.includes(type) ? "Choose a model" : "Name is required");
      return;
    }
    setCreating(true);
    setError(null);
    let written = `ingest/${name}.py`;
    try {
      if (type === "model" || type === "python") {
        const language = type === "python" ? "python" : "sql";
        const result = await api.createModel(name, schema, materialized, "", language);
        if (onCreated) onCreated(result);
      } else if (type === "notebook") {
        await api.createNotebook(name, name);
        if (onCreated) onCreated({ path: `notebooks/${name}.dpnb` });
      } else if (type === "ingest") {
        const path = `ingest/${name}.py`;
        const content = `"""Ingest script: ${name}."""\n\nimport duckdb\n\ndb.execute("CREATE SCHEMA IF NOT EXISTS landing")\n# Add your ingest logic here\nprint("Done")\n`;
        await api.saveFile(path, content, { createOnly: true });
        if (onCreated) onCreated({ path });
      } else {
        const file = type === "test" ? await api.exampleUnitTest(model) : { path: `contracts/${model.split(".").pop()}.yml`, content: contractFor(model) };
        written = file.path;
        await api.saveFile(file.path, file.content, { createOnly: true });
        if (onCreated) onCreated({ path: file.path });
      }
      onClose();
    } catch (e) {
      if (e.conflict && ABOUT_A_MODEL.includes(type)) {
        // More tests and contracts for a model go in the file it has.
        onCreated?.({ path: written, already: true });
        onClose();
        return;
      }
      setError(e.conflict ? `${written} is there already. Choose another name.` : e.message);
    } finally {
      setCreating(false);
    }
  };

  return (
    <FocusTrap labelledBy="havn-new-model-dialog-title" className="dialog-overlay" onClick={onClose} style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 10000 }}>
      <div className="dialog" onClick={(e) => e.stopPropagation()} style={{ background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "8px", padding: "20px", width: "400px", color: "var(--havn-text)" }}>
        <h3 id="havn-new-model-dialog-title" style={{ margin: "0 0 16px" }}>New</h3>

        <div style={{ marginBottom: "12px" }}>
          <label htmlFor="new-model-type" style={{ display: "block", marginBottom: "4px", fontSize: "12px", color: "var(--havn-text-secondary)" }}>Type</label>
          <select id="new-model-type" value={type} onChange={(e) => {
            const next = e.target.value;
            setType(next);
            // Keep the materialization valid for the new kind of model.
            const allowed = MATERIALIZATIONS[next];
            if (allowed && !allowed.includes(materialized)) setMaterialized(allowed[0]);
          }} style={{ width: "100%", padding: "6px", background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "4px" }}>
            <option value="model">SQL Model</option>
            <option value="python">Python Model</option>
            <option value="notebook">Notebook</option>
            <option value="ingest">Ingest Script</option>
            <option value="test">Unit Test</option>
            <option value="contract">Contract</option>
          </select>
        </div>

        {ABOUT_A_MODEL.includes(type) && (
          <div style={{ marginBottom: "12px" }}>
            <label htmlFor="new-model-about" style={{ display: "block", marginBottom: "4px", fontSize: "12px", color: "var(--havn-text-secondary)" }}>Model</label>
            <select id="new-model-about" value={model} onChange={(e) => setModel(e.target.value)} style={SELECT}>
              {(models.length ? models : [model].filter(Boolean)).map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
            <p style={{ margin: "8px 0 0", fontSize: "12px", color: "var(--havn-text-secondary)", lineHeight: 1.5 }}>
              {type === "test"
                ? <>Rows you write go in, and the rows you expect must come out. It runs before the model is built. The file has the tables and columns of the model, to fill in: <code>tests/unit/{model.split(".").pop() || "model"}.yml</code>. If it is there already, it is opened.</>
                : <>What the people who use the table can count on, checked with Check in the Run menu: <code>contracts/{model.split(".").pop() || "model"}.yml</code>. If it is there already, it is opened.</>}
            </p>
          </div>
        )}

        {!ABOUT_A_MODEL.includes(type) && <div style={{ marginBottom: "12px" }}>
          <label htmlFor="new-model-name" style={{ display: "block", marginBottom: "4px", fontSize: "12px", color: "var(--havn-text-secondary)" }}>Name</label>
          <input
            id="new-model-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={type === "model" || type === "python" ? "my_model" : type === "notebook" ? "my_notebook" : "my_ingest"}
            style={{ width: "100%", padding: "6px", background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "4px", boxSizing: "border-box" }}
            autoFocus
            aria-required="true"
            aria-invalid={error ? "true" : undefined}
            onKeyDown={(e) => { if (e.key === "Enter") handleCreate(); }}
          />
        </div>}

        {(type === "model" || type === "python") && (
          <>
            <div style={{ marginBottom: "12px" }}>
              <label htmlFor="new-model-schema" style={{ display: "block", marginBottom: "4px", fontSize: "12px", color: "var(--havn-text-secondary)" }}>Schema</label>
              <select id="new-model-schema" value={schema} onChange={(e) => setSchema(e.target.value)} style={{ width: "100%", padding: "6px", background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "4px" }}>
                <option value="bronze">bronze</option>
                <option value="silver">silver</option>
                <option value="gold">gold</option>
              </select>
            </div>
            <div style={{ marginBottom: "12px" }}>
              <label htmlFor="new-model-materialized" style={{ display: "block", marginBottom: "4px", fontSize: "12px", color: "var(--havn-text-secondary)" }}>Materialization</label>
              <select id="new-model-materialized" value={materialized} onChange={(e) => setMaterialized(e.target.value)} style={{ width: "100%", padding: "6px", background: "var(--havn-bg-secondary)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "4px" }}>
                {MATERIALIZATIONS[type].map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </div>
            {type === "python" && (
              <p style={{ margin: "0 0 12px", fontSize: "12px", color: "var(--havn-text-secondary)", lineHeight: 1.5 }}>
                Creates <code>transform/{schema}/{name.trim() || "my_model"}.py</code> with a <code>@model</code> function.
                Read other models with <code>ref("schema.name")</code> and return a relation or DataFrame.
              </p>
            )}
          </>
        )}

        {error && <div role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", marginBottom: "8px" }}>{error}</div>}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px" }}>
          <button onClick={onClose} style={styles.btn}>Cancel</button>
          <button onClick={handleCreate} disabled={creating} style={styles.btnPrimary}>
            {creating ? "Creating..." : "Create"}
          </button>
        </div>
      </div>
    </FocusTrap>
  );
}
