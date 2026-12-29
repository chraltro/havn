import React from "react";
import EnvironmentSwitcher from "../EnvironmentSwitcher";
import { styles } from "./styles";
import { PipelineMenu } from "./PipelineMenu";
import { SimpleViewLink } from "./SimpleViewLink";
import usePhone from "../usePhone";
import { useCan } from "../AuthContext";
import { tabName } from "../navigation";

/** Top bar: where you are, the omnibox, run status, actions, environment, user. */
export function AppHeader({
  currentUser, handleLogout, running, cancelPipeline, runContracts, runPipeline, handleBranchChange,
  showConfirm, activeTab, currentSectionDef, subTabs, recentStatus, setPaletteOpen, steps,
  rememberFocusForPalette, handleRunLintWithReload, navigateToTab,
}) {
  const phone = usePhone();
  const can = useCan();
  return (
    <header className="havn-header" style={styles.header} role="banner">
      {phone && <SimpleViewLink className="havn-simple-link" />}
      <span className="havn-crumb" style={styles.crumb}>
        {currentSectionDef?.label || "Home"}
        {subTabs.length > 0 && <span style={{ color: "var(--havn-text-dim)" }}> / </span>}
        {subTabs.length > 0 && <b style={styles.crumbTab}>{tabName(activeTab)}</b>}
      </span>

      {/* Omnibox: opens the command palette, which searches models, tables,
          files and commands. */}
      <button
        type="button"
        onClick={() => { rememberFocusForPalette(); setPaletteOpen(true); }}
        className="havn-omnibox"
        style={styles.omnibox}
        aria-label="Search models, tables, files, dashboards and commands"
        aria-keyshortcuts="Control+K Meta+K"
        data-havn-guide="omnibox"
      >
        <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
          <circle cx="6.5" cy="6.5" r="5"/><path d="M10.5 10.5L14.5 14.5"/>
        </svg>
        <span className="havn-omnibox-text" style={styles.omniboxText}>{phone ? "Search" : "Jump to anything by its name…"}</span>
        <kbd className="havn-omnibox-kbd" style={styles.omniboxKbd}>{/Mac|iPhone|iPad/.test(navigator.platform || "") ? "\u2318K" : "Ctrl K"}</kbd>
      </button>

      {/* Run status indicator */}
      {running && (
        <div style={{ display: "flex", alignItems: "center", gap: "6px", flexShrink: 0 }}>
          <div style={{
            width: 8, height: 8, borderRadius: "50%",
            background: "var(--havn-accent)",
            animation: "havn-pulse 1.5s ease-in-out infinite",
          }} />
          <span className="havn-wide-only" style={{ fontSize: "11px", color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font-mono)" }}>
            Running...
          </span>
        </div>
      )}
      {!running && recentStatus && (
        <div style={{ display: "flex", alignItems: "center", gap: "6px", flexShrink: 0 }}>
          <span style={{ fontSize: "12px" }}>{recentStatus === "success" ? "\u2713" : "\u2717"}</span>
          <span style={{
            fontSize: "11px",
            fontFamily: "var(--havn-font-mono)",
            color: recentStatus === "success" ? "var(--havn-green)" : "var(--havn-red)",
          }}>
            {recentStatus === "success" ? "Done" : "Failed"}
          </span>
        </div>
      )}

      {/* Right side: run menu + new + env + user */}
      <div className="havn-header-right" style={styles.headerRight} data-havn-guide="actions">
        {can("execute") && (
          <PipelineMenu
            running={running}
            steps={steps}
            onRunPipeline={runPipeline}
            onLint={handleRunLintWithReload}
            onContracts={runContracts}
            onCancel={cancelPipeline}
          />
        )}
        <EnvironmentSwitcher showConfirm={showConfirm} onBranchChange={handleBranchChange} />
        {currentUser && (
          <div className="havn-userinfo" style={styles.userInfo}>
            <button type="button" style={styles.userName} onClick={() => navigateToTab("Settings:password")} title="Your password and settings">
              {currentUser.display_name || currentUser.username}
            </button>
            <span style={styles.userRole}>{currentUser.role}</span>
            {currentUser.username !== "local" && (
              <button onClick={handleLogout} style={styles.logoutBtn} aria-label="Logout">Logout</button>
            )}
          </div>
        )}
      </div>
    </header>
  );
}
