import React from "react";
import { S } from "./styles";

export function TableToolbar({
  columns, hiddenCols, setHiddenCols, wrapText, setWrapText, canWrap, showFilters, setShowFilters,
  selectedRows, showColumnMenu, setShowColumnMenu, columnMenuRef, columnMenuBtnRef,
  handleExportSelected, showSelectCol, lead, tail,
}) {
  return (
    <div style={S.toolbar}>
      {lead && <div style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{lead}</div>}
      <button
        style={S.toolbarBtn}
        onClick={() => setShowFilters((v) => !v)}
        title="Toggle column filters"
      >
        {showFilters ? "Hide filters" : "Filters"}
      </button>
      {canWrap && (
        <button
          style={S.toolbarBtn}
          onClick={() => setWrapText((v) => !v)}
          title="Toggle text wrapping"
        >
          {wrapText ? "No wrap" : "Wrap"}
        </button>
      )}
      {showSelectCol && selectedRows.size > 0 && (
        <button style={{ ...S.toolbarBtn, color: "var(--havn-accent)" }} onClick={handleExportSelected}>
          Export Selected ({selectedRows.size})
        </button>
      )}
      <div style={{ marginLeft: lead ? 0 : "auto", position: "relative" }}>
        <button
          ref={columnMenuBtnRef}
          style={S.toolbarBtn}
          onClick={() => setShowColumnMenu((v) => !v)}
          title="Column visibility"
          aria-label="Show or hide columns"
          aria-expanded={showColumnMenu}
        >
          &#9881;
        </button>
        {showColumnMenu && (
          <div ref={columnMenuRef} style={S.columnMenu}>
            {columns.map((col, i) => (
              <label key={i} style={S.columnMenuItem}>
                <input
                  type="checkbox"
                  checked={!hiddenCols.has(i)}
                  onChange={() => {
                    setHiddenCols((prev) => {
                      const s = new Set(prev);
                      if (s.has(i)) s.delete(i);
                      else s.add(i);
                      return s;
                    });
                  }}
                />
                <span style={{ marginLeft: 6 }}>{col}</span>
              </label>
            ))}
          </div>
        )}
      </div>
      {tail}
    </div>
  );
}
