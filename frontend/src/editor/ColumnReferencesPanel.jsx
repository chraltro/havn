import React from "react";
import { styles } from "./styles";
import { siteLabel } from "./references";

/**
 * The sites a column reference search found, one row each.
 *
 * Rows are grouped by nothing on purpose: the order the server returns is
 * path then position, which reads like a file listing and keeps the
 * definition next to the model that owns it.
 */
export function ColumnReferencesPanel({ result, onClose, onJump }) {
  const sites = result.sites || [];
  const blocked = result.blocked || [];
  return (
    <div style={styles.panel} aria-label="Column references">
      <div style={styles.panelHeader}>
        <span>
          {result.column
            ? `${result.model ? `${result.model}.` : ""}${result.column}`
            : "Column references"}
          {result.loading ? ": searching…" : `: ${sites.length} site${sites.length === 1 ? "" : "s"}`}
        </span>
        <button onClick={onClose} style={styles.panelClose} aria-label="Close column references">
          {"×"}
        </button>
      </div>
      <div style={styles.panelBody}>
        {result.error && <div style={styles.panelError}>{result.error}</div>}
        {sites.map((site, i) => (
          <button
            key={`${site.path}:${site.start}:${i}`}
            style={styles.panelRow}
            onClick={() => onJump(site)}
            title={`${site.path}:${site.line}`}
          >
            <span style={styles.panelPath}>{site.path}</span>
            <span style={styles.panelLine}>:{site.line}</span>
            <span style={styles.panelKind}>{siteLabel(site)}</span>
          </button>
        ))}
        {!result.loading && !result.error && sites.length === 0 && (
          <div style={styles.panelEmpty}>No references found.</div>
        )}
        {blocked.map((b, i) => (
          <div key={`blocked-${i}`} style={styles.panelBlocked}>
            {b.path}: {b.message}
          </div>
        ))}
      </div>
    </div>
  );
}
