import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import WideTable from "../WideTable";
import AccessLog from "./AccessLog";
import { copyText } from "../clipboard";
import { accountProblem } from "./LoginPage";
import { clockText } from "../timeAgo";
import { useMe, useSignInOn } from "../AuthContext";
import { sec } from "../settingsStyle";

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

export default function UsersSection({ showConfirm }) {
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
