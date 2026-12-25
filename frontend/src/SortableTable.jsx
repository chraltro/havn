import React, { useState, useMemo, useRef, useCallback, useEffect } from "react";
import { typeDisplay, inferTypeDisplay, dbTypeToCategory, inferColumnType, TYPE_NUMBER, isIdentifierLikeName, TYPE_TEXT } from "./table/columnTypes";
import { compareValues, downloadCSV, formatCell, numFmt } from "./table/cells";
import { buildGroupTree } from "./table/grouping";
import { S } from "./table/styles";
import { TableToolbar } from "./table/TableToolbar";
import { PinMenu } from "./table/PinMenu";

/* ───────────────── constants ───────────────── */

const ROW_HEIGHT = 28;
const VIRTUAL_THRESHOLD = 200;
const OVERSCAN = 5;
// Cap for a table that is not told to fill a bounded parent (inline results
// in Ask, the diff samples): tall enough to read, short enough that the page
// around it stays usable, and a real scroll container so the header pins.
const DEFAULT_MAX_HEIGHT = "min(560px, 70vh)";

/* ───────────────── main component ───────────────── */

export default function SortableTable({
  columns,
  rows,
  columnTypes,
  maskedColumns,
  selectable,
  groupColumns,
  onCellClick,
  conditionalRules,
  showSummary,
  // `fill`: the parent is a height-bounded flex column (a results pane, a
  // widget card) and the table should take the remaining height and scroll
  // inside it. Otherwise the table caps itself at `maxHeight`. Either way the
  // table owns ONE scroll container for both axes, which is what lets the
  // header stay pinned: a sticky header only sticks to its nearest scroll
  // container, and any second scroller in between (including an
  // overflow-x:auto wrapper, which silently forces overflow-y to auto too)
  // takes the header away with the rows.
  fill = false,
  maxHeight = DEFAULT_MAX_HEIGHT,
}) {
  /* ─── state ─── */
  const [sortCols, setSortCols] = useState([]);
  const [columnOrder, setColumnOrder] = useState(null);
  const [columnWidths, setColumnWidths] = useState(null);
  const [hiddenCols, setHiddenCols] = useState(new Set());
  const [pinnedLeft, setPinnedLeft] = useState(new Set());
  const [pinnedRight, setPinnedRight] = useState(new Set());
  const [wrapText, setWrapText] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [columnFilters, setColumnFilters] = useState(new Map());
  const [copiedCell, setCopiedCell] = useState(null);
  const [selectedRows, setSelectedRows] = useState(new Set());
  const [showColumnMenu, setShowColumnMenu] = useState(false);
  const [contextMenu, setContextMenu] = useState(null);
  const [groupExpanded, setGroupExpanded] = useState({});

  /* ─── refs ─── */
  const scrollRef = useRef(null);
  const [scrollTop, setScrollTop] = useState(0);
  const copiedTimeout = useRef(null);
  const columnMenuRef = useRef(null);
  const columnMenuBtnRef = useRef(null);
  const contextMenuRef = useRef(null);
  const dragColRef = useRef(null);
  const resizeRef = useRef(null);

  /* ─── derived: type info ─── */
  const resolvedTypes = useMemo(() => {
    return columns.map((_, i) => {
      if (columnTypes && columnTypes[i]) return typeDisplay(columnTypes[i]);
      return inferTypeDisplay(rows, i);
    });
  }, [columns, rows, columnTypes]);

  const colTypes = useMemo(() => {
    return columns.map((col, i) => {
      const fromDb = columnTypes && dbTypeToCategory(columnTypes[i]);
      const base = fromDb || inferColumnType(rows, i);
      // Demote numeric columns whose name reads as an identifier (id, _no,
      // _number, _code, postal, ...) to TEXT for display. The underlying
      // value is still a number so sorting works, but formatCell will skip
      // thousand separators and the cell aligns left like other identifiers.
      if (base === TYPE_NUMBER && isIdentifierLikeName(col)) {
        return TYPE_TEXT;
      }
      return base;
    });
  }, [columns, rows, columnTypes]);

  /* ─── derived: summary row (sum for numeric, count for text) ─── */
  const summaryRow = useMemo(() => {
    if (!showSummary || rows.length === 0) return null;
    return columns.map((_, ci) => {
      if (colTypes[ci] === TYPE_NUMBER) {
        let sum = 0, count = 0;
        for (const row of rows) {
          const n = Number(row[ci]);
          if (!isNaN(n)) { sum += n; count++; }
        }
        return count > 0 ? sum : null;
      }
      return null;
    });
  }, [showSummary, rows, columns, colTypes]);

  /* ─── derived: column order (respecting reorder + visibility + pinning) ─── */
  const effectiveOrder = useMemo(() => {
    const base = columnOrder || columns.map((_, i) => i);
    const visible = base.filter((i) => !hiddenCols.has(i));
    const left = visible.filter((i) => pinnedLeft.has(i));
    const right = visible.filter((i) => pinnedRight.has(i));
    const center = visible.filter((i) => !pinnedLeft.has(i) && !pinnedRight.has(i));
    return [...left, ...center, ...right];
  }, [columnOrder, columns, hiddenCols, pinnedLeft, pinnedRight]);

  /* ─── derived: filtering ─── */
  const filteredRows = useMemo(() => {
    if (columnFilters.size === 0) return rows;
    return rows.filter((row) => {
      for (const [ci, filter] of columnFilters) {
        if (!filter) continue;
        const val = row[ci] === null ? "" : String(row[ci]).toLowerCase();
        if (!val.includes(filter.toLowerCase())) return false;
      }
      return true;
    });
  }, [rows, columnFilters]);

  /* ─── derived: sorting (multi-column) ─── */
  const sortedRows = useMemo(() => {
    if (sortCols.length === 0) return filteredRows;
    return [...filteredRows].sort((a, b) => {
      for (const { colIndex, dir } of sortCols) {
        const cmp = compareValues(a[colIndex], b[colIndex]);
        if (cmp !== 0) return dir === "desc" ? -cmp : cmp;
      }
      return 0;
    });
  }, [filteredRows, sortCols]);

  /* ─── derived: grouping ─── */
  const groupColIndices = useMemo(() => {
    if (!groupColumns || !groupColumns.length) return [];
    return groupColumns.map((name) => columns.indexOf(name)).filter((i) => i >= 0);
  }, [groupColumns, columns]);

  const groupTree = useMemo(() => {
    if (!groupColIndices.length) return null;
    return buildGroupTree(sortedRows, groupColIndices, colTypes);
  }, [sortedRows, groupColIndices, colTypes]);

  /* ─── handlers: multi-column sort ─── */
  const handleSort = useCallback((colIndex, shiftKey) => {
    setSortCols((prev) => {
      const existing = prev.findIndex((s) => s.colIndex === colIndex);
      if (shiftKey) {
        const next = [...prev];
        if (existing >= 0) {
          if (next[existing].dir === "asc") {
            next[existing] = { colIndex, dir: "desc" };
          } else {
            next.splice(existing, 1);
          }
        } else {
          next.push({ colIndex, dir: "asc" });
        }
        return next;
      }
      /* Non-shift: single column toggle */
      if (existing >= 0 && prev.length === 1) {
        if (prev[0].dir === "asc") return [{ colIndex, dir: "desc" }];
        return [];
      }
      return [{ colIndex, dir: "asc" }];
    });
  }, []);

  /* ─── handlers: column reorder via drag ─── */
  const handleDragStart = useCallback((e, colIndex) => {
    dragColRef.current = colIndex;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(colIndex));
  }, []);

  const handleDragOver = useCallback((e) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
  }, []);

  const handleDrop = useCallback((e, targetIndex) => {
    e.preventDefault();
    const srcIndex = dragColRef.current;
    if (srcIndex === null || srcIndex === targetIndex) return;
    setColumnOrder((prev) => {
      const order = prev || columns.map((_, i) => i);
      const next = [...order];
      const srcPos = next.indexOf(srcIndex);
      const tgtPos = next.indexOf(targetIndex);
      if (srcPos < 0 || tgtPos < 0) return next;
      next.splice(srcPos, 1);
      next.splice(tgtPos, 0, srcIndex);
      return next;
    });
    dragColRef.current = null;
  }, [columns]);

  /* ─── handlers: column resize ─── */
  const handleResizeStart = useCallback((e, colIndex) => {
    e.preventDefault();
    e.stopPropagation();
    const startX = e.clientX;
    const currentWidths = columnWidths || columns.map(() => 150);
    const startWidth = currentWidths[colIndex];

    const onMove = (me) => {
      const delta = me.clientX - startX;
      const newWidth = Math.max(40, startWidth + delta);
      setColumnWidths((prev) => {
        const ws = prev ? [...prev] : columns.map(() => 150);
        ws[colIndex] = newWidth;
        return ws;
      });
    };
    const onUp = () => {
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerup", onUp);
    };
    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", onUp);
  }, [columnWidths, columns]);

  /* ─── handlers: context menu (pinning) ─── */
  const handleHeaderContext = useCallback((e, colIndex) => {
    e.preventDefault();
    let x = e.clientX;
    let y = e.clientY;
    // Opened from the keyboard (the menu key, Shift+F10) there is no pointer
    // position: put the menu under the header instead of the window corner.
    if (!x && !y && e.currentTarget?.getBoundingClientRect) {
      const r = e.currentTarget.getBoundingClientRect();
      x = r.left;
      y = r.bottom;
    }
    setContextMenu({ x, y, colIndex, returnFocus: e.currentTarget || null });
  }, []);

  const handlePin = useCallback((colIndex, side) => {
    if (side === "left") {
      setPinnedLeft((prev) => { const s = new Set(prev); s.add(colIndex); return s; });
      setPinnedRight((prev) => { const s = new Set(prev); s.delete(colIndex); return s; });
    } else if (side === "right") {
      setPinnedRight((prev) => { const s = new Set(prev); s.add(colIndex); return s; });
      setPinnedLeft((prev) => { const s = new Set(prev); s.delete(colIndex); return s; });
    } else {
      setPinnedLeft((prev) => { const s = new Set(prev); s.delete(colIndex); return s; });
      setPinnedRight((prev) => { const s = new Set(prev); s.delete(colIndex); return s; });
    }
    /* Ensure column widths exist when pinning */
    if (side !== "unpin") {
      setColumnWidths((prev) => prev || columns.map(() => 150));
    }
    setContextMenu(null);
  }, [columns]);

  /* ─── handlers: cell click to copy ─── */
  const handleCellClick = useCallback((rowIdx, colIdx, value) => {
    if (onCellClick) onCellClick(rowIdx, colIdx, value);
    const text = value === null || value === undefined ? "" : String(value);
    // navigator.clipboard exists only in a secure context: opened over plain
    // http on a LAN address it is undefined, and every cell click threw.
    // The "copied" flash shows only once the copy actually happened.
    if (!navigator.clipboard?.writeText) return;
    navigator.clipboard.writeText(text).then(() => {
      setCopiedCell({ row: rowIdx, col: colIdx });
      if (copiedTimeout.current) clearTimeout(copiedTimeout.current);
      copiedTimeout.current = setTimeout(() => setCopiedCell(null), 500);
    }).catch(() => {});
  }, [onCellClick]);

  /* ─── handlers: row selection ─── */
  const handleSelectRow = useCallback((rowIdx) => {
    setSelectedRows((prev) => {
      const s = new Set(prev);
      if (s.has(rowIdx)) s.delete(rowIdx);
      else s.add(rowIdx);
      return s;
    });
  }, []);

  const handleSelectAll = useCallback(() => {
    setSelectedRows((prev) => {
      if (prev.size === sortedRows.length) return new Set();
      return new Set(sortedRows.map((_, i) => i));
    });
  }, [sortedRows]);

  /* ─── handlers: export selected ─── */
  const handleExportSelected = useCallback(() => {
    const visibleCols = effectiveOrder;
    const colNames = visibleCols.map((i) => columns[i]);
    const selectedData = [...selectedRows].sort((a, b) => a - b).map((ri) => {
      return visibleCols.map((ci) => sortedRows[ri][ci]);
    });
    downloadCSV(colNames, selectedData);
  }, [selectedRows, sortedRows, effectiveOrder, columns]);

  /* ─── close menus on outside click ─── */
  useEffect(() => {
    const handler = (e) => {
      if (showColumnMenu && columnMenuRef.current && !columnMenuRef.current.contains(e.target)) {
        setShowColumnMenu(false);
      }
      if (contextMenu && contextMenuRef.current && !contextMenuRef.current.contains(e.target)) {
        setContextMenu(null);
      }
    };
    // Escape closes an open menu and puts focus back on what opened it.
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (contextMenu) {
        e.stopPropagation();
        const back = contextMenu.returnFocus;
        setContextMenu(null);
        back?.focus?.();
      } else if (showColumnMenu) {
        e.stopPropagation();
        setShowColumnMenu(false);
        columnMenuBtnRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handler);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", handler);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [showColumnMenu, contextMenu]);

  // The pin menu takes focus when it opens, so it works from the keyboard.
  useEffect(() => {
    if (contextMenu) contextMenuRef.current?.querySelector("button")?.focus();
  }, [contextMenu]);

  /* ─── virtual scroll handler ─── */
  const handleScroll = useCallback((e) => {
    setScrollTop(e.target.scrollTop);
  }, []);

  /* ─── compute pinned offsets ─── */
  const pinnedOffsets = useMemo(() => {
    const offsets = {};
    const ws = columnWidths || columns.map(() => 150);
    /* left offsets */
    let leftAcc = 0;
    for (const ci of effectiveOrder) {
      if (pinnedLeft.has(ci)) {
        offsets[ci] = { side: "left", offset: leftAcc };
        leftAcc += ws[ci] || 150;
      }
    }
    /* right offsets */
    let rightAcc = 0;
    for (let k = effectiveOrder.length - 1; k >= 0; k--) {
      const ci = effectiveOrder[k];
      if (pinnedRight.has(ci)) {
        offsets[ci] = { side: "right", offset: rightAcc };
        rightAcc += ws[ci] || 150;
      }
    }
    return offsets;
  }, [effectiveOrder, pinnedLeft, pinnedRight, columnWidths, columns]);

  const useVirtual = sortedRows.length > VIRTUAL_THRESHOLD && !groupTree;
  // Virtualized rendering puts the header in one <table> and the body rows
  // in a separate <table>. Browsers compute auto column widths from each
  // table's own content, so the two tables drift apart and headers stop
  // lining up over the data. Force tableLayout: fixed (with a default width
  // when the user hasn't resized) for the virtual path so both tables share
  // the same column geometry.
  const hasFixedWidths = columnWidths !== null || useVirtual;
  const fixedWidths = useMemo(
    () => columnWidths || columns.map(() => 150),
    [columnWidths, columns],
  );
  const showSelectCol = selectable === true;

  /* ─── group toggle ─── */
  const toggleGroup = useCallback((key) => {
    setGroupExpanded((prev) => ({ ...prev, [key]: prev[key] === undefined ? false : !prev[key] }));
  }, []);

  /* ─── flatten group tree for rendering ─── */
  const flatGroupRows = useMemo(() => {
    if (!groupTree) return null;
    const flat = [];
    function walk(node, path) {
      if (node.depth >= 0) {
        const key = path;
        const expanded = groupExpanded[key] === undefined ? true : groupExpanded[key];
        flat.push({ type: "group", node, key, expanded, depth: node.depth });
        if (!expanded) return;
      }
      for (const ch of node.children) walk(ch, path + "/" + ch.key);
      for (const ri of node.rows) flat.push({ type: "row", rowIndex: ri, depth: node.depth + 1 });
    }
    walk(groupTree, "");
    return flat;
  }, [groupTree, groupExpanded]);

  /* ─── render helpers ─── */

  function renderHeaderCell(ci, posInOrder) {
    const sym = resolvedTypes[ci];
    const sortEntry = sortCols.find((s) => s.colIndex === ci);
    const sortIndex = sortEntry ? sortCols.indexOf(sortEntry) : -1;
    const isActive = sortEntry != null;
    const isPinnedL = pinnedLeft.has(ci);
    const isPinnedR = pinnedRight.has(ci);
    const pinInfo = pinnedOffsets[ci];

    // The <thead> (or, virtualized, the header <table>) is what sticks to the
    // top. A cell is only sticky itself when its column is pinned sideways;
    // otherwise it stays `relative` so the resize handle can position on it.
    const thStyle = {
      ...S.th,
      cursor: "pointer",
      userSelect: "none",
      width: hasFixedWidths ? fixedWidths[ci] : undefined,
      minWidth: hasFixedWidths ? fixedWidths[ci] : undefined,
      position: pinInfo ? "sticky" : "relative",
      left: pinInfo?.side === "left" ? pinInfo.offset : undefined,
      right: pinInfo?.side === "right" ? pinInfo.offset : undefined,
      zIndex: pinInfo ? 3 : 2,
      background: "var(--havn-bg)",
      borderLeft: isPinnedL ? "2px solid var(--havn-accent)" : undefined,
      borderRight: isPinnedR ? "2px solid var(--havn-accent)" : undefined,
    };

    return (
      <th
        key={ci}
        style={thStyle}
        onClick={(e) => handleSort(ci, e.shiftKey)}
        onContextMenu={(e) => handleHeaderContext(e, ci)}
        // Sortable from the keyboard too: Enter or Space sorts (Shift adds
        // a sort level), the menu key or Shift+F10 opens the pin menu.
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return;
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            handleSort(ci, e.shiftKey);
          }
        }}
        title={`${columns[ci]}: click to sort, Shift+click to sort by several, right-click to pin`}
        draggable
        onDragStart={(e) => handleDragStart(e, ci)}
        onDragOver={handleDragOver}
        onDrop={(e) => handleDrop(e, ci)}
        role="columnheader"
        scope="col"
        aria-sort={isActive ? (sortEntry.dir === "asc" ? "ascending" : "descending") : "none"}
      >
        <span style={S.thInner}>
          {maskedColumns && maskedColumns[columns[ci]] && (
            <span style={S.maskIcon} title={`Masked: ${maskedColumns[columns[ci]]}`}>&#x1F6E1;</span>
          )}
          <span>{columns[ci]}</span>
          <span style={{ ...S.typeSymbol, color: sym.color }}>{sym.label}</span>
          <span style={{ ...S.sortIcon, color: isActive ? "var(--havn-accent)" : "var(--havn-text-dim)" }}>
            {isActive
              ? (sortEntry.dir === "asc" ? "\u25B2" : "\u25BC") + (sortCols.length > 1 ? String(sortIndex + 1) : "")
              : "\u25B4\u25BE"}
          </span>
        </span>
        {/* Resize handle */}
        <div
          style={S.resizeHandle}
          onPointerDown={(e) => handleResizeStart(e, ci)}
          onClick={(e) => e.stopPropagation()}
        />
      </th>
    );
  }

  function renderFilterRow() {
    return (
      <tr>
        {showSelectCol && <th style={{ ...S.th, padding: "2px 4px" }} />}
        {effectiveOrder.map((ci) => {
          const pinInfo = pinnedOffsets[ci];
          return (
            <th
              key={ci}
              style={{
                ...S.th,
                padding: "2px 4px",
                // Rides along with the sticky <thead>; no guessed `top`
                // offset for the header row's height.
                position: pinInfo ? "sticky" : "relative",
                left: pinInfo?.side === "left" ? pinInfo.offset : undefined,
                right: pinInfo?.side === "right" ? pinInfo.offset : undefined,
                zIndex: pinInfo ? 3 : 2,
                background: "var(--havn-bg)",
              }}
            >
              <input
                type="text"
                placeholder="Filter..."
                value={columnFilters.get(ci) || ""}
                onChange={(e) => {
                  setColumnFilters((prev) => {
                    const next = new Map(prev);
                    if (e.target.value) next.set(ci, e.target.value);
                    else next.delete(ci);
                    return next;
                  });
                }}
                onClick={(e) => e.stopPropagation()}
                aria-label={`Filter ${columns[ci]}`}
                style={S.filterInput}
              />
            </th>
          );
        })}
      </tr>
    );
  }

  function renderCell(row, ci, rowIdx, isOddRow) {
    const value = row[ci];
    const ct = colTypes[ci];
    const formatted = formatCell(value, ct);
    const isCopied = copiedCell && copiedCell.row === rowIdx && copiedCell.col === ci;
    const isNumeric = ct === TYPE_NUMBER;
    const pinInfo = pinnedOffsets[ci];

    // Conditional formatting: check rules for this column/value
    let condBg = null;
    let condColor = null;
    if (conditionalRules?.length > 0 && value !== null && value !== undefined) {
      const n = Number(value);
      const colName = columns[ci];
      if (!isNaN(n)) {
        for (const rule of conditionalRules) {
          // Match if rule targets this column (by name) or applies to all (empty column)
          if (rule.column && rule.column !== colName) continue;
          const rv = Number(rule.value);
          if (isNaN(rv)) continue;
          let match = false;
          switch (rule.op) {
            case ">": match = n > rv; break;
            case "<": match = n < rv; break;
            case ">=": match = n >= rv; break;
            case "<=": match = n <= rv; break;
            case "=": match = n === rv; break;
            default: break;
          }
          if (match) {
            condBg = rule.bgColor || "#22c55e";
            // Auto-contrast text color
            const hex = condBg.replace("#", "");
            const r = parseInt(hex.substring(0, 2), 16) / 255;
            const g = parseInt(hex.substring(2, 4), 16) / 255;
            const b = parseInt(hex.substring(4, 6), 16) / 255;
            const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
            condColor = lum > 0.4 ? "#000" : "#fff";
            break;
          }
        }
      }
    }

    const style = {
      ...S.td,
      textAlign: isNumeric ? "right" : "left",
      whiteSpace: wrapText ? "normal" : "nowrap",
      backgroundColor: condBg
        ? condBg + "33" // 20% opacity background
        : isCopied
          ? "rgba(99,102,241,0.2)"
          : isOddRow
            ? "rgba(128,128,128,0.04)"
            : "transparent",
      color: condBg ? condBg : undefined,
      fontWeight: condBg ? 600 : undefined,
      transition: isCopied ? "background-color 0.5s" : undefined,
      width: hasFixedWidths ? fixedWidths[ci] : undefined,
      minWidth: hasFixedWidths ? fixedWidths[ci] : undefined,
      position: pinInfo ? "sticky" : undefined,
      left: pinInfo?.side === "left" ? pinInfo.offset : undefined,
      right: pinInfo?.side === "right" ? pinInfo.offset : undefined,
      zIndex: pinInfo ? 1 : undefined,
      background: pinInfo && !condBg ? "var(--havn-bg)" : undefined,
    };

    return (
      <td
        key={ci}
        style={style}
        title={value === null ? "" : String(value)}
        onClick={() => handleCellClick(rowIdx, ci, value)}
      >
        {value === null ? <span style={S.null}>NULL</span> : formatted}
      </td>
    );
  }

  function renderDataRow(row, rowIdx, isOddRow, extraPadding) {
    return (
      <tr
        key={rowIdx}
        style={{
          height: useVirtual ? ROW_HEIGHT : undefined,
          ...S.dataRow,
        }}
      >
        {showSelectCol && (
          <td style={{ ...S.td, width: 32, minWidth: 32, textAlign: "center", paddingLeft: extraPadding || undefined }}>
            <input
              type="checkbox"
              checked={selectedRows.has(rowIdx)}
              onChange={() => handleSelectRow(rowIdx)}
              aria-label={`Select row ${rowIdx + 1}`}
              style={{ cursor: "pointer" }}
            />
          </td>
        )}
        {effectiveOrder.map((ci, posIdx) => {
          const cell = renderCell(row, ci, rowIdx, isOddRow);
          if (posIdx === 0 && extraPadding) {
            return React.cloneElement(cell, {
              key: ci,
              style: { ...cell.props.style, paddingLeft: `${12 + extraPadding}px` },
            });
          }
          return cell;
        })}
      </tr>
    );
  }

  function renderGroupRows() {
    if (!flatGroupRows) return null;
    return flatGroupRows.map((item, idx) => {
      if (item.type === "group") {
        const { node, key, expanded, depth } = item;
        const indent = depth * 20;
        return (
          <tr key={"g-" + key} style={{ background: "rgba(128,128,128,0.06)" }}>
            {showSelectCol && <td style={S.td} />}
            <td
              style={{ ...S.td, paddingLeft: `${12 + indent}px`, fontWeight: 600, cursor: "pointer" }}
              onClick={() => toggleGroup(key)}
              colSpan={1}
            >
              {/* A real button, so a group can be opened from the keyboard. */}
              <button
                type="button"
                style={S.groupToggle}
                aria-expanded={expanded}
                onClick={(e) => { e.stopPropagation(); toggleGroup(key); }}
              >
                <span style={{ marginRight: 6, fontSize: 10 }} aria-hidden="true">{expanded ? "\u25BC" : "\u25B6"}</span>
                {node.label}
              </button>
              <span style={{ ...S.typeSymbol, marginLeft: 8 }}>({node.rowCount})</span>
            </td>
            {effectiveOrder.slice(1).map((ci) => (
              <td key={ci} style={{ ...S.td, color: "var(--havn-text-dim)", fontSize: 11, textAlign: colTypes[ci] === TYPE_NUMBER ? "right" : "left" }}>
                {node.subtotals[ci] !== null ? numFmt.format(node.subtotals[ci]) : ""}
              </td>
            ))}
          </tr>
        );
      }
      const { rowIndex, depth } = item;
      return renderDataRow(sortedRows[rowIndex], rowIndex, rowIndex % 2 === 1, depth * 20);
    });
  }

  /* ─── scroll container (shared by both bodies) ─── */
  // One element scrolls both ways. In `fill` mode it takes the rest of a
  // bounded parent; otherwise it caps at `maxHeight`. Without a bound it would
  // never scroll vertically itself, and the sticky header would have nothing
  // to stick to.
  const scrollStyle = {
    overflow: "auto",
    position: "relative",
    ...(fill ? { flex: "1 1 0px", minHeight: 0 } : { maxHeight }),
  };

  /* ─── virtual body ─── */
  function renderVirtualBody() {
    const totalHeight = sortedRows.length * ROW_HEIGHT;
    const containerHeight = scrollRef.current?.clientHeight || 400;
    const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
    const endIdx = Math.min(sortedRows.length, Math.ceil((scrollTop + containerHeight) / ROW_HEIGHT) + OVERSCAN);

    return (
      <div
        ref={scrollRef}
        style={scrollStyle}
        onScroll={handleScroll}
      >
        {/* The header lives in its own <table> here, so the TABLE is what
            sticks: a sticky <thead> cannot leave its parent table, and this
            one is a single row tall. */}
        <table
          className="havn-sortable-table"
          style={{ ...S.table, tableLayout: hasFixedWidths ? "fixed" : undefined, position: "sticky", top: 0, zIndex: 4 }}
        >
          <thead>
            <tr>
              {showSelectCol && (
                <th style={{ ...S.th, width: 32, minWidth: 32, textAlign: "center" }}>
                  <input type="checkbox" checked={selectedRows.size === sortedRows.length && sortedRows.length > 0} onChange={handleSelectAll} aria-label="Select all rows" style={{ cursor: "pointer" }} />
                </th>
              )}
              {effectiveOrder.map((ci, pos) => renderHeaderCell(ci, pos))}
            </tr>
            {showFilters && renderFilterRow()}
          </thead>
        </table>
        <div style={{ height: totalHeight, position: "relative" }}>
          <table style={{ ...S.table, tableLayout: hasFixedWidths ? "fixed" : undefined, position: "absolute", top: startIdx * ROW_HEIGHT, width: "100%" }}>
            <tbody>
              {sortedRows.slice(startIdx, endIdx).map((row, i) => {
                const actualIdx = startIdx + i;
                return renderDataRow(row, actualIdx, actualIdx % 2 === 1);
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  /* ─── regular body ─── */
  function renderRegularBody() {
    return (
      <div style={scrollStyle}>
        <table className="havn-sortable-table" style={{ ...S.table, tableLayout: hasFixedWidths ? "fixed" : undefined }}>
          <thead style={{ position: "sticky", top: 0, zIndex: 4 }}>
            <tr>
              {showSelectCol && (
                <th style={{ ...S.th, width: 32, minWidth: 32, textAlign: "center", zIndex: 2, background: "var(--havn-bg)" }}>
                  <input type="checkbox" checked={selectedRows.size === sortedRows.length && sortedRows.length > 0} onChange={handleSelectAll} aria-label="Select all rows" style={{ cursor: "pointer" }} />
                </th>
              )}
              {effectiveOrder.map((ci, pos) => renderHeaderCell(ci, pos))}
            </tr>
            {showFilters && renderFilterRow()}
          </thead>
          <tbody>
            {groupTree
              ? renderGroupRows()
              : sortedRows.map((row, i) => renderDataRow(row, i, i % 2 === 1))}
          </tbody>
          {summaryRow && (
            <tfoot>
              <tr style={{ borderTop: "2px solid var(--havn-border)", fontWeight: 700, fontSize: 11 }}>
                {showSelectCol && <td style={S.td} />}
                {effectiveOrder.map((ci) => (
                  <td key={ci} style={{ ...S.td, textAlign: colTypes[ci] === TYPE_NUMBER ? "right" : "left", color: "var(--havn-text-secondary)" }}>
                    {summaryRow[ci] !== null ? numFmt.format(summaryRow[ci]) : (ci === effectiveOrder[0] ? "Total" : "")}
                  </td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    );
  }

  /* ─── context menu (pinning) ─── */
  function renderContextMenu() {
    if (!contextMenu) return null;
    const { x, y, colIndex } = contextMenu;
    const isPinned = pinnedLeft.has(colIndex) || pinnedRight.has(colIndex);
    return (
      <PinMenu
        columns={columns} contextMenuRef={contextMenuRef} handlePin={handlePin} x={x} y={y}
        colIndex={colIndex} isPinned={isPinned}
      />
    );
  }

  return (
    <div
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        minHeight: 0,
        ...(fill ? { flex: "1 1 0px", height: "100%" } : {}),
      }}
    >
      <TableToolbar
        columns={columns} hiddenCols={hiddenCols} setHiddenCols={setHiddenCols} wrapText={wrapText}
        setWrapText={setWrapText} showFilters={showFilters} setShowFilters={setShowFilters}
        selectedRows={selectedRows} showColumnMenu={showColumnMenu}
        setShowColumnMenu={setShowColumnMenu} columnMenuRef={columnMenuRef}
        columnMenuBtnRef={columnMenuBtnRef} handleExportSelected={handleExportSelected}
        showSelectCol={showSelectCol}
      />
      {useVirtual ? renderVirtualBody() : renderRegularBody()}
      {renderContextMenu()}
    </div>
  );
}
