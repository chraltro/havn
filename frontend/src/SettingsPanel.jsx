import React, { useEffect, useRef, useState } from "react";
import LoadError from "./LoadError";
import Waiting from "./Waiting";
import { api } from "./api";
import { useTheme } from "./ThemeProvider";
import { chooseLanguage, LANGUAGES } from "./simple/language";
import { $locale, $t } from "./words";
import { COLOR_THEMES, FONT_THEMES, getColorThemeIds, getFontThemeIds } from "./themes";
import { useHintSettings } from "./HintSystem";
import BackupsSection from "./BackupsSection";
import BiSection from "./BiSection";
import StartsList from "./orchestration/StartsList";
import PasswordSection from "./PasswordSection";
import TokensSection from "./TokensSection";
import { settingsFor } from "./settingsSections";
import WideTable from "./WideTable";
import { EmailAlerts, MailServer, NotStarted, Watcher } from "./AlertWays";
import AccessLog from "./AccessLog";
import { useCan, useMe, useSignInOn } from "./AuthContext";
import { copyText } from "./clipboard";
import { NobodyIsTold, channelNames } from "./orchestration/JobFormFields";
import { accountProblem } from "./LoginPage";
import { clockText } from "./timeAgo";
import LooksPanel from "./looks/LooksPanel";

/** One choice for both views. The page is loaded again, as its texts are read when it loads. */
function LanguageSection() {
  return (
    <div style={{ marginBottom: 24 }}>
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
              <div style={{ color: theme.vars["--havn-text-secondary"], fontSize: "10px", lineHeight: "1.3" }}>{$t(theme.description)}</div>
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

function SchedulerSection() {
  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Scheduler</h3>
      <p style={sec.desc}>Everything that starts by itself in this project. The same list is under Build, Orchestration.</p>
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
      <p style={sec.desc}>Secrets are stored in .env and referenced as {"${VAR}"} in project.yml. Values are never exposed.</p>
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

function attrToText(v) { return typeof v === "string" ? v : JSON.stringify(v); }
function textToAttr(v) {
  const s = v.trim();
  if (s.startsWith("[") || s.startsWith("{")) { try { return JSON.parse(s); } catch { /* keep as text */ } }
  return v;
}

// Key/value attributes per user. Row policies read them with havn_attr('key').
function AttributesEditor({ user, onSaved, onClose }) {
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
    <div style={{ padding: "8px 4px", position: "relative" }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <button type="button" onClick={onClose} style={sec.close} aria-label="Close the attributes" title="Close">{"\u00D7"}</button>
      <div style={{ fontSize: 11, color: "var(--havn-text-secondary)", marginBottom: 8, paddingRight: 32 }}>
        Attributes of <strong>{user.username}</strong>, read by row policies as <code style={sec.code}>havn_attr('key')</code>.
        A list such as <code style={sec.code}>["north","west"]</code> works with <code style={sec.code}>havn_attr_list('key')</code>.
      </div>
      {error && <p style={{ color: "var(--havn-red)", fontSize: 12, margin: "4px 0" }}>{error}</p>}
      {rows.map(([k, v], i) => (
        <div key={i} style={{ ...sec.addRow, marginBottom: 6 }}>
          <input value={k} onChange={(e) => setRow(i, 0, e.target.value)} placeholder="key" style={sec.input} aria-label="Attribute key" />
          <input value={v} onChange={(e) => setRow(i, 1, e.target.value)} placeholder="value" style={sec.input} aria-label="Attribute value" />
          <button onClick={() => setRows((r) => r.filter((_, j) => j !== i))} style={sec.plainBtn} aria-label="Remove attribute">Remove</button>
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
        <button onClick={() => setRows((r) => [...r, ["", ""]])} style={sec.plainBtn} autoFocus aria-label="Add attribute">+ Attribute</button>
        <button onClick={save} disabled={saving} style={sec.addBtn} aria-label="Save attributes">{saving ? "Saving..." : "Save attributes"}</button>
      </div>
    </div>
  );
}

const READS_ALL = "This role can read everything, masked or not, since it can run Python.";
const isSet = (u, attribute) => ["true", "1"].includes(String(u.attributes?.[attribute] ?? "").toLowerCase());
const isNoPython = (u) => isSet(u, "no_python");
const A_ROLE = { admin: "an admin", editor: "an editor", viewer: "a viewer" };

/** What to send to somebody who has a new login: a link to choose a password with, or else one that was made. Shown this once. */
function Invitation({ made, onClose }) {
  const [copied, setCopied] = useState(false);
  const field = useRef(null);
  const text = [
    `Hi ${made.display_name}. You have a login to havn.`,
    ...(made.link
      ? [
        `Choose your password here: ${window.location.origin}${made.link.path}`,
        `The link works once, for ${made.link.hours} hours.`,
        `After that you sign in at ${window.location.origin}${made.simple_only ? "/simple" : "/"} as ${made.username}.`,
      ]
      : [
        `Address: ${window.location.origin}${made.simple_only ? "/simple" : "/"}`,
        `Username: ${made.username}`,
        `Password: ${made.password}`,
        "You can change the password under Settings.",
      ]),
  ].join("\n");
  return (
    <div role="status" style={{ margin: "12px 0" }}>
      <p style={{ ...sec.desc, margin: "0 0 6px" }}>{made.link
        ? <><strong>{made.username} is added.</strong> Send this to the person, and to nobody else. The link is not shown again.</>
        : <><strong>{made.username} can sign in now.</strong> Send this to the person. The password is not shown again.</>}</p>
      <textarea ref={field} readOnly rows={5} value={text} aria-label={`Invitation for ${made.username}`} onFocus={(e) => e.target.select()}
        style={{ ...sec.input, width: "100%", boxSizing: "border-box", height: "auto", fontFamily: "var(--havn-font-mono)", resize: "vertical" }} />
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button type="button" style={sec.addBtn} onClick={async () => setCopied(await copyText(text, field.current))}>{copied ? "Copied" : "Copy the invitation"}</button>
        <button type="button" style={{ ...sec.delBtn, color: "var(--havn-text)" }} onClick={onClose}>Done</button>
      </div>
    </div>
  );
}

function NoPython({ checked, label, onChange }) {
  return (
    <label style={{ display: "inline-flex", alignItems: "center", gap: 6, marginLeft: 8, fontSize: 12, whiteSpace: "nowrap" }}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} aria-label={label} />
      Cannot run Python
    </label>
  );
}

function UsersSection({ showConfirm }) {
  const signInOn = useSignInOn();
  const [users, setUsers] = useState([]);
  const [newUser, setNewUser] = useState("");
  const [newPass, setNewPass] = useState("");
  const [newRole, setNewRole] = useState("viewer");
  const [newNoPython, setNewNoPython] = useState(false);
  const [newName, setNewName] = useState("");
  const [newSimpleOnly, setNewSimpleOnly] = useState(false);
  const [invitation, setInvitation] = useState(null);
  const [told, setTold] = useState(null);
  const [changes, setChanges] = useState(0);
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

  function changed(said) {
    setTold(said);
    setChanges((n) => n + 1);
    loadUsers();
  }

  async function addUser() {
    const username = newUser.trim();
    if (!username) {
      setAddError("Fill in a username.");
      return;
    }
    setAddError(null);
    try {
      const made = await api.createUser({
        username, role: newRole, display_name: newName.trim() || undefined, password: newPass || undefined,
        no_python: newRole === "editor" && newNoPython, simple_only: newSimpleOnly,
      });
      setInvitation(made.password || made.link ? { ...made, simple_only: newSimpleOnly } : null);
      setNewUser("");
      setNewName("");
      setNewPass("");
      changed(`${username} is now ${A_ROLE[newRole]}.`);
    } catch (e) { setAddError(accountProblem(e.message || "Failed to create user")); }
  }

  async function removeUser(username) {
    if (showConfirm && !(await showConfirm("Delete User", `Delete user "${username}"?`, "Delete", true))) return;
    if (!showConfirm && !confirm(`Delete user "${username}"?`)) return;
    setError(null);
    setTold(null);
    try { await api.deleteUser(username); changed(`${username} is deleted and can no longer sign in.`); } catch (e) { setError(e.message || "Failed to delete user"); }
  }

  async function changeRole(username, role) {
    if (username === me) {
      const said = `You will be ${role === "editor" ? "an editor" : "a viewer"} and lose access to users and secrets. Only another administrator can change it back.`;
      if (!(showConfirm ? await showConfirm("Change your own role", said, "Change role", true) : confirm(said))) return;
    }
    setError(null);
    setTold(null);
    try { await api.updateUser(username, { role }); changed(`${username} is now ${A_ROLE[role]}.`); } catch (e) { setError(e.message || "Failed to update role"); }
  }

  async function keepFromPython(username, no_python) {
    setError(null);
    try { await api.updateUser(username, { no_python }); changed(no_python ? `${username} can no longer run Python.` : `${username} can run Python now.`); } catch (e) { setError(e.message || "Failed to update the user"); }
  }

  return (
    <div style={sec.section}>
      <h3 style={sec.heading}>Users</h3>
      <p style={sec.desc}>
        A <strong>viewer</strong> sees answers and dashboards. An <strong>editor</strong> also asks questions, builds and runs.
        An <strong>admin</strong> can do all of that, connect data sources, and invite others.
        An editor who cannot run Python builds models in SQL, and masks hold for that person everywhere.
        {!signInOn && <>People sign in when havn is started with <code style={sec.code}>havn serve --auth</code>.</>}
      </p>
      {error && <p style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{error}</p>}
      {told && <p role="status" style={{ fontSize: 13, margin: "4px 0" }}>{told}</p>}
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
                  {u.role === "editor" && (
                    <>
                      <NoPython checked={isNoPython(u)} label={`${u.username} cannot run Python`} onChange={(on) => keepFromPython(u.username, on)} />
                      {!isNoPython(u) && <span style={sec.warn}>{READS_ALL}</span>}
                    </>
                  )}
                  {isSet(u, "simple_only") && <span style={{ ...sec.desc, marginLeft: 8, whiteSpace: "nowrap" }}>Simple view only</span>}
                </td>
                <td style={sec.td}>{u.display_name}</td>
                <td style={{ ...sec.td, color: "var(--havn-text-secondary)" }}>{clockText(u.last_login) || "never"}</td>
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
                  <AttributesEditor user={u} onClose={() => setEditingAttrs(null)} onSaved={() => { setEditingAttrs(null); changed(`The attributes of ${u.username} are saved.`); }} />
                </td></tr>
              )}
              </React.Fragment>
            ))}
          </tbody>
        </WideTable>
      )}
      {invitation && <Invitation key={invitation.username} made={invitation} onClose={() => setInvitation(null)} />}
      <div className="havn-form-row" style={sec.addRow}>
        <input value={newName} maxLength={200} onChange={(e) => setNewName(e.target.value)} placeholder="Name" style={sec.input} aria-label="Name of the new user" />
        <input value={newUser} onChange={(e) => setNewUser(e.target.value)} placeholder="username" style={sec.input} aria-label="New username" />
        <input value={newPass} onChange={(e) => setNewPass(e.target.value)} placeholder="password (empty: one is made)" style={sec.input} type="password" autoComplete="new-password" aria-label="New user password" />
        <select value={newRole} onChange={(e) => setNewRole(e.target.value)} style={sec.roleSelect} aria-label="New user role">
          <option value="admin">admin</option>
          <option value="editor">editor</option>
          <option value="viewer">viewer</option>
        </select>
        {newRole === "editor" && <NoPython checked={newNoPython} label="The new user cannot run Python" onChange={setNewNoPython} />}
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, whiteSpace: "nowrap" }}>
          <input type="checkbox" checked={newSimpleOnly} onChange={(e) => setNewSimpleOnly(e.target.checked)} />
          Simple view only
        </label>
        <button onClick={addUser} style={sec.addBtn} aria-label="Add user">Add user</button>
      </div>
      {newRole === "editor" && !newNoPython && <p role="status" style={{ ...sec.warn, margin: "4px 0" }}>{READS_ALL}</p>}
      {addError && <p role="alert" style={{ color: "var(--havn-red)", fontSize: "12px", margin: "4px 0" }}>{addError}</p>}
      <p style={sec.desc}>Usernames can have the letters a to z, digits, dots and hyphens. Passwords have at least 8 characters. Leave the password empty to get an invitation you can send.</p>
      <AccessLog sec={sec} version={changes} />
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
        ? <p style={sec.desc}>When a run fails, a message goes to {channelNames(settings.told)}. A job can have its own choice, in its form.</p>
        : <div style={{ marginBottom: 12 }}><NobodyIsTold>{settings.on_failure
            ? "No channel. Failures are not sent to anybody."
            : "Failures are not sent to anybody: it is turned off below."}</NobodyIsTold></div>)}

      <div style={{ display: 'flex', gap: 16, marginBottom: 16, flexWrap: 'wrap' }}>
        <AlertChannel channel="slack" label="Slack webhook URL" placeholder="https://hooks.slack.com/services/..." saved={settings?.addresses?.slack} {...channel} />
        <AlertChannel channel="webhook" label="Generic webhook URL" placeholder="https://example.com/webhook" saved={settings?.addresses?.webhook} {...channel} />
      </div>
      {settings && <EmailAlerts settings={settings} {...channel} />}
      {!maySave && <p style={sec.desc}>An administrator saves the addresses and what is sent.</p>}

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
      <p style={sec.desc}>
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
      <p style={sec.desc}>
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

const PARTS = {
  users: ({ showConfirm }) => <UsersSection showConfirm={showConfirm} />,
  password: () => <PasswordSection sec={sec} />,
  tokens: () => <TokensSection sec={sec} />,
  secrets: ({ showConfirm }) => <SecretsSection showConfirm={showConfirm} />,
  alerts: () => <AlertsSection />,
  scheduler: () => <SchedulerSection />,
  backups: ({ showConfirm }) => <BackupsSection sec={sec} showConfirm={showConfirm} />,
  lint: ({ showConfirm }) => <LintConfigSection showConfirm={showConfirm} />,
  resources: () => <ResourcesSection />,
  currency: () => <CurrencySection />,
  bi: () => <BiSection sec={sec} />,
  look: () => <><LanguageSection /><ThemeSection /></>,
  tips: ({ onShowGuide }) => <>{onShowGuide && <GuideSection onShowGuide={onShowGuide} />}<HintsSection /></>,
};

export default function SettingsPanel({ onShowGuide, showConfirm }) {
  const can = useCan();
  const signInOn = useSignInOn();
  const shown = settingsFor({ can, signInOn });
  const page = useRef(null);
  const [at, setAt] = useState(null);

  const goTo = (id) => {
    setAt(id);
    const part = page.current?.querySelector(`[data-section="${id}"]`);
    part?.scrollIntoView?.({ block: "start" });
    part?.focus({ preventScroll: true });
  };

  // From the search box, and from the name in the top bar.
  useEffect(() => {
    const open = (e) => { if (e.detail?.tab === "Settings") goTo(e.detail.subTab); };
    window.addEventListener("havn-subtab", open);
    return () => window.removeEventListener("havn-subtab", open);
  }, []);

  const groups = [...new Set(shown.map((s) => s.group))];
  return (
    <div style={sec.container}>
      <nav className="havn-settings-menu" style={sec.menu} aria-label="Settings">
        {groups.map((group) => (
          <div key={group} style={{ marginBottom: 14 }}>
            <div style={sec.menuGroup}>{group}</div>
            {shown.filter((s) => s.group === group).map((s) => (
              <button key={s.id} type="button" onClick={() => goTo(s.id)} aria-current={at === s.id ? "true" : undefined}
                style={at === s.id ? { ...sec.menuItem, ...sec.menuItemOn } : sec.menuItem}>{s.name}</button>
            ))}
          </div>
        ))}
      </nav>
      <div className="havn-page" style={sec.content} ref={page}>
        {groups.map((group) => (
          <div key={group} style={{ marginBottom: 8 }}>
            <div style={sec.groupLabel}>{group}</div>
            <div style={sec.groupContent}>
              {shown.filter((s) => s.group === group).map((s) => (
                <div key={s.id} data-section={s.id} tabIndex={-1} style={{ outline: "none", scrollMarginTop: 12 }}>
                  {PARTS[s.id]({ showConfirm, onShowGuide })}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

const sec = {
  container: { display: "flex", height: "100%", overflow: "hidden" },
  menu: { width: 190, flexShrink: 0, overflow: "auto", padding: "22px 10px 22px 16px", borderRight: "1px solid var(--havn-border)" },
  menuGroup: { fontSize: "11px", fontWeight: 600, color: "var(--havn-text-secondary)", padding: "0 10px 4px" },
  menuItem: { display: "block", width: "100%", textAlign: "left", background: "none", border: "none", borderRadius: "var(--havn-radius)", padding: "5px 10px", fontSize: "13px", color: "var(--havn-text)", cursor: "pointer" },
  menuItemOn: { background: "var(--havn-btn-bg)", color: "var(--havn-accent)", fontWeight: 600 },
  content: { flex: 1, minWidth: 0, overflow: "auto", padding: "24px 28px 40px" },
  groupLabel: { fontSize: "10px", fontWeight: 700, letterSpacing: "1.2px", textTransform: "uppercase", color: "var(--havn-accent)", marginBottom: "16px", paddingBottom: "8px", borderBottom: "1px solid var(--havn-border)" },
  groupContent: { marginBottom: "24px" },
  section: { marginBottom: "28px" },
  heading: { fontSize: "15px", fontWeight: 600, margin: "0 0 4px", color: "var(--havn-text)" },
  desc: { fontSize: "12px", color: "var(--havn-text-secondary)", margin: "0 0 12px", lineHeight: 1.6, maxWidth: 820 },
  code: { background: "var(--havn-btn-bg)", padding: "1px 5px", borderRadius: "3px", fontSize: "12px", fontFamily: "var(--havn-font-mono)" },
  table: { width: "100%", borderCollapse: "collapse", marginBottom: "12px", fontSize: "12px" },
  th: { textAlign: "left", padding: "6px 10px", borderBottom: "1px solid var(--havn-border-light)", color: "var(--havn-text-secondary)", fontWeight: 600, fontSize: "11px", letterSpacing: "0.3px" },
  td: { padding: "7px 10px", borderBottom: "1px solid var(--havn-border)" },
  masked: { color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font-mono)" },
  addRow: { display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" },
  input: { flex: 1, minWidth: 0, padding: "7px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "13px", outline: "none" },
  warn: { display: "block", color: "var(--havn-red)", fontSize: "12px", marginTop: 4 },
  roleSelect: { padding: "7px 10px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "13px" },
  addBtn: { padding: "7px 16px", background: "var(--havn-accent)", border: "none", borderRadius: "var(--havn-radius)", color: "var(--havn-on-accent)", cursor: "pointer", fontSize: "12px", fontWeight: 600, whiteSpace: "nowrap" },
  delBtn: { padding: "4px 10px", background: "transparent", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-red)", cursor: "pointer", fontSize: "11px" },
  plainBtn: { padding: "4px 10px", background: "transparent", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", cursor: "pointer", fontSize: "11px" },
  close: { position: "absolute", top: 2, right: 0, width: 28, height: 28, background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: 18, lineHeight: 1 },
  label: { display: "block", fontSize: "11px", fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: "5px", letterSpacing: "0.2px" },
  configTextarea: { width: "100%", padding: "10px 12px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontFamily: "var(--havn-font-mono)", fontSize: "12px", lineHeight: 1.6, resize: "vertical", boxSizing: "border-box", outline: "none" },
  themeGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: "10px" },
  themeCard: { padding: "12px", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", textAlign: "left", display: "block", transition: "border-color 0.15s, box-shadow 0.15s" },
  fontGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: "10px" },
  fontCard: { padding: "10px 12px", borderRadius: "var(--havn-radius)", cursor: "pointer", textAlign: "left", display: "block", transition: "border-color 0.15s, box-shadow 0.15s" },
};
