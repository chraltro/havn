import { useState, useEffect, useRef } from "react";
import { api } from "../api";
import { buildCompletions, applyCompletionText, caretCoordinates, completionFits } from "./queryAutocomplete";
import { AC_WIDTH, AC_MAX_HEIGHT } from "./styles";

/** Autocomplete state of the query editor: what to suggest, where the list goes, and inserting a pick. */
export function useCompletions({ sqlRef, setSql, tables, textareaRef }) {
  // Autocomplete state
  const [acItems, setAcItems] = useState([]);
  const [acIndex, setAcIndex] = useState(0);
  const [acPos, setAcPos] = useState({ left: 0, top: 0 });
  const acListRef = useRef(null);
  const acSuppressRef = useRef(false); // true while a completion is being inserted
  const lastInputAtRef = useRef(0);
  const acNavigatedRef = useRef(false); // the user moved through the list with the arrows
  const colCacheRef = useRef({}); // schema.table -> columns[]
  const acRequestRef = useRef(0); // monotonic id to drop stale autocomplete responses

  // Any resize of the editor (its own handles, the app's sidebars and output
  // panel, the window) rewraps the text and moves the caret away from the list.
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta || typeof ResizeObserver === "undefined") return;
    let first = true;
    const ro = new ResizeObserver(() => {
      if (first) { first = false; return; } // the initial observation is not a resize
      hideCompletions();
    });
    ro.observe(ta);
    return () => ro.disconnect();
  }, []);

  // Keep the highlighted suggestion in view while arrowing through the list.
  useEffect(() => {
    // Scroll only the list: scrollIntoView would also scroll the panel's
    // overflow:hidden ancestors, shifting the editor with no way back.
    const list = acListRef.current;
    const el = list?.children[acIndex];
    if (!el) return;
    if (el.offsetTop < list.scrollTop) list.scrollTop = el.offsetTop;
    else if (el.offsetTop + el.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = el.offsetTop + el.offsetHeight - list.clientHeight;
    }
  }, [acIndex, acItems]);

  function hideCompletions() {
    acRequestRef.current++; // a describeTable still in flight must not reopen the list
    acNavigatedRef.current = false;
    setAcItems([]);
  }

  function applyCompletion(item) {
    const ta = textareaRef.current;
    if (!ta || !item) return;
    if (ta.selectionStart !== ta.selectionEnd || !completionFits(sqlRef.current, ta.selectionStart, item)) { hideCompletions(); return; }
    const { value, cursor } = applyCompletionText(sqlRef.current, ta.selectionStart, item);
    hideCompletions();
    ta.focus();
    // Insert through the browser's editing command so Ctrl+Z undoes the
    // completion; assigning .value would wipe the undo history.
    ta.setSelectionRange(Math.max(0, ta.selectionStart - item.replace), ta.selectionStart);
    acSuppressRef.current = true;
    let inserted = false;
    try { inserted = document.execCommand("insertText", false, item.insert); } catch { /* unsupported */ }
    acSuppressRef.current = false;
    if (!inserted || ta.value !== value) setSql(value);
    ta.selectionStart = ta.selectionEnd = cursor;
  }

  async function getColumns(schema, table) {
    const key = `${schema}.${table}`;
    if (!colCacheRef.current[key]) {
      try {
        const info = await api.describeTable(schema, table);
        colCacheRef.current[key] = info.columns || [];
      } catch {
        colCacheRef.current[key] = []; // don't re-ask on every keystroke for a name that isn't a table
      }
    }
    return colCacheRef.current[key];
  }

  // Where the list goes: under the caret, or above it when the caret is near
  // the bottom of the panel. It floats over the toolbar instead of pushing it.
  function completionPosition(ta, cursor) {
    const wrapper = ta.parentElement;
    const area = wrapper.closest(".havn-query-area") || wrapper;
    const caret = caretCoordinates(ta, cursor);
    const top = caret.top - ta.scrollTop;
    const left = Math.max(4, Math.min(caret.left - ta.scrollLeft, wrapper.clientWidth - AC_WIDTH - 4));
    const areaRect = area.getBoundingClientRect();
    const wrapperTop = wrapper.getBoundingClientRect().top;
    const below = areaRect.bottom - (wrapperTop + top + caret.height) - 8;
    const above = wrapperTop + top - areaRect.top - 8;
    // Never taller than the room on its side: past the panel edge it would be clipped.
    if (below < AC_MAX_HEIGHT && above > below) {
      return { left, bottom: wrapper.clientHeight - top + 2, maxHeight: Math.max(60, Math.min(AC_MAX_HEIGHT, above)) };
    }
    return { left, top: top + caret.height + 2, maxHeight: Math.max(60, Math.min(AC_MAX_HEIGHT, below)) };
  }

  async function computeAutocomplete(value, cursor) {
    // Stamp this invocation so a slow describeTable response from an earlier
    // keystroke can't overwrite suggestions from a newer one.
    const reqId = ++acRequestRef.current;
    const items = await buildCompletions(value, cursor ?? value.length, tables, getColumns);
    if (acRequestRef.current !== reqId) return;
    const ta = textareaRef.current;
    if (!items.length || !ta || document.activeElement !== ta) { setAcItems([]); return; }
    setAcPos(completionPosition(ta, ta.selectionStart));
    acNavigatedRef.current = false;
    setAcItems(items);
    setAcIndex(0);
  }


  return {
    acItems, setAcItems, acIndex, setAcIndex, acPos, acListRef, acSuppressRef, lastInputAtRef,
    acNavigatedRef, acRequestRef, hideCompletions, applyCompletion, computeAutocomplete,
  };
}
