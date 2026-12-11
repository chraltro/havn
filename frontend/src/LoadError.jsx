import React from "react";

// One line for a failed load, with an optional Retry. Panels show this instead
// of their empty state, so a server that did not answer is not read as "no data".
export function loadErrorMessage(error) {
  if (!error) return "";
  if (typeof error === "string") return error;
  return error.message || String(error);
}

export default function LoadError({ what, error, onRetry, style }) {
  const message = loadErrorMessage(error);
  return (
    <div role="alert" style={{ ...st.box, ...style }}>
      <span style={st.text}>Could not load {what}{message ? `: ${message}` : ""}</span>
      {onRetry && <button type="button" onClick={onRetry} style={st.retry}>Retry</button>}
    </div>
  );
}

const st = {
  box: {
    display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap",
    padding: "6px 10px", fontSize: "12px", color: "var(--havn-red)",
    background: "color-mix(in srgb, var(--havn-red) 8%, transparent)",
    borderRadius: "var(--havn-radius)", wordBreak: "break-word",
  },
  text: { minWidth: 0 },
  retry: {
    background: "none", border: "1px solid currentColor", borderRadius: "var(--havn-radius)",
    color: "inherit", cursor: "pointer", fontSize: "11px", padding: "1px 8px",
  },
};
