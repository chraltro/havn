import React, { useState, useEffect, useCallback, useMemo } from "react";
import Waiting from "./Waiting";
import { api } from "./api";
import { useAuth } from "./AuthContext";
import { clickable } from "./a11y";
import { timeAgoSeconds } from "./timeAgo";
import WideTable from "./WideTable";

/* ------------------------------------------------------------------ */
/* Formatters                                                          */
/* ------------------------------------------------------------------ */

const STATUS_COLORS = {
  open: { bg: "color-mix(in srgb, var(--havn-green) 15%, transparent)", fg: "var(--havn-green)" },
  merged: { bg: "color-mix(in srgb, var(--havn-purple, #a855f7) 15%, transparent)", fg: "var(--havn-purple, #a855f7)" },
  closed: { bg: "var(--havn-bg-tertiary)", fg: "var(--havn-text-secondary)" },
  running: { bg: "color-mix(in srgb, var(--havn-accent) 15%, transparent)", fg: "var(--havn-accent)" },
  success: { bg: "color-mix(in srgb, var(--havn-green) 15%, transparent)", fg: "var(--havn-green)" },
  error: { bg: "color-mix(in srgb, var(--havn-red) 15%, transparent)", fg: "var(--havn-red)" },
};

function StatusBadge({ status }) {
  const c = STATUS_COLORS[status] || STATUS_COLORS.closed;
  return (
    <span style={{ padding: "2px 8px", borderRadius: 4, fontSize: 11, fontWeight: 500, background: c.bg, color: c.fg }}>
      {status}
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Root panel                                                          */
/* ------------------------------------------------------------------ */

const LIST_SUB_TABS = ["Open", "Merged", "Closed", "All"];

/** The list of changes and the form for a new one. A change itself is read, approved and merged under Ship. */
export default function ReviewsPanel({ onNavigate }) {
  const [prs, setPrs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [stateStatus, setStateStatus] = useState(null);
  const [creating, setCreating] = useState(false);
  const [tab, setTab] = useState("Open");
  const [filterText, setFilterText] = useState("");
  const [error, setError] = useState(null);

  const loadPrs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.listPrs();
      setPrs(Array.isArray(data) ? data : []);
    } catch (e) {
      setError(e.message || "Failed to load PRs");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadStateStatus = useCallback(async () => {
    try {
      const status = await api.getPrStateStatus();
      setStateStatus(status);
    } catch {
      setStateStatus(null);
    }
  }, []);

  useEffect(() => {
    loadPrs();
    loadStateStatus();
  }, [loadPrs, loadStateStatus]);

  const counts = useMemo(() => {
    const c = { open: 0, merged: 0, closed: 0, needs_review: 0 };
    for (const p of prs) {
      if (p.status in c) c[p.status] += 1;
      if (p.status === "open" && (p.current_approvers ?? p.approvers).length === 0 && p.change_requesters.length === 0) {
        c.needs_review += 1;
      }
    }
    return c;
  }, [prs]);

  const filteredPrs = useMemo(() => {
    const statusKey = tab.toLowerCase();
    let data = statusKey === "all" ? prs : prs.filter((p) => p.status === statusKey);
    if (filterText) {
      const q = filterText.toLowerCase();
      data = data.filter(
        (p) =>
          (p.title || "").toLowerCase().includes(q) ||
          (p.author || "").toLowerCase().includes(q) ||
          (p.head_ref || "").toLowerCase().includes(q),
      );
    }
    return data;
  }, [prs, tab, filterText]);

  const open = (id) => onNavigate?.(`Ship:${id}`);

  return (
    <div className="havn-phone-page" style={s.container}>
      <div style={s.header}>
        <div className="havn-two-col" style={s.cards}>
          <div style={s.card}>
            <div style={s.cardLabel}>Open</div>
            <div style={{ ...s.cardValue, color: "var(--havn-green)" }}>{counts.open}</div>
          </div>
          <div style={s.card}>
            <div style={s.cardLabel}>Needs Review</div>
            <div style={{ ...s.cardValue, color: counts.needs_review > 0 ? "var(--havn-yellow)" : "var(--havn-text-dim)" }}>{counts.needs_review}</div>
          </div>
          <div style={s.card}>
            <div style={s.cardLabel}>Merged</div>
            <div style={{ ...s.cardValue, color: "var(--havn-text)" }}>{counts.merged}</div>
          </div>
          <div style={s.card}>
            <div style={s.cardLabel}>Closed</div>
            <div style={{ ...s.cardValue, color: "var(--havn-text-dim)" }}>{counts.closed}</div>
          </div>
        </div>
        {stateStatus && !stateStatus.is_git_repo && (
          <div style={{
            marginTop: 4,
            marginBottom: 8,
            padding: "12px 14px",
            background: "color-mix(in srgb, var(--havn-accent) 8%, transparent)",
            border: "1px solid color-mix(in srgb, var(--havn-accent) 30%, transparent)",
            borderRadius: 6,
            display: "flex",
            alignItems: "center",
            gap: 12,
          }}>
            <div style={{ flex: 1 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: "var(--havn-text)" }}>
                Not a git repository yet
              </div>
              <div style={{ fontSize: 11, color: "var(--havn-text-dim)", marginTop: 2 }}>
                Pull requests and PR state sharing require git. Initialize here
                to start tracking changes.
              </div>
            </div>
            <button
              style={{
                padding: "6px 14px",
                background: "var(--havn-accent)",
                color: "var(--havn-on-accent)",
                border: "1px solid var(--havn-accent)",
                borderRadius: "var(--havn-radius-lg)",
                cursor: "pointer",
                fontSize: 12,
                fontWeight: 500,
              }}
              onClick={async () => {
                try {
                  await api.initGit("main");
                  await loadStateStatus();
                  await loadPrs();
                } catch (e) {
                  setError(e.message || "Failed to initialize git");
                }
              }}
            >
              Initialize git
            </button>
          </div>
        )}
        {stateStatus && stateStatus.is_git_repo && (stateStatus.dirty || stateStatus.unpushed_count > 0) && (
          <div style={s.banner}>
            Comments and approvals are not shared yet.{" "}
            {stateStatus.dirty && "Their records in .havn/prs are not committed. "}
            {stateStatus.unpushed_count > 0 && `${stateStatus.unpushed_count} ${stateStatus.unpushed_count === 1 ? "commit" : "commits"} with them not pushed. `}
            A merge does not wait for this. Commit and push .havn/prs when others have a copy of the project of their own.
          </div>
        )}
        <div className="havn-tabs" style={s.tabs} role="tablist" aria-label="Pull request status">
          {LIST_SUB_TABS.map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              style={{ ...s.tab, ...(tab === t ? s.tabActive : {}) }}
              onClick={() => setTab(t)}
            >
              {t}
            </button>
          ))}
        </div>
      </div>

      <div style={s.content}>
        {error && <div style={s.errorBox}>{error}</div>}

        <div style={s.toolbar}>
          <input
            style={s.filterInput}
            placeholder="Filter by title, author, or branch…"
            aria-label="Filter pull requests"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
          />
          <button style={s.btn} onClick={loadPrs} disabled={loading}>
            Refresh
          </button>
          <button style={s.btnPrimary} onClick={() => setCreating(true)}>+ New PR</button>
          <span style={s.count}>{filteredPrs.length} of {prs.length}</span>
        </div>

        {creating && (
          <CreatePrRow
            onCancel={() => setCreating(false)}
            onCreated={() => { setCreating(false); loadPrs(); loadStateStatus(); }}
            onError={setError}
          />
        )}

        {loading && prs.length === 0 ? (
          <div style={s.emptyState}>
            <div style={s.emptyText}><Waiting label="Loading pull requests" /></div>
          </div>
        ) : filteredPrs.length === 0 ? (
          <div style={s.emptyState}>
            <div style={s.emptyTitle}>No pull requests</div>
            <div style={s.emptyText}>
              Create one with <code style={s.emptyCode}>+ New PR</code> above, or from the CLI:
              <br />
              <code style={s.emptyCode}>havn pr create --branch feature/x --title "..."</code>
            </div>
          </div>
        ) : (
          <WideTable style={s.table}>
            <thead>
              <tr>
                <th style={s.th}>ID</th>
                <th style={s.th}>Title</th>
                <th style={s.th}>Branch</th>
                <th style={s.th}>Author</th>
                <th style={s.th}>Reviews</th>
                <th style={s.th}>Status</th>
                <th style={s.th}>Created</th>
              </tr>
            </thead>
            <tbody>
              {filteredPrs.map((pr) => (
                <tr
                  key={pr.id}
                  onClick={() => open(pr.id)}
                  {...clickable(() => open(pr.id), `Open pull request ${pr.id}: ${pr.title}`)}
                  style={s.trClickable}
                >
                  <td style={s.td}><code style={s.codeSm}>{pr.id}</code></td>
                  <td style={s.td}>
                    <div style={{ fontWeight: 500 }}>{pr.title}</div>
                    {pr.description && (
                      <div style={s.descPreview}>{pr.description.slice(0, 80)}{pr.description.length > 80 ? "…" : ""}</div>
                    )}
                  </td>
                  <td style={s.td}>
                    <code style={s.codeSm}>{pr.head_ref}</code>
                    <span style={{ color: "var(--havn-text-dim)" }}> → </span>
                    <code style={s.codeSm}>{pr.base_ref}</code>
                  </td>
                  <td style={s.td}>{pr.author}</td>
                  <td style={s.td}>
                    {(pr.current_approvers ?? pr.approvers).length > 0 && (
                      <span style={{ color: "var(--havn-green)" }}>✓ {(pr.current_approvers ?? pr.approvers).length}</span>
                    )}
                    {pr.change_requesters.length > 0 && (
                      <span style={{ color: "var(--havn-red)", marginLeft: 6 }}>
                        ✗ {pr.change_requesters.length}
                      </span>
                    )}
                    {(pr.current_approvers ?? pr.approvers).length === 0 && pr.change_requesters.length === 0 && (
                      <span style={{ color: "var(--havn-text-dim)" }}>-</span>
                    )}
                  </td>
                  <td style={s.td}><StatusBadge status={pr.undo_commit ? "undone" : pr.status} /></td>
                  <td style={s.td}>
                    <span style={{ color: "var(--havn-text-dim)", fontSize: 11 }}>{timeAgoSeconds(pr.created_at)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </WideTable>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Create PR row                                                       */
/* ------------------------------------------------------------------ */

function CreatePrRow({ onCancel, onCreated, onError }) {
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
      onError("A title and both branches are required");
      return;
    }
    setSaving(true);
    try {
      await api.createPr({
        title: title.trim(),
        description,
        head_ref: headRef.trim(),
        base_ref: baseRef.trim(),
        ...(authEnabled ? {} : { author: author.trim() || "local" }),
        require_approval: requireApproval,
      });
      onCreated();
    } catch (e) {
      onError(e.message || "Failed to create PR");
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
          <input style={s.input} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Short, descriptive title" />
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
            placeholder="What does this PR change and why?"
          />
        </label>
        <label style={{ ...s.label, flexDirection: "row", alignItems: "center", gap: 8 }}>
          <input type="checkbox" checked={requireApproval} onChange={(e) => setRequireApproval(e.target.checked)} />
          <span>Require approval before merging</span>
        </label>
      </div>
      <div style={s.formActions}>
        <button style={s.btn} onClick={onCancel}>Cancel</button>
        <button style={s.btnPrimary} onClick={handleSave} disabled={saving}>
          {saving ? "Creating…" : "Create PR"}
        </button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Styles — mirror QualityPanel's visual language                      */
/* ------------------------------------------------------------------ */

const s = {
  container: { height: "100%", display: "flex", flexDirection: "column", background: "var(--havn-bg)", overflow: "hidden" },
  header: { display: "flex", flexDirection: "column", padding: "8px 12px", borderBottom: "1px solid var(--havn-border)", flexShrink: 0 },
  // Stat cards row — mirrors QualityPanel's `cards` layout
  cards: { display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 10, marginBottom: 12 },
  card: { background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: 8, padding: "10px 14px" },
  cardLabel: { fontSize: 10, color: "var(--havn-text-dim)", textTransform: "uppercase", letterSpacing: "0.5px", fontWeight: 600, marginBottom: 2 },
  cardValue: { fontSize: 22, fontWeight: 700, color: "var(--havn-text)", lineHeight: 1.2 },
  // Header detail variants (used in detail view only)
  banner: {
    marginTop: 4,
    marginBottom: 8,
    padding: "8px 12px",
    background: "color-mix(in srgb, var(--havn-yellow, #eab308) 10%, transparent)",
    border: "1px solid color-mix(in srgb, var(--havn-yellow, #eab308) 40%, transparent)",
    borderRadius: 4,
    fontSize: 12,
    color: "var(--havn-text)",
  },
  tabs: { display: "flex", gap: 0 },
  tab: { padding: "8px 20px", cursor: "pointer", font: "inherit", fontSize: 13, color: "var(--havn-text-secondary)", background: "none", border: "none", borderBottom: "2px solid transparent" },
  tabActive: { color: "var(--havn-text)", borderBottom: "2px solid var(--havn-accent)" },
  content: { flex: 1, overflow: "auto", padding: 20 },
  toolbar: { display: "flex", gap: 8, marginBottom: 12, alignItems: "center", flexWrap: "wrap" },
  filterInput: { padding: "5px 10px", background: "var(--havn-bg-tertiary)", color: "var(--havn-text)", border: "1px solid var(--havn-border-light)", borderRadius: 6, fontSize: 12, width: 260 },
  count: { fontSize: 12, color: "var(--havn-text-dim)", marginLeft: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  // Sticky inside `content`, which scrolls and has 20px padding: top -20 pins
  // the header to the visible top edge rather than 20px below it.
  th: { textAlign: "left", padding: "8px 12px", borderBottom: "1px solid var(--havn-border-light)", color: "var(--havn-text-secondary)", fontSize: 11, textTransform: "uppercase", letterSpacing: "0.3px", position: "sticky", top: -20, zIndex: 1, background: "var(--havn-bg)" },
  td: { padding: "8px 12px", borderBottom: "1px solid var(--havn-border)", color: "var(--havn-text)", verticalAlign: "top" },
  trClickable: { cursor: "pointer" },
  codeSm: { fontFamily: "var(--havn-font-mono)", fontSize: 11, background: "var(--havn-bg-tertiary)", padding: "1px 5px", borderRadius: 3 },
  descPreview: { fontSize: 11, color: "var(--havn-text-dim)", marginTop: 2 },
  errorBox: {
    padding: "8px 12px",
    marginBottom: 12,
    background: "color-mix(in srgb, var(--havn-red) 10%, transparent)",
    color: "var(--havn-red)",
    border: "1px solid color-mix(in srgb, var(--havn-red) 30%, transparent)",
    borderRadius: 4,
    fontSize: 12,
  },
  btn: { padding: "4px 12px", background: "var(--havn-btn-bg)", color: "var(--havn-text)", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", fontSize: 11, fontWeight: 500 },
  btnPrimary: { padding: "4px 12px", background: "var(--havn-green)", color: "var(--havn-on-green)", border: "1px solid var(--havn-green-border)", borderRadius: "var(--havn-radius-lg)", cursor: "pointer", fontSize: 11, fontWeight: 500 },
  emptyState: { padding: "40px 20px", color: "var(--havn-text-dim)", textAlign: "center", fontSize: 13, lineHeight: 1.6 },
  emptyTitle: { fontSize: 14, fontWeight: 600, color: "var(--havn-text-secondary)", marginBottom: 6 },
  emptyText: { fontSize: 12, color: "var(--havn-text-dim)", lineHeight: 1.6, maxWidth: 440, margin: "0 auto" },
  emptyCode: { fontSize: 11, fontFamily: "var(--havn-font-mono)", background: "var(--havn-bg-tertiary)", padding: "1px 5px", borderRadius: 3 },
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
