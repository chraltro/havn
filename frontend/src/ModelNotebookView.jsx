import React, { useState, useEffect, useCallback, useRef } from "react";
import Waiting from "./Waiting";
import "./editor/monacoSetup";
import MonacoEditor from "@monaco-editor/react";
import { useTypedText } from "./editor/useTypedText";
import { api } from "./api";
import { mayBuildHere } from "./sharedBuild";
import { useCan } from "./AuthContext";
import { styles } from "./shell/styles";
import { ensureSqlLanguageSupport } from "./editor/sqlLanguageSupport";

/**
 * Notebook-style view for a model, SQL or Python.
 * Cell 1: editable source (saved back to the .sql or .py file)
 * Cell 2: sample output (SELECT * FROM model LIMIT 50)
 * Sidebar: upstream/downstream lineage with column-level details
 */
export default function ModelNotebookView({ modelName, onClose, onSaved, showConfirm }) {
  const can = useCan();
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState(null);
  const [sql, setSql] = useState("");
  const [dirty, setDirty] = useState(false);
  const [sqlText, reportSql] = useTypedText(sql, modelName, (text) => { setSql(text); setDirty(true); });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [showLineage, setShowLineage] = useState(false);

  // SQL completion and hover come with the Editor chunk; fetch it if the
  // idle preload has not yet.
  useEffect(() => { ensureSqlLanguageSupport(); }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.getModelNotebookView(modelName);
      setData(result);
      setSql(result.sql_source);
      setDirty(false);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [modelName]);

  useEffect(() => { load(); }, [load]);

  const handleSave = async () => {
    if (!data) return false;
    setSaving(true);
    try {
      await api.saveFile(data.path, sql);
      setDirty(false);
      if (onSaved) onSaved();
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    } finally {
      setSaving(false);
    }
  };

  // Monaco keeps the Ctrl/Cmd+S command from its first mount, when nothing
  // was dirty yet, so the command reads the current save through this ref.
  const saveShortcutRef = useRef(null);
  saveShortcutRef.current = dirty && !saving ? handleSave : null;

  const handleRunTransform = async () => {
    setError(null);
    // Build what is on screen, as the editor's Run does: save first. After
    // the build only the sample data is refreshed, so the source is never
    // reloaded over something typed meanwhile.
    if (dirty && !(await handleSave())) return;
    if (!(await mayBuildHere())) return;
    try {
      await api.runTransform([modelName], false);
      setData(await api.getModelNotebookView(modelName));
    } catch (e) {
      setError(e.message);
    }
  };

  const handleClose = async () => {
    if (dirty) {
      const message = `Discard unsaved changes to ${data.path}?`;
      const ok = showConfirm
        ? await showConfirm("Unsaved changes", message, "Discard", true)
        : window.confirm(message);
      if (!ok) return;
    }
    onClose();
  };

  if (loading) return <div className="model-notebook loading"><Waiting label="Loading model" /></div>;
  if (error && !data) return <div className="model-notebook error">Error: {error}</div>;
  if (!data) return null;
  const isPython = data.language === "python";

  return (
    <div className="model-notebook">
      <div className="model-notebook-header">
        <div className="model-notebook-title">
          <span className="model-name">{data.model}</span>
          <span className="model-type">{data.materialized}</span>
          {isPython && <span className="model-type" title="Built by a Python function">python</span>}
          {dirty && <span className="model-dirty">modified</span>}
        </div>
        <div className="model-notebook-actions">
          <button onClick={() => setShowLineage(!showLineage)} style={styles.btn}>
            {showLineage ? "Hide" : "Show"} Lineage
          </button>
          {can("write") && <button onClick={handleSave} disabled={!dirty || saving} style={styles.btnPrimary}>
            {saving ? "Saving..." : "Save"}
          </button>}
          {can("execute") && <button onClick={handleRunTransform} style={styles.btn}>
            Run
          </button>}
          {onClose && (
            <button onClick={handleClose} style={styles.btn}>Close</button>
          )}
        </div>
      </div>

      {error && <div className="model-notebook-error">{error}</div>}

      <div className="model-notebook-body" style={{ display: "flex" }}>
        <div className="model-notebook-cells" style={{ flex: 1 }}>
          {/* Cell 1: the model's source */}
          <div className="notebook-cell">
            <div className="cell-header">
              <span className="cell-label">{isPython ? "Python" : "SQL"}</span>
              <span className="cell-path">{data.path}</span>
            </div>
            <div style={{ height: Math.max(200, (sql || "").split("\n").length * 19 + 20), border: "1px solid var(--havn-border, #333)", borderRadius: 4, overflow: "hidden" }}>
              <MonacoEditor
                language={isPython ? "python" : "sql"}
                value={sqlText}
                defaultValue={sql}
                onChange={reportSql}
                onMount={(editor, monaco) => {
                  editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
                    saveShortcutRef.current?.();
                  });
                }}
                theme="vs-dark"
                options={{
                  minimap: { enabled: false },
                  lineNumbers: "on",
                  lineNumbersMinChars: 3,
                  fontSize: 13,
                  lineHeight: 19,
                  scrollBeyondLastLine: false,
                  wordWrap: "on",
                  automaticLayout: true,
                  renderLineHighlight: "none",
                  folding: false,
                  glyphMargin: false,
                  padding: { top: 4, bottom: 4 },
                }}
              />
            </div>
          </div>

          {/* Cell 2: Sample Output */}
          <div className="notebook-cell">
            <div className="cell-header">
              <span className="cell-label">Output</span>
              <span className="cell-info">SELECT * FROM {data.model} LIMIT 50</span>
            </div>
            {data.sample_data ? (
              // One scroller for both axes, so the sticky header has something
              // to stick to; the header is a shadow, not a collapsed border,
              // which would stay behind with the first rows.
              <div className="cell-output" style={{ overflow: "auto", maxHeight: "400px" }}>
                <table className="sample-table" style={{ fontSize: "12px", borderCollapse: "collapse", width: "100%" }}>
                  <thead>
                    <tr>
                      {data.sample_data.columns.map((col) => (
                        <th key={col} style={{ padding: "4px 8px", boxShadow: "inset 0 -1px 0 var(--havn-border)", textAlign: "left", whiteSpace: "nowrap", position: "sticky", top: 0, zIndex: 1, background: "var(--havn-bg)" }}>
                          {col}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.sample_data.rows.map((row, i) => (
                      <tr key={i}>
                        {row.map((val, j) => (
                          <td key={j} title={val === null ? undefined : String(val)} style={{ padding: "3px 8px", borderBottom: "1px solid var(--havn-border-light)", maxWidth: "200px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {val === null ? <span style={{ color: "var(--havn-text-dim)" }}>null</span> : String(val)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="cell-output-empty" style={{ padding: "12px", color: "var(--havn-text-dim)" }}>
                No data. Run the model first.
              </div>
            )}
          </div>
        </div>

        {/* Lineage sidebar */}
        {showLineage && (
          <div className="model-lineage-sidebar" style={{ width: "250px", padding: "8px 12px", borderLeft: "1px solid var(--havn-border)", fontSize: "12px" }}>
            <h4 style={{ margin: "0 0 8px" }}>Upstream</h4>
            {data.upstream.length > 0 ? (
              <ul style={{ listStyle: "none", padding: 0, margin: "0 0 16px" }}>
                {data.upstream.map((u) => (
                  <li key={u} style={{ padding: "2px 0" }}>{u}</li>
                ))}
              </ul>
            ) : <p style={{ color: "var(--havn-text-dim)" }}>None</p>}

            <h4 style={{ margin: "0 0 8px" }}>Downstream</h4>
            {data.downstream.length > 0 ? (
              <ul style={{ listStyle: "none", padding: 0, margin: "0 0 16px" }}>
                {data.downstream.map((d) => (
                  <li key={d} style={{ padding: "2px 0" }}>{d}</li>
                ))}
              </ul>
            ) : <p style={{ color: "var(--havn-text-dim)" }}>None</p>}

            {data.lineage && Object.keys(data.lineage).length > 0 && (
              <>
                <h4 style={{ margin: "0 0 8px" }}>Column Lineage</h4>
                <ul style={{ listStyle: "none", padding: 0 }}>
                  {Object.entries(data.lineage).map(([col, sources]) => (
                    <li key={col} style={{ padding: "2px 0" }}>
                      <strong>{col}</strong>
                      {Array.isArray(sources) && sources.length > 0 && (
                        <span style={{ color: "var(--havn-text-secondary)" }}> ← {sources.map(s => typeof s === "string" ? s : `${s.table}.${s.column}`).join(", ")}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
