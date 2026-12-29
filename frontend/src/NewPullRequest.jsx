import React, { useEffect, useState } from "react";
import { api } from "./api";
import { useAuth } from "./AuthContext";

/** The form for a new pull request, opened where the button for it was pressed. `onCreated` gets the pull request. */
export default function NewPullRequest({ onCancel, onCreated }) {
  const [error, setError] = useState(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [headRef, setHeadRef] = useState("");
  const [baseRef, setBaseRef] = useState("");
  const { authEnabled, currentUser } = useAuth();
  const [author, setAuthor] = useState("");
  const [requireApproval, setRequireApproval] = useState(true);
  const [saving, setSaving] = useState(false);
  const [branches, setBranches] = useState([]);

  useEffect(() => {
    (async () => {
      try {
        const gitStatus = await api.getGitStatus();
        if (gitStatus && gitStatus.is_git_repo) {
          const bs = await api.getGitBranches();
          if (Array.isArray(bs)) {
            const local = bs.filter((b) => !b.is_remote);
            setBranches(local.map((b) => b.name));
            setBaseRef(local.find((b) => b.is_default)?.name || "");
            const mine = local.find((b) => b.is_current && !b.is_default);
            if (mine) setHeadRef((chosen) => chosen || mine.name);
          }
        }
      } catch {
        // silent — branches field becomes a plain text input
      }
    })();
  }, []);

  const handleSave = async () => {
    if (!title.trim() || !headRef.trim() || !baseRef.trim()) {
      setError("A title and both branches are required");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const made = await api.createPr({
        title: title.trim(),
        description,
        head_ref: headRef.trim(),
        base_ref: baseRef.trim(),
        ...(authEnabled ? {} : { author: author.trim() || "local" }),
        require_approval: requireApproval,
      });
      onCreated(made);
    } catch (e) {
      setError(e.message || "The pull request could not be made");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={s.createCard}>
      <div style={s.createTitle}>New pull request</div>
      <div className="havn-one-col" style={s.formGrid}>
        <label style={s.label}>
          Title
          <input style={s.input} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Short, descriptive title" autoFocus />
        </label>
        <label style={s.label}>
          Head branch
          {branches.length > 0 ? (
            <select style={s.input} value={headRef} onChange={(e) => setHeadRef(e.target.value)}>
              <option value="">-- select branch --</option>
              {branches.map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
          ) : (
            <input style={s.input} value={headRef} onChange={(e) => setHeadRef(e.target.value)} placeholder="feature/my-branch" />
          )}
        </label>
        <label style={s.label}>
          Base branch
          {branches.length > 0 ? (
            <select style={s.input} value={baseRef} onChange={(e) => setBaseRef(e.target.value)}>
              <option value="">-- select branch --</option>
              {branches.map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
          ) : (
            <input style={s.input} value={baseRef} onChange={(e) => setBaseRef(e.target.value)} placeholder="main" />
          )}
        </label>
        {authEnabled ? (
          <div style={s.label}>
            Author
            <span style={{ padding: "7px 0", fontSize: 13, color: "var(--havn-text)" }}>{currentUser?.username}</span>
          </div>
        ) : (
          <label style={s.label}>
            Author
            <input style={s.input} value={author} onChange={(e) => setAuthor(e.target.value)} placeholder="Your name" />
          </label>
        )}
        <label style={{ ...s.label, gridColumn: "1 / -1" }}>
          Description
          <textarea
            style={{ ...s.input, minHeight: 60, fontFamily: "inherit" }}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What does it change, and why?"
          />
        </label>
        <label style={{ ...s.label, flexDirection: "row", alignItems: "center", gap: 8 }}>
          <input type="checkbox" checked={requireApproval} onChange={(e) => setRequireApproval(e.target.checked)} />
          <span>Require approval before merging</span>
        </label>
      </div>
      {error && <div role="alert" style={{ color: "var(--havn-red)", fontSize: 12.5, marginTop: 12 }}>{error}</div>}
      <div style={s.formActions}>
        <button style={s.btn} onClick={onCancel}>Cancel</button>
        <button style={s.btnPrimary} onClick={handleSave} disabled={saving}>
          {saving ? "Creating…" : "Create pull request"}
        </button>
      </div>
    </div>
  );
}

const s = {
  btn: { padding: "4px 12px", background: "var(--havn-btn-bg)", color: "var(--havn-text)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", fontSize: 11, fontWeight: 500 },
  btnPrimary: { padding: "4px 12px", background: "var(--havn-green)", color: "var(--havn-on-green)", border: "1px solid var(--havn-green-border)", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", fontSize: 11, fontWeight: 500 },
  createCard: {
    marginBottom: 16,
    padding: 16,
    background: "var(--havn-bg-secondary)",
    border: "1px solid var(--havn-border)",
    borderRadius: 8,
  },
  createTitle: { fontSize: 14, fontWeight: 600, marginBottom: 12, color: "var(--havn-text)" },
  formGrid: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 },
  label: { display: "flex", flexDirection: "column", gap: 4, fontSize: 12, color: "var(--havn-text-secondary)" },
  input: {
    width: "100%",
    padding: "6px 10px",
    background: "var(--havn-bg-tertiary)",
    border: "1px solid var(--havn-border-light)",
    borderRadius: 6,
    color: "var(--havn-text)",
    fontSize: 13,
    boxSizing: "border-box",
  },
  formActions: { display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 16 },
};
