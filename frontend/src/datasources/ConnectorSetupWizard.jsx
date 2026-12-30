import React, { useEffect, useRef, useState } from "react";
import { FilePicker } from "./FilePicker";
import { ScheduleSays } from "./ScheduleSays";
import { ResourceColumns } from "./ResourceColumns";
import { st } from "./styles";

export const READS = { spreadsheet: ".xlsx,.csv", csv: ".csv,.parquet,.pq,.json,.jsonl,.ndjson" };

/** Steps of the connector setup wizard. Props are what useConnectorSetup returns. */
export function ConnectorSetupWizard({
  selectedType, step, setStep, configValues, setConfigValues, connectionName, setConnectionName,
  connTargetSchema, setConnTargetSchema, schedule, setSchedule, testResult, setTestResult, testing,
  resources, selectedResources, setSelectedResources, discovering, setting, setupError,
  setSetupError, validateStepOne, doTest, doDiscover, doSetup, toggleResource,
}) {
  // A file is read to show its columns. The other sources would be asked once more, and say so when it cannot be done.
  const isFile = selectedType.params.some((p) => p.param_type === "path");
  const canType = selectedType.params.some((p) => p.name === "types");
  const [shown, setShown] = useState(null);
  const open = shown ?? resources[0]?.name;
  const [find, setFind] = useState("");
  const words = find.trim().toLowerCase();
  // The ones most people want first, then the rest.
  const found = resources.filter((r) => !words || `${r.name} ${r.description || ""}`.toLowerCase().includes(words))
    .sort((a, b) => Number(b.suggested !== false) - Number(a.suggested !== false));
  // The answer is below the form, so the page goes to it.
  const answer = useRef(null);
  useEffect(() => { if (testResult) answer.current?.scrollIntoView?.({ block: "nearest" }); }, [testResult]);
  // Each step opens under the one before, so the last one is brought into the window.
  const last = useRef(null);
  useEffect(() => { if (step >= 4) last.current?.scrollIntoView?.({ block: "nearest" }); }, [step]);

  return (
    <div style={st.wizard}>
      <div style={st.steps}>
        {["Configure", "Test", "Select Resources", "Confirm"].map((label, i) => (
          <div key={i} style={{ ...st.step, ...(step >= i + 1 ? st.stepActive : {}) }}>
            <span style={{ ...st.stepNum, ...(step >= i + 1 ? st.stepNumActive : {}) }}>{i + 1}</span>
            <span style={st.stepLabel}>{label}</span>
          </div>
        ))}
      </div>

      {step >= 1 && (
        <div style={st.section}>
          <h3 style={st.sectionTitle}>Connection Parameters</h3>
          <div style={st.formGroup}>
            <label style={st.label}>Connection Name</label>
            <input value={connectionName} onChange={(e) => setConnectionName(e.target.value)} style={st.input} placeholder="my_connection" />
          </div>
          {selectedType.params.map((p) => (
            <div key={p.name} style={st.formGroup}>
              <label style={st.label}>
                {p.name.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
                {p.required && <span style={st.required}>*</span>}
                {p.secret && <span style={st.secretBadge}>secret</span>}
              </label>
              <input
                type={p.secret ? "password" : "text"}
                value={configValues[p.name] || ""}
                onChange={(e) => setConfigValues({ ...configValues, [p.name]: e.target.value })}
                style={st.input}
                aria-label={p.name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}
                aria-describedby={p.description ? `connector-${p.name}-hint` : undefined}
              />
              {p.description && <span id={`connector-${p.name}-hint`} style={st.hint}>{p.description}</span>}
              {p.param_type === "path" && (
                <FilePicker accept={READS[selectedType.name]} onPicked={(path) => setConfigValues((now) => ({ ...now, [p.name]: path }))} />
              )}
            </div>
          ))}
          <div style={st.formRow}>
            <div style={st.formGroup}>
              <label style={st.label}>Target Schema</label>
              <input value={connTargetSchema} onChange={(e) => setConnTargetSchema(e.target.value)} style={st.input} />
            </div>
            <div style={st.formGroup}>
              <label style={st.label}>Schedule (cron)</label>
              <input value={schedule} onChange={(e) => setSchedule(e.target.value)} style={st.input} placeholder={selectedType.default_schedule || "e.g. 0 6 * * *"} />
            </div>
          </div>
          {setupError && <div style={{ ...st.testError, marginBottom: "8px" }} role="alert">{setupError}</div>}
          <div style={st.actions}>
            <button onClick={() => { const err = validateStepOne(); if (err) { setSetupError(err); return; } setSetupError(null); setStep(2); doTest(); }} disabled={testing} style={st.btnPrimary}>
              {testing ? "Testing..." : "Test connection"}
            </button>
            <button onClick={() => { const err = validateStepOne(); if (err) { setSetupError(err); return; } setSetupError(null); setStep(3); doDiscover(); }} style={st.btn}>Skip test</button>
          </div>
        </div>
      )}

      {step >= 2 && testResult && (
        <div style={st.section} ref={answer} role={testResult.success ? "status" : "alert"}>
          <h3 style={st.sectionTitle}>Connection Test</h3>
          <div style={{
            ...st.testResult,
            borderColor: testResult.success ? "var(--havn-green)" : "var(--havn-red)",
            background: testResult.success ? "rgba(46, 160, 67, 0.08)" : "rgba(248, 81, 73, 0.08)",
          }}>
            <span style={{ color: testResult.success ? "var(--havn-green)" : "var(--havn-red)", fontWeight: 600 }}>
              {testResult.success ? "Connected successfully" : "Connection failed"}
            </span>
            {testResult.error && <div style={st.testError}>{testResult.error}</div>}
          </div>
          {!testResult.success && (
            <div style={st.actions}>
              <button onClick={() => { setStep(1); setTestResult(null); }} style={st.btn}>Back to configure</button>
            </div>
          )}
        </div>
      )}

      {step >= 3 && (
        <div style={st.section}>
          <h3 style={st.sectionTitle}>
            Resources to Sync
            {discovering && <span style={st.discovering}> (discovering...)</span>}
          </h3>
          {resources.length > 0 ? (
            <>
              {resources.length > 12 && (
                <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a table" aria-label="Find a table"
                       style={{ ...st.input, marginBottom: "8px" }} />
              )}
              <div style={{ ...st.resourceList, maxHeight: "50vh", overflowY: "auto" }}>
                {found.length === 0 && <div style={st.dimText}>No tables match</div>}
                {found.map((r) => (
                  <React.Fragment key={r.name}>
                    <div style={{ display: "flex", alignItems: "center" }}>
                      <label style={{ ...st.resourceItem, flex: 1 }}>
                        <input type="checkbox" checked={selectedResources.includes(r.name)} onChange={() => toggleResource(r.name)} style={st.checkbox} />
                        <span style={st.resourceName}>{r.name}</span>
                        {r.description && <span style={st.resourceDesc}>{r.description}</span>}
                      </label>
                      {isFile && (
                        <button type="button" style={st.btnSmall} aria-expanded={open === r.name} aria-label={`Columns of ${r.name}`} onClick={() => setShown(open === r.name ? "" : r.name)}>Columns</button>
                      )}
                    </div>
                    {isFile && open === r.name && (
                      <ResourceColumns type={selectedType.name} config={configValues} table={r.name}
                                       onTypes={canType ? (types) => setConfigValues((now) => ({ ...now, types })) : undefined} />
                    )}
                  </React.Fragment>
                ))}
              </div>
              <div style={st.resourceActions}>
                <button onClick={() => setSelectedResources([...new Set([...selectedResources, ...found.map((r) => r.name)])])} style={st.btnSmall}>Select all</button>
                <button onClick={() => setSelectedResources(selectedResources.filter((n) => !found.some((r) => r.name === n)))} style={st.btnSmall}>Select none</button>
                <span style={st.resourceCount}>{selectedResources.length}/{resources.length} selected</span>
              </div>
            </>
          ) : (
            !discovering && <div style={st.dimText}>No resources discovered (tables will be auto-detected)</div>
          )}
          <div style={st.actions}>
            <button onClick={() => setStep(4)} style={st.btnPrimary}>Continue</button>
          </div>
        </div>
      )}

      {step >= 4 && (
        <div ref={last} style={st.section}>
          <h3 style={st.sectionTitle}>Review & Confirm</h3>
          <div style={st.summary}>
            <div style={st.summaryRow}><span style={st.summaryLabel}>Connector</span><span>{selectedType.display_name}</span></div>
            <div style={st.summaryRow}><span style={st.summaryLabel}>Name</span><span style={st.mono}>{connectionName}</span></div>
            <div style={st.summaryRow}><span style={st.summaryLabel}>Schema</span><span style={st.mono}>{connTargetSchema}</span></div>
            <div style={st.summaryRow}><span style={st.summaryLabel}>Resources</span><span>{selectedResources.length || "auto-detect"}</span></div>
            <ScheduleSays schedule={schedule} schema={connTargetSchema} tables={selectedResources} />
          </div>
          <div style={st.actions}>
            <button onClick={doSetup} disabled={setting} style={st.btnPrimary}>
              {setting ? "Setting up..." : "Create connector"}
            </button>
            <button onClick={() => setStep(1)} style={st.btn}>Back</button>
          </div>
        </div>
      )}
    </div>
  );
}
