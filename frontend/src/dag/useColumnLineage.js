import { useState, useEffect } from "react";
import { api } from "../api";

/** Column lineage of the selected node, and the edges that carry the highlighted column. */
export function useColumnLineage({ dag, selectedNode, rewindMode }) {
  // Column lineage state
  const [columnLineage, setColumnLineage] = useState(null); // {model, columns, depends_on}
  const [highlightedColumn, setHighlightedColumn] = useState(null); // column name being traced
  const [columnEdgeSet, setColumnEdgeSet] = useState(null); // Set of "source|target" edge keys
  const [allLineage, setAllLineage] = useState(null); // cached result of getAllLineage

  // Fetch column lineage when a node is selected (non-rewind mode)
  useEffect(() => {
    if (!selectedNode || rewindMode) { setColumnLineage(null); setHighlightedColumn(null); setColumnEdgeSet(null); return; }
    // Only fetch for transform models (not ingest/export scripts)
    const node = dag?.nodes?.find(n => n.id === selectedNode);
    if (!node || node.id.startsWith("script:")) { setColumnLineage(null); return; }
    // Clicking through nodes quickly must not leave an earlier node's lineage on screen.
    let stale = false;
    api.getLineage(selectedNode)
      .then((l) => { if (!stale) setColumnLineage(l); })
      .catch(() => { if (!stale) setColumnLineage(null); });
    return () => { stale = true; };
  }, [selectedNode, rewindMode, dag]);

  // When a column is highlighted, compute which edges carry it
  useEffect(() => {
    if (!highlightedColumn || !columnLineage || !dag) { setColumnEdgeSet(null); return; }
    // Find which source tables this column comes from
    const sources = columnLineage.columns?.[highlightedColumn] || [];
    const sourceTables = new Set(sources.map(s => s.source_table));
    // Highlight edges from those source tables to this model
    const edgeKeys = new Set();
    const modelId = columnLineage.model;
    // Direct edges from sources to this model
    for (const e of dag.edges || []) {
      if (e.target === modelId && sourceTables.has(e.source)) {
        edgeKeys.add(`${e.source}|${e.target}`);
      }
    }
    // Also trace upstream: for each source table, find edges that feed into it
    // Use allLineage if available for deeper tracing
    if (allLineage) {
      const visited = new Set([modelId]);
      const queue = [...sourceTables];
      while (queue.length > 0) {
        const table = queue.shift();
        if (visited.has(table)) continue;
        visited.add(table);
        const tLineage = allLineage.find(l => l.model === table);
        if (!tLineage) continue;
        // Find columns in this table that feed into our highlighted column
        for (const [col, srcs] of Object.entries(tLineage.columns || {})) {
          // Check if this column is one of the source columns for our highlighted column
          const isRelevant = sources.some(s => s.source_table === table && s.source_column === col) ||
            [...sourceTables].some(st => st === table);
          if (isRelevant) {
            for (const s of srcs) {
              for (const e of dag.edges || []) {
                if (e.target === table && e.source === s.source_table) {
                  edgeKeys.add(`${e.source}|${e.target}`);
                  if (!visited.has(s.source_table)) queue.push(s.source_table);
                }
              }
            }
          }
        }
      }
    }
    setColumnEdgeSet(edgeKeys.size > 0 ? edgeKeys : null);
  }, [highlightedColumn, columnLineage, dag, allLineage]);

  // Lazy-load all lineage when a column is first highlighted
  useEffect(() => {
    if (highlightedColumn && !allLineage) {
      api.getAllLineage().then(setAllLineage).catch(() => {});
    }
  }, [highlightedColumn, allLineage]);


  return { columnLineage, highlightedColumn, setHighlightedColumn, columnEdgeSet };
}
