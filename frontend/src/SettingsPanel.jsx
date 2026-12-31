import { Suspense, useEffect, useRef, useState } from "react";
import LoadError from "./LoadError";
import Waiting from "./Waiting";
import { api } from "./api";
import { useTheme } from "./ThemeProvider";
import { chooseLanguage, LANGUAGES } from "./simple/language";
import { $locale, $t } from "./words";
import { COLOR_THEMES, FONT_THEMES, getColorThemeIds, getFontThemeIds } from "./themes";
import { useHintSettings } from "./HintSystem";
import BackupsSection from "./BackupsSection";
import StartsList from "./orchestration/StartsList";
import { settingsFor } from "./settingsSections";
import { sec } from "./settingsStyle";
import { together } from "./parts";
import WideTable from "./WideTable";
import { EmailAlerts, MailServer, NotStarted, Watcher } from "./AlertWays";
import { useCan, useSignInOn } from "./AuthContext";
import { NobodyIsTold, channelNames } from "./orchestration/JobFormFields";
import { clockText } from "./timeAgo";
import NotesPanel from "./notes/NotesPanel";
import LooksPanel from "./looks/LooksPanel";

/** One choice for both views. The page is loaded again, as its texts are read when it loads. */
function LanguageSection() {
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Language</h3>
      <p style={{ margin: "0 0 10px", fontSize: 12, color: "var(--havn-text-secondary)" }}>For you, on this device, here and in the simple view. SQL, commands and the names in your project stay as they are.</p>
      <div style={{ display: "flex", gap: 8 }}>
        {LANGUAGES.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            lang={id}
            aria-pressed={$locale() === id}
            style={{ ...sec.themeCard, flex: "none", width: "auto", padding: "8px 16px", color: "var(--havn-text)", background: "var(--havn-bg)", border: $locale() === id ? "2px solid var(--havn-accent)" : "1px solid var(--havn-border)" }}
            onClick={() => {
              chooseLanguage(id);
              if ($locale() !== id) window.location.reload();
            }}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

function ThemeSection() {
  const { colorThemeId, fontThemeId, setColorThemeId, setFontThemeId } = useTheme();

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Colors</h3>
      <p className="havn-setting-about">Choose a color palette. Combine with any font below.</p>
      <div style={sec.themeGrid}>
        {getColorThemeIds().map((id) => {
          const theme = COLOR_THEMES[id];
          const active = colorThemeId === id;
          return (
            <button
              aria-pressed={active}
              key={id}
              data-havn-theme-card=""
              onClick={() => setColorThemeId(id)}
              style={{
                ...sec.themeCard,
                border: active ? "2px solid var(--havn-accent)" : "1px solid var(--havn-border)",
                background: theme.vars["--havn-bg"],
                boxShadow: active ? `0 0 0 1px ${theme.vars["--havn-accent"]}40` : "none",
              }}
            >
              {/* Color bar preview — shows the palette at a glance */}
              <div style={{ display: "flex", gap: "2px", marginBottom: "10px", borderRadius: "3px", overflow: "hidden", height: "6px" }}>
                <span style={{ flex: 2, background: theme.vars["--havn-accent"] }} />
                <span style={{ flex: 1, background: theme.vars["--havn-green"] }} />
                <span style={{ flex: 1, background: theme.vars["--havn-purple"] }} />
                <span style={{ flex: 1, background: theme.vars["--havn-red"] }} />
              </div>
              {/* Simulated UI chrome — sidebar + content area */}
              <div style={{ display: "flex", gap: "3px", marginBottom: "10px", height: "28px", borderRadius: "3px", overflow: "hidden", border: `1px solid ${theme.vars["--havn-border"]}` }}>
                <div style={{ width: "30%", background: theme.vars["--havn-bg-secondary"], display: "flex", flexDirection: "column", gap: "2px", padding: "4px 3px" }}>
                  <span style={{ height: "2px", width: "70%", background: theme.vars["--havn-text-dim"], borderRadius: "1px" }} />
                  <span style={{ height: "2px", width: "85%", background: theme.vars["--havn-accent"], borderRadius: "1px" }} />
                  <span style={{ height: "2px", width: "55%", background: theme.vars["--havn-text-dim"], borderRadius: "1px" }} />
                </div>
                <div style={{ flex: 1, background: theme.vars["--havn-bg-tertiary"], display: "flex", flexDirection: "column", gap: "2px", padding: "4px 3px" }}>
                  <span style={{ height: "2px", width: "60%", background: theme.vars["--havn-text-secondary"], borderRadius: "1px" }} />
                  <span style={{ height: "2px", width: "40%", background: theme.vars["--havn-text-dim"], borderRadius: "1px" }} />
                </div>
              </div>
              <div style={{ color: theme.vars["--havn-text"], fontSize: "12px", fontWeight: 600, marginBottom: "2px" }}>{theme.name}</div>
              <div style={{ color: theme.vars["--havn-text-secondary"], fontSize: "10px", lineHeight: "1.3" }}>{$t(theme.description)}</div>
              {active && <div style={{ marginTop: "6px", fontSize: "9px", color: theme.vars["--havn-accent"], fontWeight: 700, letterSpacing: "0.5px", textTransform: "uppercase" }}>Active</div>}
            </button>
          );
        })}
      </div>

      <h3 style={{ ...sec.heading, marginTop: "24px" }}>Fonts</h3>
      <p className="havn-setting-about">Choose a font pairing. Works with any color theme above.</p>
      <div style={sec.fontGrid}>
        {getFontThemeIds().map((id) => {
          const font = FONT_THEMES[id];
          const active = fontThemeId === id;
          return (
            <button
              aria-pressed={active}
              key={id}
              onClick={() => setFontThemeId(id)}
              style={{
                ...sec.fontCard,
                border: active ? "2px solid var(--havn-accent)" : "1px solid var(--havn-border)",
                background: active ? "var(--havn-bg-secondary)" : "var(--havn-bg-tertiary)",
                boxShadow: active ? "0 0 0 1px color-mix(in srgb, var(--havn-accent) 25%, transparent)" : "none",
              }}
            >
              <div style={{ display: "flex", alignItems: "baseline", gap: "8px", marginBottom: "6px" }}>
                <div style={{ fontSize: "18px", fontWeight: 600, fontFamily: font.vars["--havn-font"], color: "var(--havn-text)", lineHeight: 1 }}>
                  Aa
                </div>
                <div style={{ fontSize: "12px", fontFamily: font.vars["--havn-font-mono"], color: "var(--havn-accent)", lineHeight: 1 }}>
                  0x1F {"{}"}
                </div>
              </div>
              <div style={{ fontSize: "11px", fontWeight: 600, color: "var(--havn-text)", marginBottom: "1px" }}>{font.name}</div>
              <div style={{ fontSize: "10px", color: "var(--havn-text-secondary)", lineHeight: "1.3" }}>{$t(font.description)}</div>
              {active && <div style={{ marginTop: "4px", fontSize: "9px", color: "var(--havn-accent)", fontWeight: 700, letterSpacing: "0.5px", textTransform: "uppercase" }}>Active</div>}
            </button>
          );
        })}
      </div>

      <h3 style={{ ...sec.heading, marginTop: "24px" }}>Dashboards and reports</h3>
      <LooksPanel locale={$locale()} />
    </div>
  );
}

function NotesSection() {
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>What havn should remember</h3>
      <NotesPanel locale={$locale()} />
    </div>
  );
}

function SchedulerSection() {
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Scheduler</h3>
      <p className="havn-setting-about">Everything that starts by itself in this project. The same list is under Build, Orchestration.</p>
      <StartsList />
    </div>
  );
}

function SecretsSection({ showConfirm }) {
  const [secrets, setSecrets] = useState([]);
  const [newKey, setNewKey] = useState("");
  const [newVal, setNewVal] = useState("");
  const [error, setError] = useState(null);

  useEffect(() => { loadSecrets(); }, []);

  async function loadSecrets() {
    try { setSecrets(await api.listSecrets()); } catch (e) { setError(e.message || "Failed to load secrets"); }
  }

  async function addSecret() {
    const key = newKey.trim();
    if (!key) return;
    // Setting a key that already exists replaces its value, and the old one
    // cannot be read back (values are never exposed), so ask first.
    if (secrets.some((s) => s.key === key)) {
      const msg = `A secret named "${key}" already exists. Replace its value? The current value cannot be recovered.`;
      if (showConfirm && !(await showConfirm("Overwrite Secret", msg, "Overwrite", true))) return;
      if (!showConfirm && !confirm(msg)) return;
    }
    setError(null);
    try {
      await api.setSecret(key, newVal);
      setNewKey("");
      setNewVal("");
      loadSecrets();
    } catch (e) { setError(e.message || "Failed to add secret"); }
  }

  async function removeSecret(key) {
    if (showConfirm && !(await showConfirm("Delete Secret", `Delete secret "${key}"?`, "Delete", true))) return;
    if (!showConfirm && !confirm(`Delete secret "${key}"?`)) return;
    setError(null);
    try { await api.deleteSecret(key); loadSecrets(); } catch (e) { setError(e.message || "Failed to delete secret"); }
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Secrets (.env)</h3>
      <p className="havn-setting-about">Secrets are stored in .env and referenced as {"${VAR}"} in project.yml. Values are never exposed.</p>
      {error && <p style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{error}</p>}
      {secrets.length > 0 && (
        <WideTable style={sec.table}>
          <thead>
            <tr>
              <th style={sec.th}>Key</th>
              <th style={sec.th}>Value</th>
              <th style={sec.th}>Last set</th>
              <th style={sec.th}></th>
            </tr>
          </thead>
          <tbody>
            {secrets.map((s) => (
              <tr key={s.key}>
                <td style={sec.td}><code style={sec.code}>{s.key}</code></td>
                <td style={sec.td}><span style={sec.masked}>{s.is_set === false ? "empty" : "set"}</span></td>
                <td style={{ ...sec.td, color: "var(--havn-text-secondary)" }}>{s.changed_at ? `${clockText(s.changed_at)} by ${s.changed_by}` : "in the file"}</td>
                <td style={{ ...sec.td, textAlign: "right" }}>
                  <button data-havn-danger="" onClick={() => removeSecret(s.key)} style={sec.delBtn}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
      <div className="havn-form-row" style={sec.addRow}>
        <input value={newKey} onChange={(e) => setNewKey(e.target.value)} placeholder="KEY" style={sec.input} aria-label="Secret key" />
        <input value={newVal} onChange={(e) => setNewVal(e.target.value)} placeholder="value" style={sec.input} type="password" aria-label="Secret value" />
        <button onClick={addSecret} style={sec.addBtn} aria-label="Add secret">Add</button>
      </div>
    </div>
  );
}

const WHAT_IS_SENT = [
  ["on_failure", "A job, a stream or a report fails"],
  ["on_assertion_failure", "A check stops a model"],
  ["on_success", "A run succeeds"],
];

/** One channel: its address, which is never shown again once it is saved. */
function AlertChannel({ channel, label, placeholder, saved, maySave, onSaved, onTold }) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(null);
  const key = channel === "slack" ? "slack_webhook_url" : "webhook_url";

  async function act(what, run, done) {
    setBusy(what);
    onTold(null);
    try {
      const result = await run();
      onTold({ success: true, message: done });
      if (what !== "test") { setUrl(""); onSaved(result); }
    } catch (e) {
      onTold({ success: false, message: e.message || "Request failed" });
    }
    setBusy(null);
  }

  return (
    <div style={{ flex: 1, minWidth: 280 }}>
      <label style={sec.label}>{label}</label>
      <div style={{ display: "flex", gap: 8 }}>
        <input
          style={{ ...sec.input, flex: 1 }} value={url} onChange={(e) => setUrl(e.target.value)} aria-label={label}
          placeholder={saved ? `Saved, at ${saved}. Type a new one to replace it` : placeholder}
        />
        {maySave && (
          <button style={sec.addBtn} disabled={!url.trim() || busy} onClick={() => act("save", () => api.saveAlertSettings({ [key]: url.trim() }), `${label} saved.`)}>
            {busy === "save" ? "Saving..." : "Save"}
          </button>
        )}
        <button
          style={sec.addBtn} disabled={!(url.trim() || saved) || busy}
          onClick={() => act("test", () => api.testAlert(channel, url.trim() ? { [key]: url.trim() } : {}), "Test alert sent successfully!")}
        >
          {busy === "test" ? "Testing..." : channel === "slack" ? "Test Slack" : "Test webhook"}
        </button>
        {maySave && saved && (
          <button style={sec.delBtn} disabled={!!busy} onClick={() => act("remove", () => api.saveAlertSettings({ [key]: "" }), `${label} removed.`)}>Remove</button>
        )}
      </div>
    </div>
  );
}

function AlertsSection() {
  const maySave = useCan()("manage_secrets");
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [settings, setSettings] = useState(null);
  const [testResult, setTestResult] = useState(null);

  useEffect(() => {
    loadHistory();
    api.getAlertSettings?.().then(setSettings).catch(() => {});
  }, []);

  const [historyError, setHistoryError] = useState(null);
  const loadHistory = async () => {
    setLoading(true);
    try {
      const data = await api.getAlertHistory(50);
      setHistory(data || []);
      setHistoryError(null);
    } catch (e) {
      setHistoryError(e.message || 'Request failed');
    }
    setLoading(false);
  };

  async function send(key, on) {
    setTestResult(null);
    try {
      setSettings(await api.saveAlertSettings({ [key]: on }));
    } catch (e) {
      setTestResult({ success: false, message: e.message || "Request failed" });
    }
  }

  const channel = { sec, maySave, onSaved: setSettings, onTold: setTestResult };
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Alerts</h3>
      {settings && (settings.told.length > 0
        ? <p className="havn-setting-about">When a run fails, a message goes to {channelNames(settings.told)}. A job can have its own choice, in its form.</p>
        : <div style={{ marginBottom: 12 }}><NobodyIsTold>{settings.on_failure
            ? "No channel. Failures are not sent to anybody."
            : "Failures are not sent to anybody: it is turned off below."}</NobodyIsTold></div>)}

      <div style={{ display: 'flex', gap: 16, marginBottom: 16, flexWrap: 'wrap' }}>
        <AlertChannel channel="slack" label="Slack webhook URL" placeholder="https://hooks.slack.com/services/..." saved={settings?.addresses?.slack} {...channel} />
        <AlertChannel channel="webhook" label="Generic webhook URL" placeholder="https://example.com/webhook" saved={settings?.addresses?.webhook} {...channel} />
      </div>
      {settings && <EmailAlerts settings={settings} {...channel} />}
      {!maySave && <p className="havn-setting-about">An administrator saves the addresses and what is sent.</p>}

      {settings && (
        <fieldset style={{ border: "none", padding: 0, margin: "0 0 12px", display: "flex", gap: 16, flexWrap: "wrap" }}>
          <legend style={{ ...sec.label, padding: 0 }}>Send when</legend>
          {WHAT_IS_SENT.map(([key, text]) => (
            <label key={key} style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
              <input type="checkbox" checked={!!settings[key]} disabled={!maySave} onChange={(e) => send(key, e.target.checked)} />
              {text}
            </label>
          ))}
        </fieldset>
      )}
      {settings && <NotStarted settings={settings} {...channel} />}
      {settings?.mail && <MailServer settings={settings} {...channel} />}
      {settings && <Watcher settings={settings} {...channel} />}

      {testResult && (
        <div role={testResult.success ? "status" : "alert"} style={{
          padding: '8px 12px', borderRadius: 'var(--havn-radius)', marginBottom: 12, fontSize: 13, fontWeight: 500,
          background: testResult.success ? 'color-mix(in srgb, var(--havn-green) 12%, var(--havn-bg-secondary))' : 'color-mix(in srgb, var(--havn-red) 12%, var(--havn-bg-secondary))',
          color: testResult.success ? 'var(--havn-green)' : 'var(--havn-red)',
          border: `1px solid ${testResult.success ? 'var(--havn-green-border)' : 'var(--havn-border-light)'}`
        }}>{testResult.message}</div>
      )}

      <h4 style={{ ...sec.heading, fontSize: 14, marginTop: 16 }}>Alert History</h4>
      {loading ? <p style={{ color: 'var(--havn-text-secondary)' }}><Waiting label="Loading the alert history" /></p> : historyError ? <LoadError what="the alert history" error={historyError} onRetry={loadHistory} /> : history.length === 0 ? (
        <p style={{ color: 'var(--havn-text-secondary)' }}>No alerts sent yet.</p>
      ) : (
        <WideTable style={sec.table}>
          <thead>
            <tr>
              <th style={sec.th}>Type</th>
              <th style={sec.th}>Channel</th>
              <th style={sec.th}>Target</th>
              <th style={sec.th}>Message</th>
              <th style={sec.th}>Status</th>
              <th style={sec.th}>Sent At</th>
            </tr>
          </thead>
          <tbody>
            {history.map((a, i) => (
              <tr key={i}>
                <td style={sec.td}>{a.type || a.alert_type || '–'}</td>
                <td style={sec.td}>{a.channel || '–'}</td>
                <td style={sec.td} title={a.target || a.webhook_url || ''}>{(a.target || a.webhook_url || '–').slice(0, 30)}</td>
                <td style={sec.td} title={a.message || ''}>{(a.message || '–').slice(0, 50)}</td>
                <td style={sec.td}>
                  <span style={{
                    padding: '2px 8px', borderRadius: 'var(--havn-radius)', fontSize: 11, fontWeight: 500,
                    background: a.status === 'sent' || a.status === 'success' ? 'color-mix(in srgb, var(--havn-green) 15%, transparent)' : 'color-mix(in srgb, var(--havn-red) 15%, transparent)',
                    color: a.status === 'sent' || a.status === 'success' ? 'var(--havn-green)' : 'var(--havn-red)'
                  }}>{a.status || '–'}</span>
                </td>
                <td style={sec.td}>{clockText(a.sent_at || a.created_at) || '–'}</td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
    </div>
  );
}

const DEFAULT_SQLFLUFF = `[sqlfluff]
dialect = duckdb
max_line_length = 120

[sqlfluff:rules:capitalisation.keywords]
capitalisation_policy = upper

[sqlfluff:rules:capitalisation.identifiers]
capitalisation_policy = lower

[sqlfluff:rules:capitalisation.functions]
capitalisation_policy = upper
`;

function LintConfigSection({ showConfirm }) {
  const [content, setContent] = useState("");
  const [exists, setExists] = useState(false);
  const [saved, setSaved] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => { loadConfig(); }, []);

  async function loadConfig() {
    try {
      const data = await api.getLintConfig();
      setExists(data.exists);
      setContent(data.exists ? data.content : DEFAULT_SQLFLUFF);
    } catch (e) { setError(e.message || "Failed to load config"); }
    setLoading(false);
  }

  async function save() {
    setError(null);
    try {
      await api.saveLintConfig(content);
      setExists(true);
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (e) { setError(e.message || "Failed to save config"); }
  }

  async function remove() {
    if (showConfirm && !(await showConfirm("Reset Lint Config", "Delete .sqlfluff and revert to default lint settings?", "Delete", true))) return;
    if (!showConfirm && !confirm("Delete .sqlfluff and revert to default lint settings?")) return;
    setError(null);
    try {
      await api.deleteLintConfig();
      setExists(false);
      setContent(DEFAULT_SQLFLUFF);
    } catch (e) { setError(e.message || "Failed to delete config"); }
  }

  if (loading) return null;

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>SQLFluff Config</h3>
      {error && <p style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{error}</p>}
      <p className="havn-setting-about">
        {exists
          ? <>Editing <code style={sec.code}>.sqlfluff</code> in your project root. The linter uses this file.</>
          : <>No <code style={sec.code}>.sqlfluff</code> file found. Save to create one with custom lint rules.</>}
      </p>
      <textarea
        value={content}
        onChange={(e) => { setContent(e.target.value); setSaved(false); }}
        style={sec.configTextarea}
        rows={14}
        spellCheck={false}
        aria-label="SQLFluff configuration"
      />
      <div style={{ ...sec.addRow, marginTop: "8px" }}>
        <button onClick={save} style={sec.addBtn}>{saved ? "Saved" : "Save"}</button>
        {exists && (
          <button onClick={remove} style={sec.delBtn}>Delete .sqlfluff</button>
        )}
      </div>
    </div>
  );
}

function HintsSection() {
  const { resetHints, totalHints, dismissedCount, tips, setTips } = useHintSettings();
  const [justReset, setJustReset] = useState(false);

  function handleReset() {
    resetHints();
    setJustReset(true);
    setTimeout(() => setJustReset(false), 2000);
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Tips</h3>
      <p className="havn-setting-about">
        A line at the foot of the page now and then, about what you are doing. {dismissedCount} of {totalHints} dismissed.
      </p>
      <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, color: "var(--havn-text)", marginBottom: 10 }}>
        <input type="checkbox" checked={tips} onChange={(e) => setTips(e.target.checked)} style={{ accentColor: "var(--havn-accent)" }} />
        Show tips
      </label>
      <button onClick={handleReset} style={sec.addBtn}>
        {justReset ? "Done" : "Show all tips again"}
      </button>
    </div>
  );
}

function GuideSection({ onShowGuide }) {
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Onboarding Tour</h3>
      <p className="havn-setting-about">Watch the introduction that explains the platform and its key concepts.</p>
      <button onClick={onShowGuide} style={sec.addBtn}>Show introduction</button>
    </div>
  );
}

function ResourcesSection() {
  const [memLimit, setMemLimit] = useState("");
  const [threads, setThreads] = useState("");
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getDatabaseConfig()
      .then((data) => {
        setMemLimit(data.memory_limit || "");
        setThreads(data.threads != null ? String(data.threads) : "");
      })
      .catch((e) => setError(e.message || "Failed to load resource settings"));
  }, []);

  const save = () => {
    setError(null);
    // The backend treats null as "leave unchanged", so a cleared field must be
    // sent as "" / 0 to actually remove the limit from project.yml.
    const parsedThreads = parseInt(threads, 10);
    api.updateDatabaseConfig({
      memory_limit: memLimit.trim(),
      threads: Number.isFinite(parsedThreads) && parsedThreads > 0 ? parsedThreads : 0,
    })
      .then(() => {
        setSaved(true);
        setTimeout(() => setSaved(false), 2000);
      })
      .catch((e) => setError(e.message || "Failed to save resource settings"));
  };

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Resources</h3>
      <p className="havn-setting-about">
        Limit how much memory and CPU DuckDB can use. Useful for shared machines or large pipelines.
        Accepts absolute values (<span style={sec.code}>4GB</span>, <span style={sec.code}>512MB</span>) or a
        percentage of system RAM (<span style={sec.code}>75%</span>).
      </p>
      <div style={{ display: "flex", gap: "12px", alignItems: "flex-end", flexWrap: "wrap" }}>
        <div>
          <label htmlFor="settings-mem-limit" style={sec.label}>Memory limit</label>
          <input
            id="settings-mem-limit"
            style={{ ...sec.input, width: "140px" }}
            value={memLimit}
            onChange={(e) => setMemLimit(e.target.value)}
            placeholder="e.g. 75% or 4GB"
          />
        </div>
        <div>
          <label htmlFor="settings-threads" style={sec.label}>Max threads</label>
          <input
            id="settings-threads"
            style={{ ...sec.input, width: "80px" }}
            type="number"
            min="1"
            value={threads}
            onChange={(e) => setThreads(e.target.value)}
            placeholder="auto"
          />
        </div>
        <button onClick={save} style={sec.addBtn}>
          {saved ? "Saved" : "Save"}
        </button>
      </div>
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "8px 0 0" }}>{error}</p>}
    </div>
  );
}

function CurrencySection() {
  const [code, setCode] = useState("");
  const [used, setUsed] = useState(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(null);
  const take = (c) => {
    setCode(c.set || "");
    setUsed(c.used);
  };

  useEffect(() => {
    api.getCurrency().then(take).catch((e) => setError(e.message || "Could not load the currency"));
  }, []);

  const save = () => {
    setError(null);
    api.updateCurrency(code)
      .then((c) => {
        take(c);
        setSaved(true);
        setTimeout(() => setSaved(false), 2000);
      })
      .catch((e) => setError(e.message || "Could not save the currency"));
  };

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Currency</h3>
      <p className="havn-setting-about">
        Used for numbers shown as currency on dashboards, in reports and on the big screen, where the widget names no other.
        {" "}{used ? `Now ${used}${code ? "" : ", from the accounts"}.` : "The accounts do not say which, so amounts are shown without one."}
      </p>
      <div style={{ display: "flex", gap: "12px", alignItems: "flex-end" }}>
        <div>
          <label htmlFor="settings-currency" style={sec.label}>Currency code</label>
          <input
            id="settings-currency"
            style={{ ...sec.input, width: "80px" }}
            value={code}
            maxLength={3}
            placeholder={used || "NOK"}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
          />
        </div>
        <button onClick={save} style={sec.addBtn} disabled={code.length > 0 && code.length < 3}>
          {saved ? "Saved" : "Save"}
        </button>
      </div>
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "8px 0 0" }}>{error}</p>}
    </div>
  );
}

const EFFORTS = { low: "Low, fastest", medium: "Medium", high: "High", xhigh: "Very high", max: "Maximum, slowest" };

function ModelSection() {
  const [now, setNow] = useState(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getModel().then(setNow).catch((e) => setError(e.message || "Could not load the language model"));
  }, []);

  const choose = (change) => {
    const { model, effort } = { ...now, ...change };
    setError(null);
    api.updateModel({ model, effort })
      .then((kept) => {
        setNow(kept);
        setSaved(true);
        setTimeout(() => setSaved(false), 2000);
      })
      .catch((e) => setError(e.message || "Could not save the language model"));
  };

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Language model</h3>
      <p className="havn-setting-about">Works out the answers in the simple view. More thinking makes every answer slower and uses more. The next question uses what you choose here.</p>
      {now && (
        <div style={sec.fields}>
          <label>
            <span style={sec.label}>Model</span>
            {now.models.length ? (
              <select style={sec.roleSelect} value={now.model} onChange={(e) => choose({ model: e.target.value })}>
                {now.models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select>
            ) : (
              <input style={sec.roleSelect} defaultValue={now.model} onBlur={(e) => e.target.value && e.target.value !== now.model && choose({ model: e.target.value.trim() })} />
            )}
          </label>
          <label>
            <span style={sec.label}>Thinking</span>
            <select style={sec.roleSelect} value={now.effort} onChange={(e) => choose({ effort: e.target.value })}>
              {now.efforts.map((id) => <option key={id} value={id}>{$t(EFFORTS[id])}</option>)}
            </select>
          </label>
          <span role="status" style={sec.said}>{saved && "Saved"}</span>
        </div>
      )}
      {error && <p role="alert" style={sec.warn}>{error}</p>}
    </div>
  );
}

const PARTS = {
  secrets: ({ showConfirm }) => <SecretsSection showConfirm={showConfirm} />,
  alerts: () => <AlertsSection />,
  scheduler: () => <SchedulerSection />,
  backups: ({ showConfirm }) => <BackupsSection sec={sec} showConfirm={showConfirm} />,
  lint: ({ showConfirm }) => <LintConfigSection showConfirm={showConfirm} />,
  resources: () => <ResourcesSection />,
  model: () => <ModelSection />,
  notes: () => <NotesSection />,
  currency: () => <CurrencySection />,
  language: () => <LanguageSection />,
  look: () => <ThemeSection />,
  tips: ({ onShowGuide }) => <>{onShowGuide && <GuideSection onShowGuide={onShowGuide} />}<HintsSection /></>,
};

/** A section by its name in settingsSections.js: one of these, or one a part brings. */
function Section({ id, ...given }) {
  const Brought = together.settings?.[id];
  if (!Brought) return PARTS[id](given);
  return <Suspense fallback={<Waiting label="Loading" lines={3} />}><Brought sec={sec} {...given} /></Suspense>;
}

/** The titles of all sections. A press opens one under its title, and only the open ones are loaded. */
export default function SettingsPanel({ onShowGuide, showConfirm }) {
  const can = useCan();
  const signInOn = useSignInOn();
  const shown = settingsFor({ can, signInOn });
  const page = useRef(null);
  const [open, setOpen] = useState([]);
  const [sought, setSought] = useState(null);

  // From the search box, and from the name in the top bar.
  useEffect(() => {
    const go = (e) => {
      if (e.detail?.tab !== "Settings") return;
      setOpen((ids) => [...new Set([...ids, e.detail.subTab])]);
      setSought({ id: e.detail.subTab });
    };
    window.addEventListener("havn-subtab", go);
    return () => window.removeEventListener("havn-subtab", go);
  }, []);
  useEffect(() => {
    const title = sought && page.current?.querySelector(`[data-section="${sought.id}"] button`);
    title?.scrollIntoView?.({ block: "start" });
    title?.focus({ preventScroll: true });
  }, [sought]);

  const turn = (id) => setOpen((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]));
  const groups = [...new Set(shown.map((s) => s.group))];
  return (
    <div className="havn-page" style={sec.page} ref={page}>
      {groups.map((group) => (
        <section key={group} aria-label={group} style={sec.group}>
          <div style={sec.groupLabel}>{group}</div>
          {shown.filter((s) => s.group === group).map((s) => {
            const on = open.includes(s.id);
            return (
              <div key={s.id} className="havn-setting" data-section={s.id} data-several={s.several}>
                <h2 style={sec.title}>
                  <button type="button" className="havn-setting-title" aria-expanded={on} onClick={() => turn(s.id)}>
                    {s.name}
                    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>
                  </button>
                </h2>
                {on && <div className="havn-setting-body"><Section id={s.id} showConfirm={showConfirm} onShowGuide={onShowGuide} /></div>}
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}
