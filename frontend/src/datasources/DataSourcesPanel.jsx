import { many } from "../plural";
import { useState, useEffect } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { useMe } from "../AuthContext";
import { useSimpleViewEnabled } from "../shell/SimpleViewLink";
import { useHintTriggerFn } from "../HintSystem";
import { clickable } from "../a11y";
import LoadError, { loadErrorMessage } from "../LoadError";
import { st } from "./styles";
import { CDCSection } from "./CDCSection";
import { useConnectorSetup } from "./useConnectorSetup";
import { ConnectorSetupWizard } from "./ConnectorSetupWizard";
import { tableName } from "../csv";
import { FileImportForm, FilePreview } from "./FileImport";
import { describeCron } from "../orchestration/cron";
import { DatabaseImportForm } from "./DatabaseImportForm";
import { NoConnectors, ConnectorList, ActiveConnectors } from "./ConnectorList";
import { METHODS, MethodGrid } from "./MethodGrid";
import { Menu } from "../shell/Menu";

/** What a sync brought, a line for each table. */
export function syncedLines(name, { tables = [], duration_ms: ms }) {
  if (!tables.length) return [`Synced "${name}" (${ms}ms)`];
  const what = tables.map((t) => [
    `${t.table}: ${t.rows} ${t.rows === 1 ? "row" : "rows"}`,
    `${t.columns} ${t.columns === 1 ? "column" : "columns"}`,
    ...(t.rejected === undefined ? [] : [`${t.rejected} rejected`]),
  ].join(", "));
  return tables.length === 1 ? [`Synced "${name}", ${what[0]} (${ms}ms)`] : [`Synced "${name}" (${ms}ms)`, ...what.map((w) => `  ${w}`)];
}

/** Why a new column is masked, and what to do about it. */
export const heldLine = (h) =>
  `Held back: ${h.table}.${h.column} ${h.why}. Only administrators can read it. Decide who else may under Masking.`;

/**
 * Unified Data Sources panel — merges the old Import and Connectors panels
 * into a single flow. Users pick a method (file, database, connector) and
 * can optionally make it recurring at the end.
 */
export default function DataSourcesPanel({ addOutput, showConfirm, onDataChanged, tables = [] }) {
  const me = useMe();
  // As the server reads it (engine/no_python.py).
  const noPython = !!me && me.role !== "admin" && ["true", "1"].includes(String(me.attributes?.no_python ?? "").trim().toLowerCase());
  const simpleView = useSimpleViewEnabled(noPython);
  const [view, setView] = useState("home"); // "home", "file", "database", "connector-catalog", "connector-setup", "manage"
  const [configured, setConfigured] = useState([]);
  const [available, setAvailable] = useState([]);
  const [loading, setLoading] = useState(true);
  // available / configured / health -> message. A failed load must not look like a fresh install.
  const [loadErrors, setLoadErrors] = useState({});
  const setHintTrigger = useHintTriggerFn();

  // File import state
  const [filePath, setFilePath] = useState("");
  const [targetSchema, setTargetSchema] = useState("landing");
  const [targetTable, setTargetTable] = useState("");
  const [preview, setPreview] = useState(null);
  const [importing, setImporting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadedFile, setUploadedFile] = useState(null);
  // An Excel file's sheets, known once it has been looked into, and the one that is read.
  const [sheets, setSheets] = useState([]);
  const [sheet, setSheet] = useState("");
  // What went wrong last, told next to the button that was pressed.
  const [problem, setProblem] = useState(null);

  // Database connection state
  const [connType, setConnType] = useState("postgres");
  const [connParams, setConnParams] = useState({ host: "localhost", port: "5432", database: "", user: "", password: "" });
  const [connTables, setConnTables] = useState([]);
  const [connTested, setConnTested] = useState(false);
  const [sourceTable, setSourceTable] = useState("");

  const [syncing, setSyncing] = useState(null);
  const [health, setHealth] = useState({});
  const [successBanner, setSuccessBanner] = useState(null);

  const setup = useConnectorSetup({ showConfirm, addOutput, onDataChanged, setView, setHintTrigger, loadData, configured });
  const { selectedType, startSetup } = setup;

  useEffect(() => { loadData(); }, []);

  // Auto-dismiss success banner after 8 seconds. One that tells of masked columns waits to be read.
  useEffect(() => {
    if (!successBanner || successBanner.held?.length) return;
    const timer = setTimeout(() => setSuccessBanner(null), 8000);
    return () => clearTimeout(timer);
  }, [successBanner]);

  async function loadData() {
    setLoading(true);
    try {
      const [availR, confR, healthR] = await Promise.allSettled([
        api.listAvailableConnectors(),
        api.listConfiguredConnectors(),
        api.getConnectorHealth(),
      ]);
      const avail = availR.status === "fulfilled" ? availR.value : [];
      const conf = confR.status === "fulfilled" ? confR.value : [];
      const healthData = healthR.status === "fulfilled" ? healthR.value : [];
      const errors = {};
      for (const [key, r] of Object.entries({ available: availR, configured: confR, health: healthR })) {
        if (r.status === "rejected") errors[key] = loadErrorMessage(r.reason);
      }
      setLoadErrors(errors);
      setAvailable(avail);
      setConfigured(conf);
      // Index health by target
      const hMap = {};
      let hasStale = false;
      const sevenDaysAgo = Date.now() - 7 * 24 * 60 * 60 * 1000;
      for (const h of healthData) {
        hMap[h.target] = h;
        if (h.started_at && new Date(h.started_at).getTime() < sevenDaysAgo) {
          hasStale = true;
        }
      }
      setHealth(hMap);
      if (hasStale) setHintTrigger("connectorStale", true);
    } finally {
      setLoading(false);
    }
  }

  /** The connections again, without taking the page away while they are read. */
  async function refresh() {
    try { setConfigured(await api.listConfiguredConnectors()); } catch (e) { addOutput("error", e.message); }
  }

  function fail(message) {
    setProblem(message);
    addOutput("error", message);
  }

  /** An import into a table that exists replaces all of it, so that is asked first. */
  async function mayReplace(name) {
    const same = (a, b) => a.toLowerCase() === b.toLowerCase();
    if (!tables.some((t) => same(t.schema, targetSchema) && same(t.name, name))) return true;
    const msg = `${targetSchema}.${name} is already in the warehouse. Everything in it is replaced by what you import.`;
    return showConfirm ? showConfirm("Replace table", msg, "Replace", true) : confirm(msg);
  }

  // --- File import ---
  async function handleUpload(e) {
    const file = e.target.files[0];
    if (!file) return;
    setUploading(true);
    setProblem(null);
    setPreview(null);
    try {
      const result = await api.uploadFile(file);
      setUploadedFile(result);
      setPath(result.path);
      setTargetTable(tableName(file.name));
      addOutput("info", `Uploaded ${result.name} (${(result.size / 1024).toFixed(1)}KB)`);
      if (/\.xlsx$/i.test(file.name)) await doPreview("", result.path);
    } catch (e) {
      fail(`Upload failed: ${e.message}`);
    } finally {
      setUploading(false);
    }
  }

  function setPath(path) {
    setFilePath(path);
    setSheets([]);
    setSheet("");
  }

  async function doPreview(of = sheet, path = filePath) {
    setProblem(null);
    try {
      const data = await api.previewFile(path, targetSchema, targetTable, of || undefined);
      setPreview(data);
      if (data.sheets?.length && !of) {
        setSheets(data.sheets);
        setSheet(data.sheets[0]);
      }
      addOutput("info", `Preview: ${many(data.total_preview, "row")}, ${many(data.columns.length, "column")}`);
    } catch (e) {
      setPreview(null);
      fail(`Preview failed: ${e.message}`);
    }
  }

  async function doFileImport() {
    setProblem(null);
    const into = targetTable || tableName(filePath.split(/[\\/]/).pop());
    if (!(await mayReplace(into))) return;
    setImporting(true);
    try {
      const result = await api.importFile(filePath, targetSchema, into, sheet || undefined);
      if (result.status === "success") {
        addOutput("info", `Imported ${many(result.rows, "row")} into ${result.table} (${result.duration_ms}ms)`);
        for (const h of result.held || []) addOutput("warn", heldLine(h));
        setSuccessBanner({ rows: result.rows, table: result.table, held: result.held });
        onDataChanged?.();
        goHome();
      } else {
        fail(`Import failed: ${result.error}`);
      }
    } catch (e) {
      fail(`Import failed: ${e.message}`);
    }
    setImporting(false);
  }

  // --- Database import ---
  async function testConnection() {
    setProblem(null);
    const params = { ...connParams, port: parseInt(connParams.port) || 5432 };
    try {
      const result = await api.testConnection(connType, params);
      if (result.success) {
        setConnTested(true);
        setConnTables(result.tables || []);
        addOutput("info", `Connected! Found ${many(result.tables.length, "table")}.`);
      } else {
        fail(`Connection failed: ${result.error}`);
      }
    } catch (e) {
      fail(`Connection failed: ${e.message}`);
    }
  }

  async function doDbImport() {
    setProblem(null);
    if (!(await mayReplace(targetTable || sourceTable.split(".").pop()))) return;
    setImporting(true);
    try {
      const params = { ...connParams, port: parseInt(connParams.port) || 5432 };
      const result = await api.importFromConnection(connType, params, sourceTable, targetSchema, targetTable || undefined);
      if (result.status === "success") {
        addOutput("info", `Imported ${many(result.rows, "row")} into ${result.table} (${result.duration_ms}ms)`);
        for (const h of result.held || []) addOutput("warn", heldLine(h));
        setSuccessBanner({ rows: result.rows, table: result.table, held: result.held });
        onDataChanged?.();
        goHome();
      } else {
        fail(`Import failed: ${result.error}`);
      }
    } catch (e) {
      fail(`Import failed: ${e.message}`);
    }
    setImporting(false);
  }

  async function doSync(name) {
    setSyncing(name);
    addOutput("info", `Syncing connection "${name}"...`);
    try {
      const result = await api.syncConnector(name);
      if (result.status === "success") {
        for (const line of syncedLines(name, result)) addOutput("info", line);
        for (const h of result.held || []) addOutput("warn", heldLine(h));
        onDataChanged?.();
      } else {
        addOutput("error", `Sync failed for "${name}": ${result.error}`);
      }
    } catch (e) {
      addOutput("error", `Sync error: ${e.message}`);
    } finally {
      // The list says when each was synced, and whether that failed.
      await loadData();
      setSyncing(null);
    }
  }

  async function doRemove(name) {
    if (showConfirm && !(await showConfirm("Remove Connector", `Remove connector "${name}"? This deletes the ingest script and config.`, "Remove", true))) return;
    if (!showConfirm && !confirm(`Remove connector "${name}"? This deletes the ingest script and config.`)) return;
    try {
      await api.removeConnector(name);
      addOutput("info", `Removed connector "${name}"`);
      await loadData();
    } catch (e) {
      addOutput("error", `Remove failed: ${e.message}`);
    }
  }

  async function doRegenerate(name) {
    try {
      const result = await api.regenerateConnector(name);
      if (result.status === "success") {
        addOutput("info", `Regenerated script for "${name}": ${result.script_path}`);
      } else {
        addOutput("error", `Regenerate failed: ${result.error}`);
      }
    } catch (e) {
      addOutput("error", `Regenerate error: ${e.message}`);
    }
  }

  function goHome() {
    setView("home");
    setProblem(null);
    setPreview(null);
    setUploadedFile(null);
    setPath("");
    setTargetTable("");
    setConnTested(false);
    setSourceTable("");
  }

  if (loading) {
    return <div style={st.container}><div style={st.center}><Waiting label="Loading data sources" /></div></div>;
  }

  // --- Connector setup wizard ---
  if (view === "connector-setup" && selectedType) {
    return (
      <div style={st.container}>
        <div style={st.header}>
          <span style={st.title}>Set up {selectedType.display_name}</span>
          <button onClick={goHome} style={st.btnText}>Cancel</button>
        </div>
        <div style={st.content}>
          <ConnectorSetupWizard {...setup} />
        </div>
      </div>
    );
  }

  // --- Connector catalog ---
  if (view === "connector-catalog") {
    return (
      <div style={st.container}>
        <div style={st.header}>
          <span style={st.title}>Choose a Connector</span>
          <button onClick={goHome} style={st.btnText}>Back</button>
        </div>
        <div style={st.content}>
          {loadErrors.available !== undefined && (
            <LoadError what="connector types" error={loadErrors.available} onRetry={loadData} style={{ marginBottom: 12 }} />
          )}
          <div style={st.catalog}>
            {available.map((c) => (
              <div key={c.name} style={st.card} onClick={() => startSetup(c)} {...clickable(() => startSetup(c), `Set up ${c.display_name}`)} data-havn-lift>
                <div style={st.cardName}>{c.display_name}</div>
                <div style={st.cardDesc}>{c.description}</div>
                <div style={st.cardMeta}>
                  <span style={st.cardType}>{c.name}</span>
                  {c.default_schedule && <span style={st.cardSchedule} title={c.default_schedule}>Unless you choose otherwise: {describeCron(c.default_schedule)}</span>}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  // --- File import ---
  if (view === "file") {
    return (
      <div style={st.container}>
        <div style={st.header}>
          <span style={st.title}>Import file</span>
          <button onClick={goHome} style={st.btnText}>Back</button>
        </div>
        <div style={st.content}>
          <FileImportForm
            filePath={filePath} setFilePath={setPath} targetSchema={targetSchema}
            setTargetSchema={setTargetSchema} targetTable={targetTable}
            setTargetTable={setTargetTable} importing={importing} uploading={uploading}
            uploadedFile={uploadedFile} handleUpload={handleUpload} doPreview={doPreview}
            doFileImport={doFileImport} sheets={sheets} sheet={sheet}
            setSheet={(name) => { setSheet(name); doPreview(name); }}
          />
          {problem && <p role="alert" style={st.problem}>{problem}</p>}

          {preview && (
            <FilePreview preview={preview} />
          )}
        </div>
      </div>
    );
  }

  // --- Database import ---
  if (view === "database") {
    return (
      <div style={st.container}>
        <div style={st.header}>
          <span style={st.title}>Import from Database</span>
          <button onClick={goHome} style={st.btnText}>Back</button>
        </div>
        <div style={st.content}>
          <DatabaseImportForm
            targetSchema={targetSchema} setTargetSchema={setTargetSchema} targetTable={targetTable}
            setTargetTable={setTargetTable} importing={importing} connType={connType}
            setConnType={setConnType} connParams={connParams} setConnParams={setConnParams}
            connTables={connTables} connTested={connTested} setConnTested={setConnTested}
            sourceTable={sourceTable} setSourceTable={setSourceTable}
            testConnection={testConnection} doDbImport={doDbImport} available={available} startSetup={setup.startSetup}
          />
          {problem && <p role="alert" style={st.problem}>{problem}</p>}
        </div>
      </div>
    );
  }

  // --- Manage existing connectors ---
  if (view === "manage") {
    return (
      <div style={st.container}>
        <div style={st.header}>
          <span style={st.title}>Manage Connectors</span>
          <button onClick={goHome} style={st.btnText}>Back</button>
        </div>
        <div style={st.content}>
          {loadErrors.configured !== undefined ? (
            <LoadError what="connectors" error={loadErrors.configured} onRetry={loadData} />
          ) : configured.length === 0 ? (
            <NoConnectors goHome={goHome} />
          ) : (
            <ConnectorList
              configured={configured} available={available} syncing={syncing} health={health} doSync={doSync}
              doRemove={doRemove} doRegenerate={doRegenerate}
              onChanged={(name) => { addOutput("info", `Saved the connection "${name}".`); onDataChanged?.(); refresh(); }}
            />
          )}
          <CDCSection addOutput={addOutput} />
        </div>
      </div>
    );
  }

  // --- Home: choose method ---
  return (
    <div style={st.container}>
      <div style={st.header}>
        <span style={st.title}>Data Sources</span>
        {configured.length > 0 && (
          <div style={{ display: "flex", gap: 8 }}>
            <button onClick={() => setView("manage")} style={st.btn}>
              Manage ({configured.length})
            </button>
            {!noPython && <Menu className="havn-pop-primary" align="right" label="Add data" items={METHODS.map((m) => ({ label: m.label, about: m.desc, onPick: () => setView(m.to) }))} />}
          </div>
        )}
      </div>
      <div style={st.content}>
        {/* Success banner after import */}
        {successBanner && (
          <div style={st.successBanner} onClick={() => setSuccessBanner(null)} {...clickable(() => setSuccessBanner(null), "Dismiss import success message")}>
            Imported {many(successBanner.rows, "row")} into <strong>{successBanner.table}</strong>
            {successBanner.held?.map((h) => <div key={h.column}>{heldLine(h)}</div>)}
          </div>
        )}
        {(configured.length === 0 || noPython) && <MethodGrid setView={setView} noPython={noPython} simpleView={simpleView} />}
        {loadErrors.configured !== undefined && (
          <LoadError what="connectors" error={loadErrors.configured} onRetry={loadData} style={{ marginTop: 16 }} />
        )}
        {loadErrors.health !== undefined && loadErrors.configured === undefined && (
          <LoadError what="connector health" error={loadErrors.health} onRetry={loadData} style={{ marginTop: 16 }} />
        )}
        {configured.length > 0 && (
          <ActiveConnectors
            configured={configured} syncing={syncing} health={health} doSync={doSync}
          />
        )}
      </div>
    </div>
  );
}
