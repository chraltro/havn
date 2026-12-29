import React from "react";
import { SCHEMA_COLORS } from "./colors";
import { styles } from "./styles";
import { useCan } from "../AuthContext";

/** Where the selector grammar is written down, for the input's tooltip. */
const SELECTOR_HELP =
  "Graph selector: +x, x+, +x+, n+x, @x, 'gold.fct_*', tag:daily, path:, "
  + "config.<key>:, package:, state:modified+. "
  + "Grammar: docs/transforms.md#selecting-models";

export function DagToolbar({
  dag, dagSearch, setDagSearch, setSelectedNode, selector, setSelector, selectorMatches,
  selectorError, previewing, runSelection, rewindMode, setRewindMode, handlePreviewSelector,
  clearSelector,
}) {
  const can = useCan();
  return (
    <div className="havn-dag-head" style={styles.header}>
      <div className="havn-dag-controls" style={styles.headerControls}>
        {!rewindMode && (
          <div className="havn-dag-legend" style={styles.legend}>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.import }} />imported
            </span>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.ingest }} />ingest
            </span>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.landing }} />landing
            </span>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.bronze }} />bronze
            </span>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.silver }} />silver
            </span>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.gold }} />gold
            </span>
            <span style={styles.legendItem}>
              <span style={{ ...styles.legendDot, background: SCHEMA_COLORS.seed }} />seed
            </span>
            {dag?.nodes?.some((n) => n.language === "python") && (
              <span style={styles.legendItem} title="Built by a Python function (transform/**/*.py)">
                <span style={{ color: "var(--havn-green)", fontFamily: "var(--havn-font-mono)", fontWeight: 700, fontSize: "10px" }}>python</span>model
              </span>
            )}
          </div>
        )}
        {!rewindMode && (
          <div className="havn-dag-search" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input
              value={dagSearch}
              onChange={(e) => setDagSearch(e.target.value)}
              placeholder="Search models..."
              style={{ padding: "3px 8px", background: "var(--havn-bg)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none", width: 140 }}
            />
            {dagSearch && <button onClick={() => setDagSearch("")} aria-label="Clear search" title="Clear search" style={{ background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", padding: 0, lineHeight: 1 }}>&times;</button>}
          </div>
        )}
        {!rewindMode && (
          <div className="havn-dag-selector" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input
              value={selector}
              onChange={(e) => setSelector(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") handlePreviewSelector(); }}
              placeholder="+orders, tag:daily"
              title={SELECTOR_HELP}
              aria-label="Graph selector"
              data-testid="dag-selector-input"
              style={{ padding: "3px 8px", background: "var(--havn-bg)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "11px", fontFamily: "var(--havn-font-mono)", outline: "none", width: 230 }}
            />
            <button
              onClick={handlePreviewSelector}
              disabled={!selector.trim() || previewing}
              style={styles.selectorBtn}
              title={SELECTOR_HELP}
            >
              {previewing ? "…" : "Preview"}
            </button>
            {can("execute") && (
              <button
                onClick={() => runSelection(selector.trim())}
                disabled={!selector.trim()}
                style={styles.selectorBtn}
                title="Run havn transform with this selector as its target"
              >
                Run selection
              </button>
            )}
            {selectorMatches && (
              <span style={styles.selectorCount} data-testid="dag-selector-count">
                {selectorMatches.size} matched
                <button onClick={clearSelector} style={{ background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", padding: "0 0 0 4px", lineHeight: 1 }} aria-label="Clear selector preview">&times;</button>
              </span>
            )}
            {selectorError && (
              <span style={styles.selectorError} data-testid="dag-selector-error" role="alert" title={selectorError}>{selectorError}</span>
            )}
          </div>
        )}
        <button
          onClick={() => { setRewindMode(!rewindMode); setSelectedNode(null); }}
          style={{
            ...styles.rewindBtn,
            background: rewindMode ? "var(--havn-accent, #3ECFB4)" : "transparent",
            color: rewindMode ? "var(--havn-on-accent)" : "var(--havn-text-secondary)",
          }}
        >
          Rewind
        </button>
      </div>
    </div>
  );
}
