import { $locale } from "./words";
import { copyText } from "./clipboard";
import React, { useState, useMemo, useRef, useCallback, useEffect } from "react";
import { typeDisplay, inferTypeDisplay, dbTypeToCategory, inferColumnType, TYPE_NUMBER, TYPE_TEXT } from "./table/columnTypes";
import { csvText, saveFile } from "./csv";
import { cellLocale, columnStyle, compareValues, formatCell, formatNumber, missingText, reportStyle } from "./table/cells";
import { grainOfName } from "./plainName";
import { buildGroupTree } from "./table/grouping";
import { cellSize, cellWriter, headingNote } from "./charts/cellFormat";
import { ruleStyle } from "./charts/rules";
import { tableLook } from "./charts/tableLook";
import { S } from "./table/styles";
import { counted } from "./table/cellSum";
import { together, withSums } from "./table/subtotals";
import { ofTable, withoutText } from "./table/differences";
import { isCode, totalOf } from "./table/totals";
import { useSize } from "./charts/useSize";
import { TableToolbar } from "./table/TableToolbar";
import { PinMenu } from "./table/PinMenu";
import { RowsBelow } from "./table/RowsBelow";

/* ───────────────── constants ───────────────── */

const ROW_HEIGHT = 28;
const VIRTUAL_THRESHOLD = 200;
// Rows of wrapped text have heights of their own, so they are all drawn; past this many, wrapping is off.
const WRAP_ROWS = 2000;
// One letter of the table's font, and what a header holds beside its name.
const LETTER = 7.25;
const HEADER_REST = 52;
const OVERSCAN = 5;
// Cap for a table that is not told to fill a bounded parent (inline results
// in Ask, the diff samples): tall enough to read, short enough that the page
// around it stays usable, and a real scroll container so the header pins.
const DEFAULT_MAX_HEIGHT = "min(560px, 70vh)";

/* ───────────────── main component ───────────────── */

export default function SortableTable({
  columns,
  // What the columns are called on screen, when that is not their name.
  labels = columns,
  rows,
  columnTypes,
  maskedColumns,
  hiddenColumns,
  selectable,
  groupColumns,
  per,
  onCellClick,
  conditionalRules,
  showSummary,
  // What each column comes to for all the rows, where somebody has worked it out. It is not for the rows a filter leaves.
  totals,
  // The rows the total of a difference is not of.
  without,
  // How each column is totalled: sum, avg, none or again.
  totalBy,
  // The rows are the first of more.
  truncated = false,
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
  // What the rows are (a label, a count) and an action on them, shown in the
  // toolbar's own row so a caller needs no second header row above it.
  toolbarLead,
  toolbarTail,
  // Say how many rows are out of sight below, where the box may be too low by mistake.
  countBelow = false,
  // For somebody who reads a report: no column types, numbers and months as in
  // a chart, and the table's tools behind one button that is there on hover.
  report = false,
  // The first column holds names, also when they are numbers, so a missing one is "empty".
  named = false,
  // How somebody has asked for the columns to be written, by their names, and the currency of amounts that say no other.
  columnFormats,
  // The settings of the widget: the color of the headings, stripes, and what each column has.
  look: asked,
  currency,
  // Told how the reader has sorted it.
  onSort,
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
  const [rootRef, , height] = useSize();
  const scroller = useRef(null);
  const [scrollTop, setScrollTop] = useState(0);
  const copiedTimeout = useRef(null);
  const columnMenuRef = useRef(null);
  const columnMenuBtnRef = useRef(null);
  const contextMenuRef = useRef(null);
  const dragColRef = useRef(null);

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
      // Demote numeric columns that name something (id, _no, _number, _code,
      // postal, a year, ...) to TEXT for display. The underlying value is
      // still a number so sorting works, but formatCell will skip thousand
      // separators and the cell aligns left like other identifiers.
      if (base === TYPE_NUMBER && isCode(col, rows.map((r) => r[i]))) {
        return TYPE_TEXT;
      }
      return base;
    });
  }, [columns, rows, columnTypes]);

  const styles = useMemo(() => columns.map((c, i) => {
    const values = rows.map((r) => r[i]);
    const style = report ? reportStyle(values, colTypes[i], grainOfName(c)) : columnStyle(values, colTypes[i]);
    const write = cellWriter(columnFormats?.[c], cellLocale, currency);
    return write ? { ...style, write } : style;
  }), [columns, rows, colTypes, report, columnFormats, currency]);
  const look = useMemo(() => tableLook(asked, columns, rows), [asked, columns, rows]);
  const notes = columns.map((c, i) => headingNote(columnFormats?.[c], labels[i], $locale()));
  const said = labels.map((l, i) => (notes[i] ? `${l} (${notes[i]})` : l));
  const saidAll = said.join("\n");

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

  /* ─── derived: totals of the rows shown, for the columns that add up ─── */
  const [summaryRow, apart] = useMemo(() => {
    if (filteredRows.length === 0) return [null];
    if (!showSummary) return [null, per && filteredRows === rows ? without : null];
    if (totals && filteredRows === rows) return [totals, without];
    const numeric = colTypes.map((type) => type === TYPE_NUMBER);
    const got = ofTable(columns, labels, filteredRows, numeric, columns.map((col, ci) => (numeric[ci] ? totalOf(col, filteredRows.map((row) => row[ci]), totalBy?.[ci]) : null)), totalBy);
    return [got.totals, got.without];
  }, [showSummary, filteredRows, rows, columns, labels, colTypes, totals, totalBy, without, per]);

  /* ─── derived: sorting (multi-column) ─── */
  // The sums are of all the rows: a filter in the table takes them away.
  const summed = per && filteredRows === rows ? per : null;
  const sortedRows = useMemo(() => {
    if (sortCols.length === 0) return together(columns, filteredRows, summed);
    return together(columns, [...filteredRows].sort((a, b) => {
      for (const { colIndex, dir } of sortCols) {
        const cmp = compareValues(a[colIndex], b[colIndex]);
        if (cmp !== 0) return dir === "desc" ? -cmp : cmp;
      }
      return 0;
    }), summed);
  }, [filteredRows, sortCols, columns, summed]);
  const lines = useMemo(() => withSums(columns, sortedRows, summed) ?? sortedRows.map((row, i) => ({ row, i })), [columns, sortedRows, summed]);

  useEffect(() => { onSort?.(sortCols); }, [sortCols]); // eslint-disable-line react-hooks/exhaustive-deps

  /* ─── derived: grouping ─── */
  const groupColIndices = useMemo(() => {
    if (!groupColumns || !groupColumns.length) return [];
    return groupColumns.map((name) => columns.indexOf(name)).filter((i) => i >= 0);
  }, [groupColumns, columns]);

  const groupTree = useMemo(() => {
    if (!groupColIndices.length) return null;
    const numeric = colTypes.map((type) => type === TYPE_NUMBER);
    const { parts } = ofTable(columns, labels, sortedRows, numeric, columns.map((col, ci) => (numeric[ci] ? totalOf(col, sortedRows.map((row) => row[ci])) : null)));
    return buildGroupTree(sortedRows, groupColIndices, colTypes, parts);
  }, [sortedRows, groupColIndices, colTypes, columns, labels]);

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

  /* ─── column widths: what the text needs, until the reader sets them ─── */
  const naturalWidths = useMemo(() => columns.map((_, ci) => {
    let letters = 0;
    // The rows of a long table are alike: a few hundred of them, from all over it, are enough.
    const step = Math.max(1, Math.floor(rows.length / 300));
    for (let i = 0; i < rows.length; i += step) letters = Math.max(letters, (formatCell(rows[i][ci], colTypes[ci], styles[ci]) ?? "NULL").length);
    const header = String(saidAll.split("\n")[ci] ?? "").length * LETTER + HEADER_REST + (report ? 0 : resolvedTypes[ci].label.length * 5.5);
    if (columnFormats?.[columns[ci]]?.width) return columnFormats[columns[ci]].width;
    return Math.round(Math.min(Math.max(header, letters * LETTER + 26, 60), Math.max(300, header)));
  }), [columns, saidAll, rows, colTypes, styles, columnFormats, resolvedTypes, report]);

  // The widths on screen, so that nothing moves when they start to be ours.
  const widthsNow = useCallback((th) => {
    const cells = [...(th?.parentElement?.querySelectorAll("th[data-col]") || [])];
    const now = [...naturalWidths];
    for (const c of cells) if (c.offsetWidth) now[Number(c.dataset.col)] = c.offsetWidth;
    return now;
  }, [naturalWidths]);

  /* ─── handlers: column resize ─── */
  const handleResizeStart = useCallback((e, colIndex) => {
    e.preventDefault();
    e.stopPropagation();
    const startX = e.clientX;
    const currentWidths = columnWidths || widthsNow(e.currentTarget.closest("th"));
    const startWidth = currentWidths[colIndex];

    const onMove = (me) => {
      const delta = me.clientX - startX;
      const newWidth = Math.max(40, startWidth + delta);
      setColumnWidths((prev) => {
        const ws = [...(prev || currentWidths)];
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
  }, [columnWidths, widthsNow]);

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
      const from = contextMenu?.returnFocus;
      setColumnWidths((prev) => prev || widthsNow(from));
    }
    setContextMenu(null);
  }, [contextMenu, widthsNow]);

  /* ─── handlers: cell click to copy ─── */
  const handleCellClick = useCallback((rowIdx, colIdx, value) => {
    if (onCellClick) onCellClick(rowIdx, colIdx, value);
    const text = value === null || value === undefined ? "" : String(value);
    copyText(text).then((done) => {
      if (!done) return; // the flash says that it was copied
      setCopiedCell({ row: rowIdx, col: colIdx });
      if (copiedTimeout.current) clearTimeout(copiedTimeout.current);
      copiedTimeout.current = setTimeout(() => setCopiedCell(null), 500);
    });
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
    const colNames = visibleCols.map((i) => labels[i]);
    const selectedData = [...selectedRows].sort((a, b) => a - b).map((ri) => {
      return visibleCols.map((ci) => sortedRows[ri][ci]);
    });
    saveFile("export.csv", csvText(colNames, selectedData));
  }, [selectedRows, sortedRows, effectiveOrder, labels]);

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
    const ws = columnWidths || naturalWidths;
    /* left offsets */
    let leftAcc = 0;
    for (const ci of effectiveOrder) {
      if (pinnedLeft.has(ci)) {
        offsets[ci] = { side: "left", offset: leftAcc };
        leftAcc += ws[ci];
      }
    }
    /* right offsets */
    let rightAcc = 0;
    for (let k = effectiveOrder.length - 1; k >= 0; k--) {
      const ci = effectiveOrder[k];
      if (pinnedRight.has(ci)) {
        offsets[ci] = { side: "right", offset: rightAcc };
        rightAcc += ws[ci];
      }
    }
    return offsets;
  }, [effectiveOrder, pinnedLeft, pinnedRight, columnWidths, naturalWidths]);

  const wrapping = wrapText && sortedRows.length <= WRAP_ROWS;
  const useVirtual = sortedRows.length > VIRTUAL_THRESHOLD && !groupTree && !wrapping;
  // Virtualized rendering puts the header in one <table> and the body rows
  // in a separate <table>. Browsers compute auto column widths from each
  // table's own content, so the two tables drift apart and headers stop
  // lining up over the data. Force tableLayout: fixed (with the widths the
  // text needs when the user hasn't resized) for the virtual path so both
  // tables share the same column geometry.
  const hasFixedWidths = columnWidths !== null || useVirtual;
  const fixedWidths = columnWidths || naturalWidths;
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

  function renderHeaderCell(ci) {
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
      ...look?.head(ci),
      cursor: "pointer",
      userSelect: "none",
      width: hasFixedWidths ? fixedWidths[ci] : columnFormats?.[columns[ci]]?.width ?? undefined,
      minWidth: hasFixedWidths ? fixedWidths[ci] : columnFormats?.[columns[ci]]?.width ?? undefined,
      position: pinInfo ? "sticky" : "relative",
      left: pinInfo?.side === "left" ? pinInfo.offset : undefined,
      right: pinInfo?.side === "right" ? pinInfo.offset : undefined,
      zIndex: pinInfo ? 3 : 2,
      background: look?.head(ci)?.background || "var(--havn-bg)",
      borderLeft: isPinnedL ? "2px solid var(--havn-accent)" : undefined,
      borderRight: isPinnedR ? "2px solid var(--havn-accent)" : undefined,
    };

    return (
      <th
        key={ci}
        data-col={ci}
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
        title={`${said[ci]}: click to sort, Shift+click to sort by several, right-click to pin`}
        draggable
        onDragStart={(e) => handleDragStart(e, ci)}
        onDragOver={handleDragOver}
        onDrop={(e) => handleDrop(e, ci)}
        role="columnheader"
        scope="col"
        aria-sort={isActive ? (sortEntry.dir === "asc" ? "ascending" : "descending") : "none"}
      >
        <span style={{ ...S.thInner, ...(report && (look?.head(ci)?.textAlign || colTypes[ci] === TYPE_NUMBER) ? { justifyContent: { left: "flex-start", center: "center" }[look?.head(ci)?.textAlign] || "flex-end" } : {}) }}>
          {hiddenColumns?.[columns[ci]] ? (
            <span style={S.maskIcon} role="img" aria-label="Hidden from you" title="Hidden from you. An administrator can give you access.">&#x1F512;</span>
          ) : maskedColumns && maskedColumns[columns[ci]] && (
            <span style={S.maskIcon} title={`Masked: ${maskedColumns[columns[ci]]}`}>&#x1F6E1;</span>
          )}
          <span style={S.thName}>{said[ci]}</span>
          {!report && <span style={{ ...S.typeSymbol, color: sym.color }}>{sym.label}</span>}
          {(isActive || !report) && (
            <span style={{ ...S.sortIcon, ...(report ? { marginLeft: 0 } : {}), color: isActive ? "var(--havn-accent)" : "var(--havn-text-dim)" }}>
              {isActive
                ? (sortEntry.dir === "asc" ? "\u25B2" : "\u25BC") + (sortCols.length > 1 ? String(sortIndex + 1) : "")
                : "\u25B4\u25BE"}
            </span>
          )}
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
                aria-label={`Filter ${labels[ci]}`}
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
    const formatted = formatCell(value, ct, styles[ci]);
    const isCopied = copiedCell && copiedCell.row === rowIdx && copiedCell.col === ci;
    const isNumeric = ct === TYPE_NUMBER;
    const pinInfo = pinnedOffsets[ci];

    // Conditional formatting: check rules for this column/value
    const ruled = ruleStyle(conditionalRules, [columns[ci], labels[ci]], value);

    const style = {
      ...S.td,
      textAlign: isNumeric ? "right" : "left",
      whiteSpace: wrapping ? "normal" : "nowrap",
      backgroundColor: isCopied ? "rgba(99,102,241,0.2)" : pinInfo ? "var(--havn-bg)" : isOddRow ? "rgba(128,128,128,0.04)" : "transparent",
      ...look?.cell(value, ci, rowIdx),
      ...(isCopied ? { backgroundColor: "rgba(99,102,241,0.2)" } : pinInfo ? { backgroundColor: "var(--havn-bg)" } : {}),
      ...ruled,
      transition: isCopied ? "background-color 0.5s" : undefined,
      width: hasFixedWidths ? fixedWidths[ci] : columnFormats?.[columns[ci]]?.width ?? undefined,
      minWidth: hasFixedWidths ? fixedWidths[ci] : columnFormats?.[columns[ci]]?.width ?? undefined,
      position: pinInfo ? "sticky" : undefined,
      left: pinInfo?.side === "left" ? pinInfo.offset : undefined,
      right: pinInfo?.side === "right" ? pinInfo.offset : undefined,
      zIndex: pinInfo ? 1 : undefined,
    };

    return (
      <td
        key={ci}
        {...counted(columns[ci], isNumeric, value, false, styles[ci]?.write ? cellSize(columnFormats?.[columns[ci]]) : 1)}
        style={style}
        title={value === null ? "" : String(value)}
        onClick={() => handleCellClick(rowIdx, ci, value)}
      >
        {value === null ? <span style={S.null}>{hiddenColumns?.[columns[ci]] ? "hidden" : report ? missingText(colTypes, ci, named) : "NULL"}</span> : formatted}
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

  function renderLine({ row, i, sum }) {
    if (!sum) return renderDataRow(row, i, i % 2 === 1);
    return (
      <tr key={`sum ${i}`} data-sum="" style={{ height: useVirtual ? ROW_HEIGHT : undefined }}>
        {showSelectCol && <td style={S.td} />}
        {effectiveOrder.map((ci) => (
          <td key={ci} style={{ ...S.td, fontWeight: 600, whiteSpace: "nowrap", textAlign: look?.head(ci)?.textAlign || (colTypes[ci] === TYPE_NUMBER ? "right" : "left"), width: hasFixedWidths ? fixedWidths[ci] : undefined, minWidth: hasFixedWidths ? fixedWidths[ci] : undefined }}>
            {ci === sum.at ? `Total ${formatCell(sum.of, colTypes[ci], styles[ci]) ?? missingText(colTypes, ci, named)}` : sum.values[ci] === null ? "" : formatNumber(sum.values[ci], styles[ci])}
          </td>
        ))}
      </tr>
    );
  }

  function renderGroupRows() {
    if (!flatGroupRows) return null;
    return flatGroupRows.map((item) => {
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
                {node.subtotals[ci] !== null ? formatNumber(node.subtotals[ci], styles[ci]) : ""}
              </td>
            ))}
          </tr>
        );
      }
      const { rowIndex, depth } = item;
      return renderDataRow(sortedRows[rowIndex], rowIndex, rowIndex % 2 === 1, depth * 20);
    });
  }

  function renderTotals() {
    const totalLabel = truncated && !totals && filteredRows === rows ? `Total of the first ${formatNumber(rows.length)} rows` : "Total";
    return (
      <tr>
        {showSelectCol && <td style={S.td} />}
        {effectiveOrder.map((ci, at) => {
          const pinInfo = pinnedOffsets[ci];
          return (
            <td
              key={ci}
              style={{
                ...S.td,
                ...S.total,
                textAlign: look?.head(ci)?.textAlign || (colTypes[ci] === TYPE_NUMBER ? "right" : "left"),
                width: hasFixedWidths ? fixedWidths[ci] : undefined,
                minWidth: hasFixedWidths ? fixedWidths[ci] : undefined,
                position: pinInfo ? "sticky" : undefined,
                left: pinInfo?.side === "left" ? pinInfo.offset : undefined,
                right: pinInfo?.side === "right" ? pinInfo.offset : undefined,
              }}
            >
              {summaryRow[ci] !== null ? formatNumber(summaryRow[ci], styles[ci]) : at === 0 ? totalLabel : ""}
            </td>
          );
        })}
      </tr>
    );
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

  const tableStyle = report ? { ...S.table, ...S.reportTable, ...look?.table } : S.table;

  /* ─── virtual body ─── */
  function renderVirtualBody() {
    const totalHeight = lines.length * ROW_HEIGHT;
    const containerHeight = height || 400;
    const startIdx = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
    const endIdx = Math.min(lines.length, Math.ceil((scrollTop + containerHeight) / ROW_HEIGHT) + OVERSCAN);

    return (
      <div
        ref={scroller}
        style={scrollStyle}
        onScroll={handleScroll}
      >
        {/* The header lives in its own <table> here, so the TABLE is what
            sticks: a sticky <thead> cannot leave its parent table, and this
            one is a single row tall. */}
        <table
          className="havn-sortable-table"
          style={{ ...tableStyle, tableLayout: hasFixedWidths ? "fixed" : undefined, position: "sticky", top: 0, zIndex: 4 }}
        >
          <thead>
            <tr>
              {showSelectCol && (
                <th style={{ ...S.th, width: 32, minWidth: 32, textAlign: "center" }}>
                  <input type="checkbox" checked={selectedRows.size === sortedRows.length && sortedRows.length > 0} onChange={handleSelectAll} aria-label="Select all rows" style={{ cursor: "pointer" }} />
                </th>
              )}
              {effectiveOrder.map((ci) => renderHeaderCell(ci))}
            </tr>
            {showFilters && renderFilterRow()}
          </thead>
        </table>
        <div style={{ height: totalHeight, position: "relative" }}>
          <table style={{ ...tableStyle, tableLayout: hasFixedWidths ? "fixed" : undefined, position: "absolute", top: startIdx * ROW_HEIGHT, width: "100%" }}>
            <tbody>
              {lines.slice(startIdx, endIdx).map(renderLine)}
            </tbody>
          </table>
        </div>
        {summaryRow && (
          <table data-totals="" style={{ ...tableStyle, ...S.totals, tableLayout: "fixed" }}>
            <tbody>{renderTotals()}</tbody>
          </table>
        )}
      </div>
    );
  }

  /* ─── regular body ─── */
  function renderRegularBody() {
    return (
      <div ref={scroller} style={scrollStyle}>
        <table className="havn-sortable-table" style={{ ...tableStyle, tableLayout: hasFixedWidths ? "fixed" : undefined }}>
          <thead style={{ position: "sticky", top: 0, zIndex: 4 }}>
            <tr>
              {showSelectCol && (
                <th style={{ ...S.th, width: 32, minWidth: 32, textAlign: "center", zIndex: 2, background: "var(--havn-bg)" }}>
                  <input type="checkbox" checked={selectedRows.size === sortedRows.length && sortedRows.length > 0} onChange={handleSelectAll} aria-label="Select all rows" style={{ cursor: "pointer" }} />
                </th>
              )}
              {effectiveOrder.map((ci) => renderHeaderCell(ci))}
            </tr>
            {showFilters && renderFilterRow()}
          </thead>
          <tbody>
            {groupTree
              ? renderGroupRows()
              : lines.map(renderLine)}
          </tbody>
          {summaryRow && <tfoot style={S.totals}>{renderTotals()}</tfoot>}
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
        columns={labels} contextMenuRef={contextMenuRef} handlePin={handlePin} x={x} y={y}
        colIndex={colIndex} isPinned={isPinned}
      />
    );
  }

  return (
    <div
      ref={rootRef}
      className={report ? "havn-report-table" : undefined}
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        minHeight: 0,
        ...(fill ? { flex: "1 1 0px", height: "100%" } : {}),
      }}
    >
      <TableToolbar
        columns={labels} hiddenCols={hiddenCols} setHiddenCols={setHiddenCols} wrapText={wrapText}
        setWrapText={setWrapText} canWrap={sortedRows.length <= WRAP_ROWS} showFilters={showFilters} setShowFilters={setShowFilters}
        selectedRows={selectedRows} showColumnMenu={showColumnMenu}
        setShowColumnMenu={setShowColumnMenu} columnMenuRef={columnMenuRef}
        columnMenuBtnRef={columnMenuBtnRef} handleExportSelected={handleExportSelected}
        showSelectCol={showSelectCol} lead={toolbarLead} tail={toolbarTail} report={report}
      />
      {useVirtual ? renderVirtualBody() : renderRegularBody()}
      {apart?.length > 0 && <div style={S.apart}>{withoutText(apart, $locale(), (c) => labels[columns.indexOf(c)], (c, v) => formatCell(v, colTypes[columns.indexOf(c)], styles[columns.indexOf(c)]))}</div>}
      {countBelow && <RowsBelow box={scroller}>{sortedRows.length}</RowsBelow>}
      {renderContextMenu()}
    </div>
  );
}
