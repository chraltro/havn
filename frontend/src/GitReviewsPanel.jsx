import { Suspense, useState, useEffect } from "react";
import GitPanel from "./GitPanel";
import { together } from "./parts";
import Waiting from "./Waiting";

const { Reviews } = together;

/**
 * Build -> Git tab wrapper that exposes two sub-tabs:
 *   - Status: the existing GitPanel (branch, changes, commits, branches, stash)
 *   - Reviews: the pull request system (ReviewsPanel)
 *
 * Matches the Observe -> Quality sub-tab pattern so users have one consistent
 * place for everything git/PR-related.
 */
export default function GitReviewsPanel({ showConfirm, onNavigate }) {
  const [sub, setSub] = useState("status");
  // navigateToTab("Git:Reviews") (e.g. Ship's "New change") opens a sub-tab.
  useEffect(() => {
    const handler = (e) => {
      if (e.detail?.tab !== "Git") return;
      const want = (e.detail.subTab || "").toLowerCase();
      if (want === "reviews" || want === "status") setSub(want);
    };
    window.addEventListener("havn-subtab", handler);
    return () => window.removeEventListener("havn-subtab", handler);
  }, []);
  return (
    <div style={styles.container}>
      {Reviews && <div className="havn-tabs" style={styles.tabBar}>
        {[
          { id: "status", label: "Status" },
          { id: "reviews", label: "Reviews" },
        ].map((t) => (
          <button
            aria-pressed={sub === t.id}
            key={t.id}
            type="button"
            style={{ ...styles.tab, ...(sub === t.id ? styles.tabActive : {}) }}
            onClick={() => setSub(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>}
      <div style={styles.content}>
        {sub === "status" && <GitPanel showConfirm={showConfirm} />}
        {sub === "reviews" && <Suspense fallback={<Waiting label="Loading" />}><Reviews onNavigate={onNavigate} /></Suspense>}
      </div>
    </div>
  );
}

const styles = {
  container: {
    height: "100%",
    display: "flex",
    flexDirection: "column",
    background: "var(--havn-bg)",
    overflow: "hidden",
  },
  tabBar: {
    display: "flex",
    gap: 0,
    padding: "0 12px",
    borderBottom: "1px solid var(--havn-border)",
    flexShrink: 0,
    background: "var(--havn-bg)",
  },
  tab: {
    padding: "10px 20px",
    background: "none",
    border: "none",
    borderBottom: "2px solid transparent",
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: 13,
    userSelect: "none",
  },
  tabActive: {
    color: "var(--havn-text)",
    borderBottom: "2px solid var(--havn-accent)",
  },
  content: {
    flex: 1,
    overflow: "hidden",
    display: "flex",
    flexDirection: "column",
  },
};
