import React, { useState } from "react";
import { st } from "./styles";
import { linkProps } from "./markdown";

/** Expandable tool use row */
export function ToolEntry({ tool }) {
  const [expanded, setExpanded] = useState(false);
  const hasDetail = tool.detail || tool.toolInput;
  return (
    <div style={{ display: "inline-flex", flexDirection: "column", gap: "2px", maxWidth: "100%", minWidth: 0 }}>
      <span
        style={{ ...st.toolChip, cursor: hasDetail ? "pointer" : "default" }}
        {...(hasDetail ? { ...linkProps(() => setExpanded(!expanded), `${tool.name} details`), "aria-expanded": expanded } : {})}
        title={hasDetail ? "Click to expand" : tool.name}
      >
        {tool.name}
        {tool.detail && <span style={st.toolDetailInline}>{tool.detail}</span>}
        {hasDetail && <span style={st.toolExpandIcon}>{expanded ? "\u25B4" : "\u25BE"}</span>}
      </span>
      {expanded && tool.toolInput && (
        <div style={st.toolInputBlock}>
          {tool.toolInput.old_string != null && (
            <div style={st.diffBlock}>
              <div style={st.diffRemoved}>{tool.toolInput.old_string}</div>
              <div style={st.diffAdded}>{tool.toolInput.new_string}</div>
            </div>
          )}
          {tool.toolInput.content != null && tool.name === "Write" && (
            <div style={st.diffAdded}>{tool.toolInput.content.length > 500 ? tool.toolInput.content.slice(0, 500) + "\n..." : tool.toolInput.content}</div>
          )}
          {tool.toolInput.file_path && (
            <div style={st.toolFilePath}>{tool.toolInput.file_path}</div>
          )}
        </div>
      )}
    </div>
  );
}
