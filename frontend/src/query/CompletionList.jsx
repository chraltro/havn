import React from "react";
import { st } from "./styles";

export function CompletionList({ acItems, acIndex, setAcIndex, acPos, acListRef, applyCompletion }) {
  return (
    <div
      id="query-ac-list"
      ref={acListRef}
      style={{ ...st.acDropdown, ...acPos }}
      role="listbox"
      aria-label="Autocomplete suggestions"
      // Keep focus (and the caret) in the textarea while clicking a suggestion.
      onMouseDown={(e) => e.preventDefault()}
    >
      {acItems.map((item, i) => (
        <div
          key={`${item.kind}:${item.insert}`}
          id={`query-ac-${i}`}
          role="option"
          aria-selected={i === acIndex}
          onClick={() => applyCompletion(item)}
          onMouseEnter={() => setAcIndex(i)}
          style={i === acIndex ? st.acItemActive : st.acItem}
        >
          <span style={st.acKind}>{item.kind === "column" ? "col" : "tbl"}</span>
          <span style={st.acLabel}>{item.label}</span>
          {item.detail && <span style={st.acDetail}>{item.detail}</span>}
        </div>
      ))}
    </div>
  );
}
