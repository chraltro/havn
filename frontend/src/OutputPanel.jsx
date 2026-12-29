import { many } from "./plural";
import React, { useEffect, useRef, useMemo } from "react";
import { clickable } from "./a11y";

// Match file:line:col at start of message (lint output, e.g. "transform\silver\foo.sql:19:20 ...")
const FILE_LINE_RE = /^([\w./\\-]+\.\w+):(\d+):(\d+)/;
// Match identifier with a dot followed by ": " (model or script reference, e.g. "silver.earthquake_daily: skipped")
const REF_RE = /^([\w/\\-]+\.[\w./\\-]+): /;
// Match schema.model_name in pipeline output (e.g. "Building silver.fct_events...")
const SCHEMA_MODEL_RE = /\b((?:bronze|silver|gold)\.\w+)/g;

// A file or model name in the output: a mouse click or Enter/Space opens it.
function linkProps(open, label) {
  return { onClick: open, title: label, ...clickable(open, label) };
}

function renderMessage(message, style, onOpenFile) {
  if (!onOpenFile) return <span style={style}>{message}</span>;

  // Try file:line:col first (lint output)
  const lineMatch = message.match(FILE_LINE_RE);
  if (lineMatch) {
    const [fullMatch, filePath, lineStr, colStr] = lineMatch;
    const line = parseInt(lineStr, 10);
    const col = parseInt(colStr, 10);
    const rest = message.slice(fullMatch.length);
    return (
      <span style={style}>
        <span
          style={styles.fileLink}
          {...linkProps(() => onOpenFile(filePath, line, col), `Open ${filePath} at line ${line}`)}
          onMouseEnter={(e) => { e.currentTarget.style.color = "var(--havn-accent)"; e.currentTarget.style.textDecoration = "underline"; }}
          onMouseLeave={(e) => { e.currentTarget.style.color = ""; e.currentTarget.style.textDecoration = ""; }}
        >
          {fullMatch}
        </span>
        {rest}
      </span>
    );
  }

  // Try identifier: status (model or script reference)
  const refMatch = message.match(REF_RE);
  if (refMatch) {
    const ref = refMatch[1];
    const rest = message.slice(ref.length);
    return (
      <span style={style}>
        <span
          style={styles.fileLink}
          {...linkProps(() => onOpenFile(ref, 1, 1), `Open ${ref}`)}
          onMouseEnter={(e) => { e.currentTarget.style.color = "var(--havn-accent)"; e.currentTarget.style.textDecoration = "underline"; }}
          onMouseLeave={(e) => { e.currentTarget.style.color = ""; e.currentTarget.style.textDecoration = ""; }}
        >
          {ref}
        </span>
        {rest}
      </span>
    );
  }

  // Try schema.model_name references (e.g. "Building silver.fct_events...")
  {
    const schemaParts = [];
    let lastIdx = 0;
    let sm;
    const re = new RegExp(SCHEMA_MODEL_RE.source, "g");
    while ((sm = re.exec(message)) !== null) {
      if (sm.index > lastIdx) schemaParts.push({ text: message.slice(lastIdx, sm.index) });
      schemaParts.push({ text: sm[1], isSchemaModel: true });
      lastIdx = sm.index + sm[0].length;
    }
    if (schemaParts.length > 0) {
      if (lastIdx < message.length) schemaParts.push({ text: message.slice(lastIdx) });
      return (
        <span style={style}>
          {schemaParts.map((p, i) => p.isSchemaModel ? (
            <span
              key={i}
              style={styles.fileLink}
              {...linkProps(() => {
                const [schema, model] = p.text.split(".");
                onOpenFile(`transform/${schema}/${model}.sql`, 1, 1);
              }, `Open transform/${p.text.replace(".", "/")}.sql`)}
              onMouseEnter={(e) => { e.currentTarget.style.color = "var(--havn-accent)"; e.currentTarget.style.textDecoration = "underline"; }}
              onMouseLeave={(e) => { e.currentTarget.style.color = ""; e.currentTarget.style.textDecoration = ""; }}
            >
              {p.text}
            </span>
          ) : p.text)}
        </span>
      );
    }
  }

  // Try inline file paths anywhere in the message (e.g. "Exported 31 rows to output/file.csv").
  // One that starts at the root of the disk is outside the project and cannot be opened here.
  // A Python traceback names the line after the path.
  const INLINE_PATH_RE = /(?<![\w./\\:-])([\w-]+[/\\][\w./\\-]+\.\w+)(?=", line (\d+)|)/g;
  const parts = [];
  let lastIndex = 0;
  let m;
  while ((m = INLINE_PATH_RE.exec(message)) !== null) {
    if (m.index > lastIndex) parts.push({ text: message.slice(lastIndex, m.index) });
    parts.push({ text: m[1], isLink: true, line: Number(m[2]) || 1 });
    lastIndex = m.index + m[0].length;
  }
  if (parts.length > 0) {
    if (lastIndex < message.length) parts.push({ text: message.slice(lastIndex) });
    return (
      <span style={style}>
        {parts.map((p, i) => p.isLink ? (
          <span
            key={i}
            style={styles.fileLink}
            {...linkProps(() => onOpenFile(p.text, p.line, 1), `Open ${p.text}`)}
            onMouseEnter={(e) => { e.currentTarget.style.color = "var(--havn-accent)"; e.currentTarget.style.textDecoration = "underline"; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = ""; e.currentTarget.style.textDecoration = ""; }}
          >
            {p.text}
          </span>
        ) : p.text)}
      </span>
    );
  }

  return <span style={style}>{message}</span>;
}

// Extract active task names from output messages
const START_RE = /(?:Ingesting|Building|Exporting) (.+)\.\.\./;
const END_RE = /(?:Ingested|Built|Skipped|Failed) ([^\s]+)/;

export default function OutputPanel({ output, onClear, height = 80, onOpenFile, running, progress, collapsed, onToggleCollapse, tip }) {
  const endRef = useRef(null);
  const last = output[output.length - 1];

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [output]);

  // Compute in-flight tasks from output messages
  const activeTasks = useMemo(() => {
    if (!running) return [];
    const started = new Set();
    const finished = new Set();
    for (const entry of output) {
      const msg = entry.message || "";
      const sm = msg.match(START_RE);
      if (sm) started.add(sm[1]);
      const em = msg.match(END_RE);
      if (em) finished.add(em[1]);
    }
    return [...started].filter(t => !finished.has(t));
  }, [output, running]);

  const pctText = running && progress > 0 && progress < 1 ? `${Math.round(progress * 100)}%` : "";

  return (
    <div className="havn-output" data-collapsed={collapsed ? "true" : undefined} style={{ ...styles.container, height }} role="region" aria-label="Output">
      <div className="havn-output-head" style={styles.header}>
        <button onClick={onToggleCollapse} style={styles.collapseBtn} aria-label={collapsed ? "Expand output" : "Collapse output"}>
          {collapsed ? "\u25B2" : "\u25BC"}
        </button>
        <span style={styles.headerTitle}>Output</span>
        {running && <span style={styles.runningBadge} aria-live="polite">{pctText || "running"}</span>}
        {collapsed && last ? (
          <span className="havn-output-last" title={last.message} style={{ ...styles.last, color: (typeStyles[last.type] || typeStyles.info).color }}>{last.message}</span>
        ) : (
          <span style={styles.count}>{output.length > 0 ? many(output.length, "entry") : ""}</span>
        )}
        {/* In the line that is there already: one of its own moved the buttons above it. */}
        {tip}
        <button onClick={onClear} style={styles.clearBtn} aria-label="Clear output">
          Clear
        </button>
      </div>
      {!collapsed && <div style={styles.room}><div style={styles.log} role="log" aria-live="polite">
        {output.length === 0 && (
          <div style={styles.placeholder}>Run a script or transform to see output here.</div>
        )}
        {output.map((entry, i) => (
          <div key={i} style={styles.entry}>
            <span style={styles.ts}>{entry.ts}</span>
            <span style={{
              ...styles.indicator,
              background: entry.type === "error" ? "var(--havn-red)"
                : entry.type === "warn" ? "var(--havn-yellow)"
                : entry.type === "success" ? "var(--havn-accent)"
                : "var(--havn-accent)",
            }} />
            {renderMessage(entry.message.trimEnd(), { ...(typeStyles[entry.type] || typeStyles.info), whiteSpace: "pre-wrap", minWidth: 0, overflowWrap: "anywhere" }, onOpenFile)}
          </div>
        ))}
        {running && activeTasks.length > 0 && (
          <div style={styles.statusLine}>
            <span style={styles.statusSpinner} />
            <span>Waiting for {activeTasks.length === 1 ? activeTasks[0] : `${activeTasks.length} tasks`}</span>
            {activeTasks.length > 1 && activeTasks.length <= 4 && (
              <span style={styles.statusDetail}>{activeTasks.join(", ")}</span>
            )}
          </div>
        )}
        {running && activeTasks.length === 0 && output.length > 0 && (
          <div style={styles.statusLine}>
            <span style={styles.statusSpinner} />
            <span>Running...</span>
          </div>
        )}
        <div ref={endRef} />
      </div></div>}
    </div>
  );
}

const typeStyles = {
  info: { color: "var(--havn-text)" },
  success: { color: "var(--havn-accent)" },
  error: { color: "var(--havn-red)" },
  warn: { color: "var(--havn-yellow)" },
  log: { color: "var(--havn-text-secondary)" },
};

// Whole lines only: the first one was cut through the middle.
const WHOLE_LINES = "round(down, 100%, 20px)";
const styles = {
  container: { borderTop: "1px solid var(--havn-border)", display: "flex", flexDirection: "column", background: "var(--havn-bg-tertiary)" },
  header: { display: "flex", alignItems: "center", gap: "8px", padding: "4px 12px", fontSize: "12px", fontWeight: "600", color: "var(--havn-text-secondary)", borderBottom: "1px solid var(--havn-border)" },
  headerTitle: { fontSize: "11px", textTransform: "uppercase", letterSpacing: "0.5px" },
  count: { fontSize: "10px", color: "var(--havn-text-dim)", flex: 1 },
  last: { flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: 400, fontSize: "11.5px" },
  clearBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px" },
  collapseBtn: { background: "none", border: "none", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "9px", padding: "0 2px", lineHeight: 1 },
  room: { flex: 1, minHeight: 0, padding: "4px 0" },
  log: { height: globalThis.CSS?.supports?.("height", WHOLE_LINES) ? WHOLE_LINES : "100%", overflow: "auto", padding: "0 12px", fontFamily: "var(--havn-font-mono)", fontSize: "12px", lineHeight: "20px" },
  placeholder: { color: "var(--havn-text-dim)", padding: "8px 0", fontSize: "12px" },
  entry: { display: "flex", gap: "8px", alignItems: "baseline" },
  ts: { color: "var(--havn-text-dim)", flexShrink: 0, fontSize: "11px" },
  indicator: { width: "4px", height: "4px", borderRadius: "50%", flexShrink: 0, marginTop: "2px" },
  fileLink: { cursor: "pointer", transition: "color 0.15s" },
  runningBadge: { fontSize: "10px", padding: "1px 6px", borderRadius: "4px", background: "color-mix(in srgb, var(--havn-accent) 15%, transparent)", color: "var(--havn-accent)", fontWeight: 600, letterSpacing: "0.3px" },
  statusLine: { display: "flex", gap: "8px", alignItems: "center", color: "var(--havn-text-dim)", fontSize: "12px" },
  statusSpinner: { width: "8px", height: "8px", borderRadius: "50%", border: "2px solid var(--havn-accent)", borderTopColor: "transparent", animation: "havn-spin 0.8s linear infinite", flexShrink: 0 },
  statusDetail: { color: "var(--havn-text-dim)", fontSize: "11px" },
};
