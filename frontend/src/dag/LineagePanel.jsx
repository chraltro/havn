import React from "react";
import { styles } from "./styles";
import { HeldNotice } from "./HeldNotice";
import { UseList, useUsedBy } from "../UsedBy";
import Name from "../Name";

export function LineagePanel({
  onOpenFile, dag, selectedNode, setSelectedNode, columnLineage, highlightedColumn,
  setHighlightedColumn, held, onReleased,
}) {
  const kind = dag?.nodes?.find((n) => n.id === selectedNode)?.type;
  const used = useUsedBy(["exposure", "ingest", "export"].includes(kind) ? [] : [selectedNode]);
  return (
    <div className="havn-dag-detail" style={styles.lineagePanel}>
      <div style={styles.lineagePanelHeader}>
        <span style={styles.lineagePanelTitle}><Name>{selectedNode}</Name></span>
        <div style={{ display: "flex", gap: 4 }}>
          {dag?.nodes?.find(n => n.id === selectedNode)?.path && (
            <button onClick={() => onOpenFile(dag.nodes.find(n => n.id === selectedNode).path)} style={styles.lineageOpenBtn}>Open</button>
          )}
          <button onClick={() => { setSelectedNode(null); setHighlightedColumn(null); }} style={styles.lineageCloseBtn} aria-label="Close lineage details" title="Close">&times;</button>
        </div>
      </div>
      <HeldNotice model={selectedNode} held={held} onReleased={onReleased} />
      {used?.uses.length > 0 && (
        <>
          <div style={styles.lineagePanelLabel}>Used by</div>
          <div style={{ ...styles.lineagePanelBody, flex: "0 1 auto", padding: "4px 12px" }}><UseList uses={used.uses} onOpenFile={onOpenFile} /></div>
        </>
      )}
      <div style={styles.lineagePanelLabel}>Column Lineage</div>
      <div style={styles.lineagePanelBody}>
        {Object.keys(columnLineage.columns || {}).length === 0 && (
          <div style={styles.lineageEmpty}>No column lineage data available</div>
        )}
        {Object.entries(columnLineage.columns || {}).map(([col, sources]) => (
          <div key={col}>
            <button
              aria-pressed={highlightedColumn === col}
              onClick={() => setHighlightedColumn(highlightedColumn === col ? null : col)}
              style={{
                ...styles.lineageColBtn,
                background: highlightedColumn === col ? "color-mix(in srgb, var(--havn-purple) 15%, transparent)" : "none",
                color: highlightedColumn === col ? "var(--havn-purple)" : "var(--havn-text)",
                borderLeft: highlightedColumn === col ? "2px solid var(--havn-purple)" : "2px solid transparent",
              }}
            >
              {col}
              <span style={styles.lineageColArrow}>{highlightedColumn === col ? "\u25BC" : "\u25B8"}</span>
            </button>
            {highlightedColumn === col && sources.length > 0 && (
              <div style={styles.lineageSources}>
                {sources.map((s, i) => (
                  <div key={i} style={styles.lineageSourceRow}>
                    <span style={styles.lineageSourceArrow}>&larr;</span>
                    <span style={styles.lineageSourceTable}>{s.source_table}</span>
                    <span style={styles.lineageSourceDot}>.</span>
                    <span style={styles.lineageSourceCol}>{s.source_column}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
