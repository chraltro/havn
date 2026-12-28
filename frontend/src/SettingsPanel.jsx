import React, { useState, useEffect } from "react";
import LoadError from "./LoadError";
import Waiting from "./Waiting";
import { api } from "./api";
import { useTheme } from "./ThemeProvider";
import { COLOR_THEMES, FONT_THEMES, getColorThemeIds, getFontThemeIds } from "./themes";
import { useHintSettings } from "./HintSystem";
import WideTable from "./WideTable";
import { useCan, useMe } from "./AuthContext";
import { accountProblem } from "./LoginPage";

function ThemeSection() {
  const { colorThemeId, fontThemeId, setColorThemeId, setFontThemeId } = useTheme();

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Colors</h3>
      <p style={sec.desc}>Choose a color palette. Combine with any font below.</p>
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
              <div style={{ color: theme.vars["--havn-text-secondary"], fontSize: "10px", lineHeight: "1.3" }}>{theme.description}</div>
              {active && <div style={{ marginTop: "6px", fontSize: "9px", color: theme.vars["--havn-accent"], fontWeight: 700, letterSpacing: "0.5px", textTransform: "uppercase" }}>Active</div>}
            </button>
          );
        })}
      </div>

      <h3 style={{ ...sec.heading, marginTop: "24px" }}>Fonts</h3>
      <p style={sec.desc}>Choose a font pairing. Works with any color theme above.</p>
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
              <div style={{ fontSize: "10px", color: "var(--havn-text-secondary)", lineHeight: "1.3" }}>{font.description}</div>
              {active && <div style={{ marginTop: "4px", fontSize: "9px", color: "var(--havn-accent)", fontWeight: 700, letterSpacing: "0.5px", textTransform: "uppercase" }}>Active</div>}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function SchedulerSection() {
  const [streams, setStreams] = useState([]);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const sched = await api.getScheduler();
      const scheduled = sched.scheduled_streams || [];
      // Asked for per stream, so one that runs often does not push the others out.
      const hist = await Promise.all(scheduled.map(s => api.getSchedulerHistory(s.name)));
      setStreams(scheduled);
      setHistory(hist.flatMap(h => h.history || []));
    } catch (e) {
      setError(e.message || 'Failed to load scheduler data');
    }
    setLoading(false);
  };

  const formatCron = (cron) => {
    if (!cron) return '–';
    const parts = cron.split(' ');
    if (parts.length !== 5) return cron;
    const [min, hour, dom, mon, dow] = parts;
    if (!/^\d+$/.test(min) || !/^\d+$/.test(hour)) return cron;
    if (dom === '*' && mon === '*' && dow === '*') return `Daily at ${hour.padStart(2,'0')}:${min.padStart(2,'0')}`;
    if (dom === '*' && mon === '*') return `${cron} (weekly)`;
    return cron;
  };

  const getLastRun = (streamName) => {
    // Newest first. A job can have the stream's name, and a missed or skipped run never started.
    const last = history.find(h => h.kind === 'stream' && h.name === streamName && h.started_at);
    if (!last) return { status: '–', time: '–' };
    return { status: last.status, time: new Date(last.started_at).toLocaleString() };
  };

  const handleRunNow = async (streamName) => {
    setRunning(streamName);
    setError(null);
    try {
      await api.runStream(streamName);
      await loadData();
    } catch (e) {
      setError(`Failed to run stream "${streamName}": ${e.message || e}`);
    }
    setRunning(null);
  };

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Scheduler</h3>
      <p style={sec.desc}>Configured pipeline schedules and their status.</p>
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{error}</p>}
      {loading ? <p style={{ color: 'var(--havn-text-secondary)' }}><Waiting /></p> : streams.length === 0 && error ? null : streams.length === 0 ? (
        <p style={{ color: 'var(--havn-text-secondary)' }}>No streams with a schedule in project.yml</p>
      ) : (
        <WideTable style={sec.table}>
          <thead>
            <tr>
              <th style={sec.th}>Stream</th>
              <th style={sec.th}>Description</th>
              <th style={sec.th}>Schedule</th>
              <th style={sec.th}>Last Scheduled Run</th>
              <th style={sec.th}>Status</th>
              <th style={sec.th}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {streams.map(s => {
              const last = getLastRun(s.name);
              return (
                <tr key={s.name}>
                  <td style={sec.td}>{s.name}</td>
                  <td style={sec.td}>{s.description || '–'}</td>
                  <td style={sec.td}><code style={sec.code}>{formatCron(s.schedule)}</code></td>
                  <td style={sec.td}>{last.time}</td>
                  <td style={sec.td}>
                    <span style={{
                      padding: '2px 8px', borderRadius: 'var(--havn-radius)', fontSize: 11, fontWeight: 500,
                      background: last.status === 'success' ? 'color-mix(in srgb, var(--havn-green) 15%, transparent)' : last.status === 'failed' ? 'color-mix(in srgb, var(--havn-red) 15%, transparent)' : 'var(--havn-btn-bg)',
                      color: last.status === 'success' ? 'var(--havn-green)' : last.status === 'failed' ? 'var(--havn-red)' : 'var(--havn-text-secondary)'
                    }}>{last.status}</span>
                  </td>
                  <td style={sec.td}>
                    <button
                      onClick={() => handleRunNow(s.name)}
                      disabled={running === s.name}
                      style={{ ...sec.addBtn, background: "var(--havn-green)", opacity: running === s.name ? 0.5 : 1 }}
                    >{running === s.name ? 'Running...' : 'Run now'}</button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </WideTable>
      )}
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
      <p style={sec.desc}>Secrets are stored in .env and referenced as {"${VAR}"} in project.yml. Values are never exposed.</p>
      {error && <p style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{error}</p>}
      {secrets.length > 0 && (
        <WideTable style={sec.table}>
          <thead>
            <tr>
              <th style={sec.th}>Key</th>
              <th style={sec.th}>Value</th>
              <th style={sec.th}></th>
            </tr>
          </thead>
          <tbody>
            {secrets.map((s) => (
              <tr key={s.key}>
                <td style={sec.td}><code style={sec.code}>{s.key}</code></td>
                <td style={sec.td}><span style={sec.masked}>{s.masked_value}</span></td>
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

function attrToText(v) { return typeof v === "string" ? v : JSON.stringify(v); }
function textToAttr(v) {
  const s = v.trim();
  if (s.startsWith("[") || s.startsWith("{")) { try { return JSON.parse(s); } catch { /* keep as text */ } }
  return v;
}

// Key/value attributes per user. Row policies read them with havn_attr('key').
function AttributesEditor({ user, onSaved }) {
  const [rows, setRows] = useState(() => Object.entries(user.attributes || {}).map(([k, v]) => [k, attrToText(v)]));
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const setRow = (i, idx, val) => setRows((r) => r.map((x, j) => (j === i ? x.map((c, k) => (k === idx ? val : c)) : x)));

  async function save() {
    setError(null);
    const attrs = {};
    for (const [k, v] of rows) {
      if (!k.trim()) continue;
      attrs[k.trim()] = textToAttr(v);
    }
    setSaving(true);
    try { await api.setUserAttributes(user.username, attrs); onSaved(); }
    catch (e) { setError(e.message || "Failed to save attributes"); }
    finally { setSaving(false); }
  }

  return (
    <div style={{ padding: "8px 4px" }}>
      <div style={{ fontSize: 11, color: "var(--havn-text-secondary)", marginBottom: 8 }}>
        Attributes of <strong>{user.username}</strong>, read by row policies as <code style={sec.code}>havn_attr('key')</code>.
        A list such as <code style={sec.code}>["north","west"]</code> works with <code style={sec.code}>havn_attr_list('key')</code>.
      </div>
      {error && <p style={{ color: "var(--havn-red)", fontSize: 12, margin: "4px 0" }}>{error}</p>}
      {rows.map(([k, v], i) => (
        <div key={i} style={{ ...sec.addRow, marginBottom: 6 }}>
          <input value={k} onChange={(e) => setRow(i, 0, e.target.value)} placeholder="key" style={sec.input} aria-label="Attribute key" />
          <input value={v} onChange={(e) => setRow(i, 1, e.target.value)} placeholder="value" style={sec.input} aria-label="Attribute value" />
          <button onClick={() => setRows((r) => r.filter((_, j) => j !== i))} style={sec.delBtn} aria-label="Remove attribute">Remove</button>
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
        <button onClick={() => setRows((r) => [...r, ["", ""]])} style={sec.delBtn} aria-label="Add attribute">+ Attribute</button>
        <button onClick={save} disabled={saving} style={sec.addBtn} aria-label="Save attributes">{saving ? "Saving..." : "Save attributes"}</button>
      </div>
    </div>
  );
}

function UsersSection({ showConfirm }) {
  const [users, setUsers] = useState([]);
  const [newUser, setNewUser] = useState("");
  const [newPass, setNewPass] = useState("");
  const [newRole, setNewRole] = useState("viewer");
  const [error, setError] = useState(null);
  const [editingAttrs, setEditingAttrs] = useState(null);
  const [addError, setAddError] = useState(null);
  const me = useMe()?.username;
  const admins = users.filter((u) => u.role === "admin").length;
  const last = (u) => u.role === "admin" && admins === 1;
  const LAST = "The only administrator. Make somebody else one first.";

  useEffect(() => { loadUsers(); }, []);

  async function loadUsers() {
    try { setUsers(await api.listUsers()); } catch (e) { setError(e.message || "Failed to load users"); }
  }

  async function addUser() {
    if (!newUser.trim() || !newPass) {
      setAddError("Fill in a username and a password.");
      return;
    }
    setAddError(null);
    try {
      await api.createUser(newUser.trim(), newPass, newRole);
      setNewUser("");
      setNewPass("");
      loadUsers();
    } catch (e) { setAddError(accountProblem(e.message || "Failed to create user")); }
  }

  async function removeUser(username) {
    if (showConfirm && !(await showConfirm("Delete User", `Delete user "${username}"?`, "Delete", true))) return;
    if (!showConfirm && !confirm(`Delete user "${username}"?`)) return;
    setError(null);
    try { await api.deleteUser(username); loadUsers(); } catch (e) { setError(e.message || "Failed to delete user"); }
  }

  async function changeRole(username, role) {
    if (username === me) {
      const said = `You will be ${role === "editor" ? "an editor" : "a viewer"} and lose access to users and secrets. Only another administrator can change it back.`;
      if (!(showConfirm ? await showConfirm("Change your own role", said, "Change role", true) : confirm(said))) return;
    }
    setError(null);
    try { await api.updateUser(username, { role }); loadUsers(); } catch (e) { setError(e.message || "Failed to update role"); }
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Users</h3>
      <p style={sec.desc}>
        Roles: <strong>admin</strong> (full access), <strong>editor</strong> (run + query), <strong>viewer</strong> (read-only).
        Enable auth with <code style={sec.code}>havn serve --auth</code>.
      </p>
      {error && <p style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{error}</p>}
      {users.length > 0 && (
        <WideTable style={sec.table}>
          <thead>
            <tr>
              <th style={sec.th}>Username</th>
              <th style={sec.th}>Role</th>
              <th style={sec.th}>Display Name</th>
              <th style={sec.th}>Last Login</th>
              <th style={sec.th}></th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <React.Fragment key={u.username}>
              <tr>
                <td style={sec.td}><strong>{u.username}</strong></td>
                <td style={sec.td}>
                  <select value={u.role} disabled={last(u)} title={last(u) ? LAST : undefined} aria-label={`Role of ${u.username}`} onChange={(e) => changeRole(u.username, e.target.value)} style={sec.roleSelect}>
                    <option value="admin">admin</option>
                    <option value="editor">editor</option>
                    <option value="viewer">viewer</option>
                  </select>
                </td>
                <td style={sec.td}>{u.display_name}</td>
                <td style={{ ...sec.td, color: "var(--havn-text-secondary)" }}>{u.last_login || "never"}</td>
                <td style={{ ...sec.td, textAlign: "right", whiteSpace: "nowrap" }}>
                  <button
                    onClick={() => setEditingAttrs(editingAttrs === u.username ? null : u.username)}
                    style={{ ...sec.delBtn, color: "var(--havn-text)", marginRight: 6 }}
                    aria-label={`Edit attributes of ${u.username}`}
                  >
                    Attributes{Object.keys(u.attributes || {}).length > 0 ? ` (${Object.keys(u.attributes).length})` : ""}
                  </button>
                  <button data-havn-danger="" onClick={() => removeUser(u.username)} disabled={last(u)} title={last(u) ? LAST : undefined} style={last(u) ? { ...sec.delBtn, opacity: 0.4, cursor: "default" } : sec.delBtn}>Delete</button>
                </td>
              </tr>
              {editingAttrs === u.username && (
                <tr><td colSpan={5} style={sec.td}>
                  <AttributesEditor user={u} onSaved={() => { setEditingAttrs(null); loadUsers(); }} />
                </td></tr>
              )}
              </React.Fragment>
            ))}
          </tbody>
        </WideTable>
      )}
      <div className="havn-form-row" style={sec.addRow}>
        <input value={newUser} onChange={(e) => setNewUser(e.target.value)} placeholder="username" style={sec.input} aria-label="New username" />
        <input value={newPass} onChange={(e) => setNewPass(e.target.value)} placeholder="password" style={sec.input} type="password" aria-label="New user password" />
        <select value={newRole} onChange={(e) => setNewRole(e.target.value)} style={sec.roleSelect} aria-label="New user role">
          <option value="admin">admin</option>
          <option value="editor">editor</option>
          <option value="viewer">viewer</option>
        </select>
        <button onClick={addUser} style={sec.addBtn} aria-label="Add user">Add user</button>
      </div>
      {addError && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{addError}</p>}
      <p style={sec.desc}>Usernames can have the letters a to z, digits, dots and hyphens. Passwords have at least 8 characters.</p>
    </div>
  );
}

function AlertsSection() {
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [slackUrl, setSlackUrl] = useState('');
  const [webhookUrl, setWebhookUrl] = useState('');
  const [testing, setTesting] = useState(null);
  const [testResult, setTestResult] = useState(null);

  useEffect(() => { loadHistory(); }, []);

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

  const handleTest = async (channel) => {
    setTesting(channel);
    setTestResult(null);
    try {
      const config = channel === 'slack' ? { slack_webhook_url: slackUrl } : { webhook_url: webhookUrl };
      await api.testAlert(channel, config);
      setTestResult({ channel, success: true, message: 'Test alert sent successfully!' });
    } catch (e) {
      setTestResult({ channel, success: false, message: e.message || 'Test failed' });
    }
    setTesting(null);
  };

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Alerts</h3>
      <p style={sec.desc}>Configure and test alert channels. View alert history.</p>

      <div style={{ display: 'flex', gap: 16, marginBottom: 16, flexWrap: 'wrap' }}>
        <div style={{ flex: 1, minWidth: 280 }}>
          <label style={sec.label}>Slack Webhook URL</label>
          <div style={{ display: 'flex', gap: 8 }}>
            <input style={{ ...sec.input, flex: 1 }} placeholder="https://hooks.slack.com/services/..." value={slackUrl} onChange={e => setSlackUrl(e.target.value)} aria-label="Slack webhook URL" />
            <button style={sec.addBtn} disabled={!slackUrl || testing === 'slack'} onClick={() => handleTest('slack')}>
              {testing === 'slack' ? 'Testing...' : 'Test Slack'}
            </button>
          </div>
        </div>
        <div style={{ flex: 1, minWidth: 280 }}>
          <label style={sec.label}>Generic Webhook URL</label>
          <div style={{ display: 'flex', gap: 8 }}>
            <input style={{ ...sec.input, flex: 1 }} placeholder="https://example.com/webhook" value={webhookUrl} onChange={e => setWebhookUrl(e.target.value)} aria-label="Generic webhook URL" />
            <button style={sec.addBtn} disabled={!webhookUrl || testing === 'webhook'} onClick={() => handleTest('webhook')}>
              {testing === 'webhook' ? 'Testing...' : 'Test webhook'}
            </button>
          </div>
        </div>
      </div>

      {testResult && (
        <div style={{
          padding: '8px 12px', borderRadius: 'var(--havn-radius)', marginBottom: 12, fontSize: 13, fontWeight: 500,
          background: testResult.success ? 'color-mix(in srgb, var(--havn-green) 12%, var(--havn-bg-secondary))' : 'color-mix(in srgb, var(--havn-red) 12%, var(--havn-bg-secondary))',
          color: testResult.success ? 'var(--havn-green)' : 'var(--havn-red)',
          border: `1px solid ${testResult.success ? 'var(--havn-green-border)' : 'var(--havn-border-light)'}`
        }}>{testResult.message}</div>
      )}

      <h4 style={{ ...sec.heading, fontSize: 14, marginTop: 16 }}>Alert History</h4>
      {loading ? <p style={{ color: 'var(--havn-text-secondary)' }}><Waiting /></p> : historyError ? <LoadError what="the alert history" error={historyError} onRetry={loadHistory} /> : history.length === 0 ? (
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
                <td style={sec.td}>{a.sent_at || a.created_at || '–'}</td>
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
      <p style={sec.desc}>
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
  const { resetHints, totalHints, dismissedCount } = useHintSettings();
  const [justReset, setJustReset] = useState(false);

  function handleReset() {
    resetHints();
    setJustReset(true);
    setTimeout(() => setJustReset(false), 2000);
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Contextual Hints</h3>
      <p style={sec.desc}>
        Hints appear as you use the interface to highlight features at the right moment.
        {" "}{dismissedCount} of {totalHints} hints dismissed.
      </p>
      <button onClick={handleReset} style={sec.addBtn}>
        {justReset ? "Reset!" : "Reset all hints"}
      </button>
    </div>
  );
}

function GuideSection({ onShowGuide }) {
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Onboarding Tour</h3>
      <p style={sec.desc}>Watch the introduction that explains the platform and its key concepts.</p>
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
      <p style={sec.desc}>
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

function SectionGroup({ label, children }) {
  return (
    <div style={{ marginBottom: "8px" }}>
      <div style={sec.groupLabel}>{label}</div>
      <div style={sec.groupContent}>{children}</div>
    </div>
  );
}

export default function SettingsPanel({ onShowGuide, showConfirm }) {
  const can = useCan();
  return (
    <div style={sec.container}>
      <div className="havn-page" style={sec.content}>
        <SectionGroup label="Appearance">
          <ThemeSection />
        </SectionGroup>

        <SectionGroup label="Experience">
          {onShowGuide && <GuideSection onShowGuide={onShowGuide} />}
          <HintsSection />
        </SectionGroup>

        {can("write") && (
          <SectionGroup label="Pipeline">
            <LintConfigSection showConfirm={showConfirm} />
            <SchedulerSection />
            <ResourcesSection />
          </SectionGroup>
        )}

        {can("write") && (
          <SectionGroup label="Security">
            {can("manage_secrets") && <SecretsSection showConfirm={showConfirm} />}
            {can("manage_users") && <UsersSection showConfirm={showConfirm} />}
            <AlertsSection />
          </SectionGroup>
        )}
      </div>
    </div>
  );
}

const sec = {
  container: { display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" },
  content: { flex: 1, overflow: "auto", padding: "24px 28px 40px", maxWidth: "800px" },
  groupLabel: { fontSize: "10px", fontWeight: 700, letterSpacing: "1.2px", textTransform: "uppercase", color: "var(--havn-accent)", marginBottom: "16px", paddingBottom: "8px", borderBottom: "1px solid var(--havn-border)" },
  groupContent: { marginBottom: "24px" },
  section: { marginBottom: "28px" },
  heading: { fontSize: "15px", fontWeight: 600, margin: "0 0 4px", color: "var(--havn-text)" },
  desc: { fontSize: "12px", color: "var(--havn-text-secondary)", margin: "0 0 12px", lineHeight: 1.6 },
  code: { background: "var(--havn-btn-bg)", padding: "1px 5px", borderRadius: "3px", fontSize: "12px", fontFamily: "var(--havn-font-mono)" },
  table: { width: "100%", borderCollapse: "collapse", marginBottom: "12px", fontSize: "12px" },
  th: { textAlign: "left", padding: "6px 10px", borderBottom: "1px solid var(--havn-border-light)", color: "var(--havn-text-secondary)", fontWeight: 600, fontSize: "11px", letterSpacing: "0.3px" },
  td: { padding: "7px 10px", borderBottom: "1px solid var(--havn-border)" },
  masked: { color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font-mono)" },
  addRow: { display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" },
  input: { flex: 1, minWidth: 0, padding: "7px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "13px", outline: "none" },
  roleSelect: { padding: "7px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "13px" },
  addBtn: { padding: "7px 16px", background: "var(--havn-accent)", border: "none", borderRadius: "var(--havn-radius)", color: "var(--havn-on-accent)", cursor: "pointer", fontSize: "12px", fontWeight: 600, whiteSpace: "nowrap" },
  delBtn: { padding: "4px 10px", background: "transparent", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-red)", cursor: "pointer", fontSize: "11px" },
  label: { display: "block", fontSize: "11px", fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: "5px", letterSpacing: "0.2px" },
  configTextarea: { width: "100%", padding: "10px 12px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontFamily: "var(--havn-font-mono)", fontSize: "12px", lineHeight: 1.6, resize: "vertical", boxSizing: "border-box", outline: "none" },
  themeGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: "10px" },
  themeCard: { padding: "12px", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", textAlign: "left", display: "block", transition: "border-color 0.15s, box-shadow 0.15s" },
  fontGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: "10px" },
  fontCard: { padding: "10px 12px", borderRadius: "var(--havn-radius)", cursor: "pointer", textAlign: "left", display: "block", transition: "border-color 0.15s, box-shadow 0.15s" },
};
