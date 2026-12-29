import { many } from "./plural";
import React, { useState, useEffect, useRef } from "react";
import Waiting from "./Waiting";
import { fileName, saveFile } from "./csv";
import { api } from "./api";
import { useDashboard } from "./DashboardContext";
import FocusTrap from "./FocusTrap";
import { clickable, useDismiss, inWindow } from "./a11y";
import { SimpleDashboardLink, useSimpleViewEnabled } from "./shell/SimpleViewLink";
import { useCan } from "./AuthContext";

function timeAgo(dateStr) {
  if (!dateStr) return "";
  const now = new Date();
  const d = new Date(dateStr);
  const seconds = Math.floor((now - d) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

const FAVORITES_KEY = "havn_favorite_dashboards";

function loadFavorites() {
  try {
    return JSON.parse(localStorage.getItem(FAVORITES_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveFavorites(ids) {
  try {
    localStorage.setItem(FAVORITES_KEY, JSON.stringify(ids));
  } catch {
    /* ignore quota errors */
  }
}

export default function DashboardListPanel({ onOpenDashboard, showConfirm }) {
  const canWrite = useCan()("write");
  const { showToast } = useDashboard();
  const [dashboards, setDashboards] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [showCreate, setShowCreate] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [showTemplates, setShowTemplates] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [creating, setCreating] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const [favorites, setFavorites] = useState(loadFavorites);
  const fileInputRef = useRef(null);
  const simpleView = useSimpleViewEnabled();

  function toggleFavorite(id) {
    setFavorites(prev => {
      const next = prev.includes(id) ? prev.filter(f => f !== id) : [...prev, id];
      saveFavorites(next);
      return next;
    });
  }

  useEffect(() => { load(); }, []);

  // A failed action: the console for debugging, a toast so the user knows.
  function reportError(what, e) {
    console.error(`${what}:`, e);
    showToast(`${what}: ${e?.message || e}`, "error");
  }

  async function load() {
    setLoading(true);
    setLoadError(null);
    try {
      const [dashes, tmpls] = await Promise.all([
        api.listDashboards(),
        // Templates are optional: failing to list them must not hide the list.
        api.listDashboardTemplates().catch(() => []),
      ]);
      setDashboards(dashes || []);
      setTemplates(tmpls || []);
    } catch (e) {
      console.error("Failed to load dashboards:", e);
      // Shown instead of the list: "No dashboards yet" would be a lie.
      setLoadError(e?.message || "Failed to load dashboards");
    } finally {
      setLoading(false);
    }
  }

  function closeCreate() {
    setShowCreate(false);
    setNewName("");
    setNewDesc("");
  }

  async function handleCreate(templateId) {
    // Enter in the name field comes through here too, so the busy guard
    // lives here and not only on the buttons.
    if (creating || !newName.trim()) return;
    setCreating(true);
    try {
      const dash = await api.createDashboard(newName.trim(), newDesc.trim(), templateId);
      setShowCreate(false);
      setShowTemplates(false);
      setNewName("");
      setNewDesc("");
      if (dash?.id) onOpenDashboard(dash.id);
    } catch (e) {
      reportError("Couldn't create the dashboard", e);
    } finally {
      setCreating(false);
    }
  }

  async function handleClone(id, name) {
    try {
      const dash = await api.cloneDashboard(id, `${name} (copy)`);
      if (dash?.id) {
        load();
      }
    } catch (e) {
      reportError("Couldn't clone the dashboard", e);
    }
  }

  async function handleDelete(id, name) {
    if (showConfirm) {
      const ok = await showConfirm("Delete Dashboard", `Delete "${name || "Untitled"}"? This cannot be undone.`, "Delete", true);
      if (!ok) return;
    }
    try {
      await api.deleteDashboard(id);
      setDashboards(prev => prev.filter(d => d.id !== id));
    } catch (e) {
      reportError("Couldn't delete the dashboard", e);
    }
  }

  async function handleExport(id) {
    try {
      const data = await api.exportDashboard(id);
      saveFile(fileName(data.dashboard?.name || `dashboard-${id}`, "json"), JSON.stringify(data, null, 2), "application/json");
    } catch (e) {
      reportError("Couldn't export the dashboard", e);
    }
  }

  async function handleImport(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      let data;
      try {
        data = JSON.parse(text);
      } catch {
        throw new Error(`${file.name} is not a dashboard export (not valid JSON)`);
      }
      const dash = await api.importDashboard({
        dashboard: data.dashboard || data,
        widgets: data.widgets || [],
      });
      setShowImport(false);
      if (dash?.id) {
        load();
      }
    } catch (err) {
      reportError("Couldn't import the dashboard", err);
    }
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  if (loading) {
    return <div className="havn-page" style={st.container}><div style={st.center}><Waiting label="Loading dashboards" /></div></div>;
  }

  if (loadError) {
    return (
      <div className="havn-page" style={st.container}>
        <div style={st.empty} role="alert">
          <div style={{ fontSize: 16, fontWeight: 500, color: "var(--havn-text)" }}>
            Couldn't load dashboards
          </div>
          <div style={{ fontSize: 13, color: "var(--havn-text-secondary)", marginTop: 4 }}>
            {loadError}
          </div>
          <button style={{ ...st.primaryBtn, marginTop: 16 }} onClick={load}>
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="havn-page" style={st.container}>
      {/* Header */}
      <div className="havn-dash-head" style={st.header}>
        <h2 style={st.heading}>Dashboards</h2>
        <input
          style={st.searchInput}
          type="text"
          placeholder="Search dashboards..."
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
        />
        {canWrite && (
          <div style={st.headerActions}>
            <button style={st.importBtn} onClick={() => fileInputRef.current?.click()}>
              Import
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".json"
              style={{ display: "none" }}
              onChange={handleImport}
            />
            <button style={st.primaryBtn} onClick={() => setShowCreate(true)}>
              + New dashboard
            </button>
          </div>
        )}
      </div>

      {/* Create dialog */}
      {showCreate && (
        <FocusTrap labelledBy="havn-new-dashboard-title" style={st.dialog} onEscape={closeCreate}>
          <div style={st.dialogInner}>
            <h3 id="havn-new-dashboard-title" style={{ margin: "0 0 12px", color: "var(--havn-text)" }}>New dashboard</h3>
            <input
              style={st.input}
              placeholder="Dashboard name"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              autoFocus
              onKeyDown={(e) => e.key === "Enter" && handleCreate()}
            />
            <textarea
              style={{ ...st.input, marginTop: 8, minHeight: 80, resize: "vertical", fontFamily: "inherit" }}
              placeholder="Describe what this dashboard tracks, who it's for, key metrics..."
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              rows={4}
            />
            {templates.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <div style={{ fontSize: 12, color: "var(--havn-text-secondary)", marginBottom: 6 }}>
                  Or start from a template:
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {templates.map(t => (
                    <button
                      key={t.id}
                      style={st.templateChip}
                      onClick={() => handleCreate(t.id)}
                      disabled={creating || !newName.trim()}
                    >
                      {t.name} ({many(t.widget_count, "widget")})
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div style={{ display: "flex", gap: 8, marginTop: 16, justifyContent: "flex-end" }}>
              <button style={st.cancelBtn} onClick={closeCreate}>
                Cancel
              </button>
              <button
                style={st.primaryBtn}
                onClick={() => handleCreate()}
                disabled={creating || !newName.trim()}
              >
                {creating ? "Creating..." : "Create"}
              </button>
            </div>
          </div>
        </FocusTrap>
      )}

      {/* Dashboard cards */}
      {dashboards.length === 0 ? (
        <div style={st.empty}>
          <div style={{ fontSize: 40, marginBottom: 12, opacity: 0.3 }}>📊</div>
          <div style={{ fontSize: 16, fontWeight: 500, color: "var(--havn-text)" }}>
            No dashboards yet
          </div>
          <div style={{ fontSize: 13, color: "var(--havn-text-secondary)", marginTop: 4 }}>
            {canWrite
              ? "Create your first dashboard to visualize your warehouse data"
              : "Dashboards show up here once somebody has made one."}
          </div>
          {canWrite && (
            <button
              style={{ ...st.primaryBtn, marginTop: 16 }}
              onClick={() => setShowCreate(true)}
            >
              + Create dashboard
            </button>
          )}
        </div>
      ) : (() => {
        const term = searchTerm.trim().toLowerCase();
        const filtered = term
          ? dashboards.filter(d => (d.name || "").toLowerCase().includes(term))
          : dashboards;
        // Sort: favorites first, then original order
        const sorted = [...filtered].sort((a, b) => {
          const aFav = favorites.includes(a.id) ? 0 : 1;
          const bFav = favorites.includes(b.id) ? 0 : 1;
          return aFav - bFav;
        });
        if (sorted.length === 0) {
          return (
            <div style={{ textAlign: "center", padding: 40, color: "var(--havn-text-secondary)" }}>
              No matching dashboards
            </div>
          );
        }
        return (
          <div style={st.grid}>
            {sorted.map(d => (
              <DashboardCard
                key={d.id}
                dashboard={d}
                isFavorite={favorites.includes(d.id)}
                simpleView={simpleView}
                onToggleFavorite={() => toggleFavorite(d.id)}
                onOpen={() => onOpenDashboard(d.id)}
                onClone={canWrite ? () => handleClone(d.id, d.name) : null}
                onExport={() => handleExport(d.id)}
                onDelete={canWrite ? () => handleDelete(d.id, d.name) : null}
              />
            ))}
          </div>
        );
      })()}
    </div>
  );
}

function DashboardCard({ dashboard, isFavorite, simpleView, onToggleFavorite, onOpen, onClone, onExport, onDelete }) {
  const [showActions, setShowActions] = useState(false);
  const actionsRef = useRef(null);
  const menuBtnRef = useRef(null);

  // Escape or a click outside closes the menu; the ⋯ button counts as inside
  // so it toggles instead of closing and reopening.
  useDismiss(showActions, () => setShowActions(false), [actionsRef, menuBtnRef], menuBtnRef);

  return (
    <div style={st.card} onClick={onOpen}
      {...clickable(onOpen, `Open dashboard ${dashboard.name || "Untitled"}`)}
      onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--havn-accent)"; e.currentTarget.style.boxShadow = "0 2px 8px rgba(0,0,0,0.1)"; }}
      onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--havn-border)"; e.currentTarget.style.boxShadow = "none"; }}>
      <div style={st.cardHeader}>
        <div style={{ display: "flex", alignItems: "flex-start", gap: 6, overflow: "hidden", flex: 1 }}>
          <button
            style={st.starBtn}
            onClick={(e) => { e.stopPropagation(); onToggleFavorite(); }}
            title={isFavorite ? "Remove from favorites" : "Add to favorites"}
            aria-label={isFavorite ? "Remove from favorites" : "Add to favorites"}
          >
            {isFavorite ? "\u2605" : "\u2606"}
          </button>
          <span style={st.cardName} title={dashboard.name}>{dashboard.name}</span>
        </div>
        <button
          ref={menuBtnRef}
          style={st.cardMenuBtn}
          onClick={(e) => { e.stopPropagation(); setShowActions(!showActions); }}
          aria-label={`Actions for ${dashboard.name || "Untitled"}`}
          aria-expanded={showActions}
        >
          ⋯
        </button>
        {showActions && (
          <div ref={(el) => { actionsRef.current = el; inWindow(el); }} style={st.cardMenu} onClick={(e) => e.stopPropagation()}>
            <button style={st.cardMenuItem} onClick={() => { setShowActions(false); onOpen(); }}>Open</button>
            {simpleView && (
              <SimpleDashboardLink id={dashboard.id} className="havn-tool-link" style={{ ...st.cardMenuItem, display: "flex", alignItems: "center", textDecoration: "none", boxSizing: "border-box", whiteSpace: "nowrap" }} onClick={() => setShowActions(false)} />
            )}
            {onClone && <button style={st.cardMenuItem} onClick={() => { setShowActions(false); onClone(); }}>Clone</button>}
            <button style={st.cardMenuItem} onClick={() => { setShowActions(false); onExport(); }}>Export</button>
            {onDelete && <button style={{ ...st.cardMenuItem, color: "var(--havn-red)" }} onClick={() => { setShowActions(false); onDelete(); }}>Delete</button>}
          </div>
        )}
      </div>
      {dashboard.description && (
        <div style={st.cardDesc} title={dashboard.description}>{dashboard.description}</div>
      )}
      <div style={st.cardMeta}>
        <span>{dashboard.widget_count || 0} widget{dashboard.widget_count !== 1 ? "s" : ""}</span>
        <span>Updated {timeAgo(dashboard.updated_at)}</span>
      </div>
    </div>
  );
}

const st = {
  container: {
    padding: 24,
    height: "100%",
    overflow: "auto",
  },
  center: {
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    height: "100%",
    color: "var(--havn-text-secondary)",
  },
  header: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    gap: 12,
    marginBottom: 20,
  },
  heading: {
    margin: 0,
    fontSize: 20,
    fontWeight: 600,
    color: "var(--havn-text)",
  },
  headerActions: {
    display: "flex",
    gap: 8,
  },
  searchInput: {
    flex: "1 1 160px",
    maxWidth: 280,
    padding: "7px 12px",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    color: "var(--havn-text)",
    fontSize: 13,
    outline: "none",
    boxSizing: "border-box",
  },
  starBtn: {
    background: "none",
    border: "none",
    cursor: "pointer",
    fontSize: 16,
    padding: 0,
    color: "var(--havn-yellow, #e5c07b)",
    lineHeight: 1,
    flexShrink: 0,
  },
  primaryBtn: {
    background: "var(--havn-accent)",
    color: "var(--havn-on-accent)",
    border: "none",
    borderRadius: 6,
    padding: "8px 16px",
    cursor: "pointer",
    fontSize: 13,
    fontWeight: 500,
  },
  importBtn: {
    background: "none",
    color: "var(--havn-text-secondary)",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    padding: "8px 16px",
    cursor: "pointer",
    fontSize: 13,
  },
  cancelBtn: {
    background: "none",
    color: "var(--havn-text-secondary)",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    padding: "8px 16px",
    cursor: "pointer",
    fontSize: 13,
  },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 320px), 1fr))",
    gap: 16,
  },
  card: {
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius, 8px)",
    padding: 16,
    cursor: "pointer",
    transition: "border-color 0.15s, box-shadow 0.15s",
    position: "relative",
  },
  cardHeader: {
    display: "flex",
    alignItems: "flex-start",
    gap: 8,
    justifyContent: "space-between",
    marginBottom: 6,
  },
  // A name gets two lines before it is cut: one line hid the end of most names.
  cardName: {
    fontSize: 15,
    fontWeight: 600,
    lineHeight: 1.3,
    color: "var(--havn-text)",
    overflow: "hidden",
    display: "-webkit-box",
    WebkitLineClamp: 2,
    WebkitBoxOrient: "vertical",
    overflowWrap: "anywhere",
  },
  cardMenuBtn: {
    background: "none",
    border: "none",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 16,
    padding: "2px 6px",
    borderRadius: 4,
  },
  cardMenu: {
    position: "absolute",
    top: 40,
    right: 12,
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    padding: 4,
    zIndex: 100,
    minWidth: 100,
    boxShadow: "0 4px 12px rgba(0,0,0,0.2)",
  },
  cardMenuItem: {
    display: "block",
    width: "100%",
    background: "none",
    border: "none",
    color: "var(--havn-text)",
    cursor: "pointer",
    padding: "6px 10px",
    fontSize: 13,
    textAlign: "left",
    borderRadius: 4,
  },
  cardDesc: {
    fontSize: 13,
    color: "var(--havn-text-secondary)",
    marginBottom: 8,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  cardMeta: {
    display: "flex",
    justifyContent: "space-between",
    fontSize: 12,
    color: "var(--havn-text-secondary)",
    opacity: 0.7,
  },
  empty: {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    height: "60%",
    textAlign: "center",
  },
  dialog: {
    position: "fixed",
    inset: 0,
    background: "rgba(0,0,0,0.5)",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    zIndex: 1000,
  },
  dialogInner: {
    background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)",
    borderRadius: 10,
    padding: 24,
    width: 420,
    maxWidth: "90vw",
  },
  input: {
    width: "100%",
    padding: "8px 12px",
    border: "1px solid var(--havn-border)",
    borderRadius: 6,
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    color: "var(--havn-text)",
    fontSize: 14,
    outline: "none",
    boxSizing: "border-box",
  },
  templateChip: {
    background: "var(--havn-bg-secondary, var(--havn-bg))",
    border: "1px solid var(--havn-border)",
    borderRadius: 4,
    padding: "4px 10px",
    fontSize: 12,
    color: "var(--havn-text)",
    cursor: "pointer",
  },
};
