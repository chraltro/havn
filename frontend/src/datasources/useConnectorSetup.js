import { many } from "../plural";
import { useState } from "react";
import { api } from "../api";

/** State and actions of the connector setup wizard: configure, test, pick resources, create. */
export function useConnectorSetup({ showConfirm, addOutput, onDataChanged, setView, setHintTrigger, loadData, configured = [] }) {
  // Connector setup state
  const [selectedType, setSelectedType] = useState(null);
  const [step, setStep] = useState(1);
  const [configValues, setConfigValues] = useState({});
  const [connectionName, setConnectionName] = useState("");
  const [connTargetSchema, setConnTargetSchema] = useState("landing");
  const [schedule, setSchedule] = useState("");
  const [testResult, setTestResult] = useState(null);
  const [testing, setTesting] = useState(false);
  const [resources, setResources] = useState([]);
  const [selectedResources, setSelectedResources] = useState([]);
  const [discovering, setDiscovering] = useState(false);
  const [setting, setSetting] = useState(false);
  const [setupError, setSetupError] = useState(null);

  // Returns a human-readable message if step-1 required fields are empty,
  // else null. Gates both "Test connection" and "Skip test" so the wizard
  // can't advance to discovery/setup with a connector that can't connect.
  const validateStepOne = () => {
    const missing = [];
    if (!connectionName.trim()) missing.push("Connection Name");
    for (const p of selectedType?.params || []) {
      if (p.required && !String(configValues[p.name] || "").trim()) {
        missing.push(p.name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()));
      }
    }
    return missing.length ? `Fill in required field${missing.length > 1 ? "s" : ""}: ${missing.join(", ")}.` : null;
  };

  // --- Connector setup ---
  function startSetup(connector) {
    setSelectedType(connector);
    setStep(1);
    setTestResult(null);
    setResources([]);
    setSelectedResources([]);
    const defaults = {};
    for (const p of connector.params) {
      defaults[p.name] = p.default != null ? String(p.default) : "";
    }
    setConfigValues(defaults);
    const taken = new Set(configured.map((c) => c.name));
    let n = 1;
    while (taken.has(`${connector.name}_${n}`)) n += 1;
    setConnectionName(`${connector.name}_${n}`);
    setConnTargetSchema("landing");
    setSchedule(connector.default_schedule || "");
    setView("connector-setup");
  }

  async function doTest() {
    setTesting(true);
    setTestResult(null);
    try {
      const result = await api.testConnector(selectedType.name, configValues);
      setTestResult(result);
      if (result.success) {
        addOutput("info", `Connection test passed for ${selectedType.display_name}`);
        setStep(3);
        doDiscover();
      } else {
        addOutput("error", `Connection test failed: ${result.error}`);
      }
    } catch (e) {
      setTestResult({ success: false, error: e.message });
      addOutput("error", `Connection test error: ${e.message}`);
    } finally {
      setTesting(false);
    }
  }

  async function doDiscover() {
    setDiscovering(true);
    try {
      const res = await api.discoverConnector(selectedType.name, configValues);
      setResources(res);
      setSelectedResources(res.filter((r) => r.suggested !== false).map((r) => r.name));
      addOutput("info", `Discovered ${res.length} resources`);
    } catch (e) {
      addOutput("error", `Discovery failed: ${e.message}`);
    } finally {
      setDiscovering(false);
    }
  }

  async function doSetup() {
    setSetting(true);
    const send = (replace) => api.setupConnector(
      selectedType.name, connectionName, configValues,
      selectedResources.length > 0 ? selectedResources : null,
      connTargetSchema, schedule, replace,
    );
    try {
      let result;
      try {
        result = await send(false);
      } catch (e) {
        if (e.status !== 409) throw e;
        const msg = `There is already a connection named "${connectionName}". Replacing it writes its settings and its ingest script anew.`;
        if (!(await (showConfirm ? showConfirm("Replace connection", msg, "Replace", true) : confirm(msg)))) return;
        result = await send(true);
      }
      addOutput("info", `Connector "${result.connection_name}" set up: ${many(result.tables.length, "table")}, script: ${result.script_path}`);
      setHintTrigger("firstConnectorDone", true);
      onDataChanged?.();
      await loadData();
      setView("home");
    } catch (e) {
      addOutput("error", `Setup failed: ${e.message}`);
    } finally {
      setSetting(false);
    }
  }

  function toggleResource(name) {
    setSelectedResources((prev) =>
      prev.includes(name) ? prev.filter((r) => r !== name) : [...prev, name],
    );
  }

  return {
    selectedType, step, setStep, configValues, setConfigValues, connectionName, setConnectionName,
    connTargetSchema, setConnTargetSchema, schedule, setSchedule, testResult, setTestResult,
    testing, resources, selectedResources, setSelectedResources, discovering, setting, setupError,
    setSetupError, validateStepOne, startSetup, doTest, doDiscover, doSetup, toggleResource,
  };
}
