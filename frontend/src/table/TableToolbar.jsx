import React, { createContext, useContext } from "react";
import { createPortal } from "react-dom";
import { S } from "./styles";

/** Where a report's table puts its button, when the frame around it has a place for one. */
export const TableTools = createContext(null);

export function TableToolbar({
  columns, hiddenCols, setHiddenCols, wrapText, setWrapText, canWrap, showFilters, setShowFilters,
  selectedRows, showColumnMenu, setShowColumnMenu, columnMenuRef, columnMenuBtnRef,
  handleExportSelected, showSelectCol, lead, tail, report,
}) {
  const slot = useContext(TableTools);
  const columnChecks = columns.map((col, i) => (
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
  ));
  if (report) {
    const act = (fn) => () => { fn((v) => !v); setShowColumnMenu(false); };
    const tools = (
      <div style={slot ? { position: "relative" } : S.toolsOver}>
        <button
          ref={columnMenuBtnRef}
          // Open, it stays in sight wherever the mouse is.
          className={showColumnMenu ? undefined : "havn-table-tools"}
          style={S.toolsBtn}
          onClick={() => setShowColumnMenu((v) => !v)}
          title="Columns, filters and long text"
          aria-label="Columns, filters and long text"
          aria-expanded={showColumnMenu}
        >
          &#9881;
        </button>
        {showColumnMenu && (
          <div ref={columnMenuRef} style={S.columnMenu}>
            <button style={S.menuRow} onClick={act(setShowFilters)}>{showFilters ? "Hide filters" : "Filter the rows"}</button>
            {canWrap && <button style={S.menuRow} onClick={act(setWrapText)}>{wrapText ? "One line for each row" : "Wrap long text"}</button>}
            <div style={S.menuTitle}>Columns</div>
            {columnChecks}
          </div>
        )}
      </div>
    );
    return slot ? createPortal(tools, slot) : tools;
  }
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
            {columnChecks}
          </div>
        )}
      </div>
      {tail}
    </div>
  );
}
