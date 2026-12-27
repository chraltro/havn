import { useEffect, useRef } from "react";
import { SECTIONS } from "../navigation";

/** App-wide keyboard shortcuts. */
export function useShortcuts({ navigateToTab, setPaletteOpen, rememberFocusForPalette, sections = SECTIONS }) {
  // Keyboard shortcuts: Alt+1..6 for sections, Ctrl/Cmd+K for the command
  // palette, Ctrl/Cmd+S to save the open file. The handler is registered once,
  // so it reads the current save function through a ref.
  const saveShortcutRef = useRef(null);
  const sectionsRef = useRef(sections);
  sectionsRef.current = sections;
  // Ctrl+K / Cmd+K opens the command palette from anywhere, the code editor
  // included. It is caught in the capture phase, before the event reaches the
  // focused element: Monaco treats Ctrl+K as the first key of a chord
  // (Ctrl+K Ctrl+C ...) and stops the event, so a listener in the bubble phase
  // never saw it while the editor had focus and the shortcut did nothing.
  useEffect(() => {
    function handlePaletteKey(e) {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        e.stopPropagation();
        rememberFocusForPalette();
        setPaletteOpen((v) => !v);
      }
    }
    window.addEventListener("keydown", handlePaletteKey, true);
    return () => window.removeEventListener("keydown", handlePaletteKey, true);
  }, []);

  useEffect(() => {
    function handleKeyDown(e) {
      // Ctrl+S / Cmd+S — save the file in the editor instead of the page
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s") {
        if (saveShortcutRef.current) {
          e.preventDefault();
          saveShortcutRef.current();
        }
        return;
      }
      if (!e.altKey) return;
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      const num = parseInt(e.key);
      // The sections as the rail shows them to this role, in the rail's order.
      const shown = sectionsRef.current;
      if (num >= 1 && num <= shown.length) {
        e.preventDefault();
        const section = shown[num - 1];
        navigateToTab(section.tabs[0] || section.id);
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, []);

  return { saveShortcutRef };
}
