import React from "react";
import FileTree from "../FileTree";
import { preloadAll } from "../lazyLoad";
import { NewModelDialog } from "./pages";
import { styles } from "./styles";
import { useCan } from "../AuthContext";
import { SidebarLoadError, SchemaTree } from "./SchemaTree";

/** The files and tables next to every page that uses them. */
export function Sidebar({
  tables, files, loadErrors, known, refreshAll, sidebarFilter, setSidebarFilter, activeTab, selectedTable,
  sidebarWidth, setShowNewDialog, activeFile, openFile, createFile, deleteFile, moveFile,
  handleSelectTable, open = false, onClose,
}) {
  const can = useCan();
  return (
    <aside className={open ? "havn-sidebar havn-sidebar-open" : "havn-sidebar"} style={{ ...styles.sidebar, width: sidebarWidth }} data-havn-guide="sidebar" role="navigation" aria-label="File browser">
      {open && (
        <div className="havn-more-head">
          <h2>Files and tables</h2>
          <button type="button" onClick={onClose}>Close</button>
        </div>
      )}
      <div style={{ padding: "6px 8px", borderBottom: "1px solid var(--havn-border)" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="var(--havn-text-dim)" strokeWidth="1.5" style={{ flexShrink: 0 }}>
            <circle cx="6.5" cy="6.5" r="5"/><path d="M10.5 10.5L14.5 14.5"/>
          </svg>
          <input
            value={sidebarFilter}
            onChange={(e) => setSidebarFilter(e.target.value)}
            placeholder={activeTab === "Query" ? "Filter files..." : "Filter files & tables..."}
            style={{ flex: 1, padding: "4px 8px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none", minWidth: 0 }}
            aria-label="Filter files and tables"
          />
          {sidebarFilter && (
            <button onClick={() => setSidebarFilter("")} style={{ background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", padding: "0 2px", lineHeight: 1 }} aria-label="Clear filter">&times;</button>
          )}
          <button onClick={refreshAll} style={styles.sidebarRefreshBtn} title="Refresh files &amp; tables" aria-label="Refresh files and tables">&#x21BB;</button>
        </div>
      </div>
      <div style={styles.sidebarPane} data-havn-guide="files-pane">
        <div style={styles.sidebarSectionHeader}>
          <span>FILES</span>
          {can("write") && (
            <button onClick={() => setShowNewDialog(true)} onMouseEnter={() => preloadAll([NewModelDialog])} onFocus={() => preloadAll([NewModelDialog])} style={styles.sidebarNewBtn} title="Create new file" aria-label="Create new file">+</button>
          )}
        </div>
        <div style={styles.sidebarPaneContent} data-havn-list="">
          {loadErrors.files && <SidebarLoadError message={loadErrors.files} what="files" onRetry={refreshAll} />}
          <FileTree waiting={!known.files} failed={!!loadErrors.files} files={files} onSelect={openFile} activeFile={activeFile} onNewFile={can("write") ? createFile : null} onDeleteFile={can("write") ? deleteFile : null} onMoveFile={can("write") ? moveFile : null} filter={sidebarFilter} />
        </div>
      </div>
      {/* The Query page has its own table list (click to insert, columns,
          masking marks), so a second tree here only competes with it. */}
      {activeTab !== "Query" && (
        <>
          <div style={styles.sidebarDivider} />
          <div style={styles.sidebarPane} data-havn-guide="tables-pane">
            <div style={styles.sidebarSectionHeader}>TABLES</div>
            <div style={styles.sidebarPaneContent} data-havn-list="">
              {loadErrors.tables && <SidebarLoadError message={loadErrors.tables} what="tables" onRetry={refreshAll} />}
              <SchemaTree
                loadFailed={!!loadErrors.tables}
                waiting={!known.tables}
                tables={tables}
                selectedTable={selectedTable}
                onSelectTable={handleSelectTable}
                filter={sidebarFilter}
              />
            </div>
          </div>
        </>
      )}
    </aside>
  );
}
