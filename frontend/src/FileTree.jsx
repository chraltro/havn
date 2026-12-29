import React, { useState, useMemo, useRef, useEffect } from "react";
import { schemaCompare } from "./schemaOrder";
import { isPythonModelPath } from "./modelFiles";
import { clickable } from "./a11y";
import Waiting from "./Waiting";
import { revealRow } from "./revealRow";
import Name, { FOLDS } from "./Name";

// Files under havn_packages/ come from `havn packages install` and are
// replaced wholesale by the next one, so the tree marks them and the editor
// warns before you spend an afternoon on an edit that will not survive.
const PACKAGES_DIR = "havn_packages";

export function packageOfPath(path) {
  const parts = (path || "").replace(/\\/g, "/").split("/").filter(Boolean);
  if (parts[0] !== PACKAGES_DIR) return null;
  return parts[1] || "";
}

function FileNode({ node, depth, onSelect, activeFile, onNewFile, onDeleteFile, onMoveFile }) {
  // Auto-expand directories that contain the active file
  const _af = activeFile?.replace(/\\/g, "/");
  const containsActive = _af && node.type === "dir" && node.children?.some(function check(n) {
    return n.path?.replace(/\\/g, "/") === _af || (n.children && n.children.some(check));
  });
  const [expanded, setExpanded] = useState(!!containsActive);

  // Expand when active file changes to be inside this dir
  useEffect(() => {
    if (containsActive && !expanded) setExpanded(true);
  }, [containsActive]);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [hovered, setHovered] = useState(false);
  // Keyboard focus on the row or its button: the row's action button (+ or ×)
  // shows for focus as it does for hover, so Tab never lands on an invisible
  // control.
  const [focusWithin, setFocusWithin] = useState(false);
  const showActions = hovered || focusWithin;
  const focusHandlers = {
    onFocus: () => setFocusWithin(true),
    onBlur: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setFocusWithin(false); },
  };
  const [dragOver, setDragOver] = useState(false);
  const activeRef = useRef(null);
  const isActive = activeFile && node.path && activeFile.replace(/\\/g, "/") === node.path.replace(/\\/g, "/");

  // Scroll into view when this node becomes active
  useEffect(() => {
    if (isActive) revealRow(activeRef.current);
  }, [isActive]);

  const pkg = node.package !== undefined && node.package !== null
    ? node.package
    : packageOfPath(node.path);
  const isPackage = pkg !== null;
  const packageTitle = isPackage
    ? `Installed package${pkg ? ` '${pkg}'` : ""}: havn packages install overwrites this`
    : undefined;

  if (node.type === "dir") {
    return (
      <div role="treeitem" aria-expanded={expanded} aria-label={node.name}>
        <div
          data-havn-file=""
          style={{
            ...styles.item,
            paddingLeft: 8 + depth * 16,
            background: dragOver ? "color-mix(in srgb, var(--havn-accent) 12%, transparent)" : "transparent",
          }}
          onClick={() => setExpanded(!expanded)}
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => setHovered(false)}
          {...focusHandlers}
          onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setDragOver(true); }}
          onDragLeave={(e) => { e.stopPropagation(); setDragOver(false); }}
          onDrop={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setDragOver(false);
            const srcPath = e.dataTransfer.getData("text/plain");
            if (srcPath && onMoveFile && !isPackage) {
              const fileName = srcPath.split("/").pop();
              const dest = `${node.path}/${fileName}`;
              if (dest !== srcPath) onMoveFile(srcPath, dest);
            }
          }}
        >
          <svg width="10" height="10" viewBox="0 0 10 10" style={{ ...styles.icon, transform: expanded ? "rotate(0deg)" : "rotate(-90deg)" }}>
            <path d="M2.5 3L5 6L7.5 3" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          {/* The keyboard stop for expanding the folder. It is the name rather
              than the whole row, because the row also holds the + button and
              a button inside a button would hide it from assistive tech. A
              click anywhere on the row still toggles, as before. */}
          <span
            style={{ ...styles.dirName, opacity: isPackage ? 0.65 : 1 }}
            {...clickable(() => setExpanded(!expanded))}
            aria-expanded={expanded}
          >{node.name}</span>
          {isPackage ? (
            <span style={styles.packageTag} title={packageTitle}>installed</span>
          ) : onNewFile && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                setExpanded(true);
                setCreating(true);
                setNewName("");
              }}
              style={{ ...styles.addBtn, opacity: showActions ? 1 : 0, pointerEvents: showActions ? "auto" : "none" }}
              title={`New file in ${node.name}/`}
              aria-label={`New file in ${node.name}`}
            >+</button>
          )}
        </div>
        {expanded && creating && (
          <div style={{ position: "relative" }}><div style={{ ...styles.newFileRow, paddingLeft: 24 + depth * 16 }}>
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="filename.sql"
              style={styles.newFileInput}
              autoFocus
              onKeyDown={(e) => {
                if (e.key === "Enter" && newName.trim()) {
                  onNewFile(`${node.path}/${newName.trim()}`);
                  setCreating(false);
                  setNewName("");
                }
                if (e.key === "Escape") { setCreating(false); setNewName(""); }
              }}
              onBlur={() => { setCreating(false); setNewName(""); }}
            />
          </div></div>
        )}
        {expanded &&
          [...(node.children || [])].sort((a, b) => {
            if (a.type !== b.type) return a.type === "dir" ? -1 : 1;
            if (a.type === "dir" && node.path === "transform") return schemaCompare(a.name, b.name);
            return 0;
          }).map((child) => (
            <FileNode
              key={child.path}
              node={child}
              depth={depth + 1}
              onSelect={onSelect}
              activeFile={activeFile}
              onNewFile={onNewFile}
              onDeleteFile={onDeleteFile}
              onMoveFile={onMoveFile}
            />
          ))}
      </div>
    );
  }

  // Enter or Space opens the file, like a click. The row keeps its treeitem
  // role, so only the key handling is taken from clickable().
  const { onKeyDown: openOnKey } = clickable(() => onSelect(node.path));
  const ext = node.name.split(".").pop();
  const iconColor =
    ext === "sql" ? "var(--havn-accent)" :
    ext === "py" ? "var(--havn-green)" :
    ext === "yml" || ext === "yaml" ? "var(--havn-yellow)" :
    ext === "dpnb" ? "var(--havn-purple)" :
    "var(--havn-text-secondary)";

  return (
    <div
      ref={isActive ? activeRef : undefined}
      data-havn-file=""
      role="treeitem"
      aria-selected={isActive}
      tabIndex={0}
      onKeyDown={openOnKey}
      title={packageTitle}
      draggable={!isPackage}
      onDragStart={(e) => {
        if (isPackage) { e.preventDefault(); return; }
        e.dataTransfer.setData("text/plain", node.path);
        e.dataTransfer.effectAllowed = "move";
      }}
      style={{
        ...styles.item,
        opacity: isPackage ? 0.7 : 1,
        paddingLeft: 8 + depth * 16,
        background: isActive ? "color-mix(in srgb, var(--havn-accent) 8%, var(--havn-bg-secondary))" : "transparent",
        borderLeft: isActive ? "2px solid var(--havn-accent)" : "2px solid transparent",
      }}
      onClick={() => onSelect(node.path)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      {...focusHandlers}
    >
      <span style={{ ...styles.dot, background: iconColor }} />
      <span style={isActive ? styles.activeFileName : styles.fileName}><Name>{node.name}</Name></span>
      {isPythonModelPath(node.path) && (
        // A Python model, as opposed to a helper module or a script: it is a
        // node in the DAG like the .sql files beside it.
        <span style={styles.modelTag} title="Python model: built by a function">ƒ</span>
      )}
      {onDeleteFile && !isPackage && (
        <button
          onClick={(e) => { e.stopPropagation(); onDeleteFile(node.path); }}
          style={{ ...styles.deleteBtn, opacity: showActions ? 1 : 0, pointerEvents: showActions ? "auto" : "none" }}
          title={`Delete ${node.name}`}
          aria-label={`Delete ${node.name}`}
        >&times;</button>
      )}
    </div>
  );
}

/**
 * Collect all file names (leaf nodes) in a tree, returning a Set of paths whose
 * file name matches the query (case-insensitive substring).
 */
function collectMatchingPaths(nodes, query) {
  const matches = new Set();
  const lower = query.toLowerCase();
  function walk(node) {
    if (node.type === "file") {
      if (node.name.toLowerCase().includes(lower)) {
        // Normalize backslashes to forward slashes for consistent path comparison
        matches.add((node.path || "").replace(/\\/g, "/"));
      }
    }
    if (node.children) node.children.forEach(walk);
  }
  nodes.forEach(walk);
  return matches;
}

/**
 * Given a set of matching file paths, return a set of all ancestor directory paths
 * that need to be visible (expanded) so the matching files are shown.
 */
function ancestorPaths(matchingPaths) {
  const ancestors = new Set();
  for (const p of matchingPaths) {
    // Handle both forward slashes and backslashes (Windows paths from API)
    const normalized = p.replace(/\\/g, "/");
    const parts = normalized.split("/");
    for (let i = 1; i < parts.length; i++) {
      ancestors.add(parts.slice(0, i).join("/"));
    }
  }
  return ancestors;
}

function FilteredFileNode({ node, depth, onSelect, activeFile, onNewFile, onDeleteFile, onMoveFile, matchingFiles, visibleDirs }) {
  const normalizedPath = (node.path || "").replace(/\\/g, "/");
  if (node.type === "file") {
    if (!matchingFiles.has(normalizedPath)) return null;
    return (
      <FileNode node={node} depth={depth} onSelect={onSelect} activeFile={activeFile} onNewFile={onNewFile} onDeleteFile={onDeleteFile} onMoveFile={onMoveFile} />
    );
  }
  // Directory: only show if it's an ancestor of a matching file
  if (!visibleDirs.has(normalizedPath)) return null;
  const children = [...(node.children || [])].sort((a, b) => {
    if (a.type !== b.type) return a.type === "dir" ? -1 : 1;
    if (a.type === "dir" && node.path === "transform") return schemaCompare(a.name, b.name);
    return 0;
  });
  return (
    <div>
      <div data-havn-file="" style={{ ...styles.item, paddingLeft: 8 + depth * 16 }}>
        <svg width="10" height="10" viewBox="0 0 10 10" style={{ ...styles.icon, transform: "rotate(0deg)" }}>
          <path d="M2.5 3L5 6L7.5 3" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span style={styles.dirName}>{node.name}</span>
      </div>
      {children.map((child) => (
        <FilteredFileNode
          key={child.path}
          node={child}
          depth={depth + 1}
          onSelect={onSelect}
          activeFile={activeFile}
          onNewFile={onNewFile}
          onDeleteFile={onDeleteFile}
          onMoveFile={onMoveFile}
          matchingFiles={matchingFiles}
          visibleDirs={visibleDirs}
        />
      ))}
    </div>
  );
}

export default function FileTree({ files, waiting, failed, onSelect, activeFile, onNewFile, onDeleteFile, onMoveFile, filter: externalFilter }) {
  // Support both external filter (from sidebar) and internal filter (standalone)
  const [internalFilter, setInternalFilter] = useState("");
  const filter = externalFilter !== undefined ? externalFilter : internalFilter;

  const matchingFiles = useMemo(() => filter.trim() ? collectMatchingPaths(files, filter.trim()) : null, [files, filter]);
  const visibleDirs = useMemo(() => matchingFiles ? ancestorPaths(matchingFiles) : null, [matchingFiles]);

  const isFiltering = filter.trim().length > 0;

  return (
    <div role="tree" aria-label="Project files">
      {externalFilter === undefined && (
        <div style={styles.filterRow}>
          <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="var(--havn-text-dim)" strokeWidth="1.5" style={{ flexShrink: 0 }}>
            <circle cx="6.5" cy="6.5" r="5"/>
            <path d="M10.5 10.5L14.5 14.5"/>
          </svg>
          <input
            value={internalFilter}
            onChange={(e) => setInternalFilter(e.target.value)}
            placeholder="Filter files..."
            style={styles.filterInput}
            aria-label="Filter files"
          />
          {internalFilter && (
            <button onClick={() => setInternalFilter("")} style={styles.filterClear} title="Clear filter" aria-label="Clear filter">&times;</button>
          )}
        </div>
      )}
      {files.length === 0 && waiting && <div style={styles.empty}><Waiting label="Loading files" /></div>}
      {files.length === 0 && !isFiltering && !waiting && !failed && (
        <div style={styles.empty}>No files found</div>
      )}
      {isFiltering && matchingFiles && matchingFiles.size === 0 && (
        <div style={styles.empty}>No files matching '{filter}'</div>
      )}
      {isFiltering && matchingFiles && visibleDirs ? (
        files.map((f) => (
          <FilteredFileNode
            key={f.path}
            node={f}
            depth={0}
            onSelect={onSelect}
            activeFile={activeFile}
            onNewFile={onNewFile}
            onDeleteFile={onDeleteFile}
            onMoveFile={onMoveFile}
            matchingFiles={matchingFiles}
            visibleDirs={visibleDirs}
          />
        ))
      ) : (
        !isFiltering && files.map((f) => (
          <FileNode key={f.path} node={f} depth={0} onSelect={onSelect} activeFile={activeFile} onNewFile={onNewFile} onDeleteFile={onDeleteFile} onMoveFile={onMoveFile} />
        ))
      )}
    </div>
  );
}

const styles = {
  filterRow: { display: "flex", alignItems: "center", gap: "6px", padding: "4px 8px", margin: "4px 4px 2px" },
  filterInput: { flex: 1, padding: "3px 6px", background: "var(--havn-bg)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none", minWidth: 0 },
  filterClear: { background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", padding: "0 2px", lineHeight: 1, flexShrink: 0 },
  item: { display: "flex", alignItems: "center", gap: "6px", padding: "5px 8px", cursor: "pointer", fontSize: "12px", margin: "0 4px", borderRadius: "var(--havn-radius)" },
  modelTag: { fontSize: "9px", fontFamily: "var(--havn-font-mono)", color: "var(--havn-green)", border: "1px solid color-mix(in srgb, var(--havn-green) 40%, transparent)", borderRadius: "3px", padding: "0 3px", lineHeight: "13px", flexShrink: 0 },
  icon: { fontSize: "10px", color: "var(--havn-text-dim)", width: "12px", display: "inline-flex", alignItems: "center", justifyContent: "center", transition: "transform 0.12s ease", flexShrink: 0 },
  dirName: { ...FOLDS, color: "var(--havn-text)", fontWeight: 600, fontFamily: "var(--havn-font-mono)", fontSize: "11px", letterSpacing: "0.01em", textTransform: "lowercase" },
  addBtn: { margin: "-4px -4px -4px auto", width: "28px", height: "26px", background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "14px", lineHeight: "18px", textAlign: "center", padding: 0, flexShrink: 0, borderRadius: "var(--havn-radius)", transition: "color 0.1s ease" },
  // Over the first row and not above it: the rows below stay where they are when the box comes and goes.
  // As high as a row, so that the one under it does not stick out.
  newFileRow: { position: "absolute", top: 0, left: 0, right: 0, zIndex: 1, minHeight: 27, boxSizing: "border-box", alignItems: "center", display: "flex", padding: "2px 8px 4px", margin: "0 4px", background: "var(--havn-bg)" },
  newFileInput: { flex: 1, minWidth: 0, padding: "3px 6px", background: "var(--havn-bg)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none" },
  fileName: { ...FOLDS, color: "var(--havn-text-secondary)", fontFamily: "var(--havn-font-mono)", fontSize: "11.5px", letterSpacing: "0.005em" },
  activeFileName: { ...FOLDS, color: "var(--havn-text)", fontWeight: 500, fontFamily: "var(--havn-font-mono)", fontSize: "11.5px", letterSpacing: "0.005em" },
  dot: { width: "5px", height: "5px", borderRadius: "50%", flexShrink: 0 },
  deleteBtn: { marginLeft: "auto", width: "18px", height: "18px", background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", lineHeight: "18px", textAlign: "center", padding: 0, flexShrink: 0, borderRadius: "var(--havn-radius)", transition: "color 0.1s ease" },
  packageTag: { marginLeft: "auto", color: "var(--havn-text-dim)", fontFamily: "var(--havn-font-mono)", fontSize: "9px", letterSpacing: "0.04em", textTransform: "uppercase", flexShrink: 0 },
  empty: { padding: "16px 12px", color: "var(--havn-text-dim)", fontSize: "11px", textAlign: "center", fontFamily: "var(--havn-font-mono)" },
};
