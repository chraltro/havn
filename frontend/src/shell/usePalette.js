import { useState, useEffect, useRef } from "react";

/** Whether the command palette is open, and where focus returns when it closes. */
export function usePalette() {
  // Command palette state
  const [paletteOpen, setPaletteOpen] = useState(false);
  // Where focus was when the palette opened. Closing it (Escape, or an
  // action that does not move focus itself) used to drop focus on <body>,
  // so a keyboard user had to tab in from the top of the page again.
  const paletteOpenRef = useRef(false);
  const paletteReturnFocusRef = useRef(null);
  paletteOpenRef.current = paletteOpen;
  function rememberFocusForPalette() {
    if (!paletteOpenRef.current) paletteReturnFocusRef.current = document.activeElement;
  }
  const paletteWasOpenRef = useRef(false);
  useEffect(() => {
    if (paletteOpen) { paletteWasOpenRef.current = true; return; }
    if (!paletteWasOpenRef.current) return;
    paletteWasOpenRef.current = false;
    const el = paletteReturnFocusRef.current;
    paletteReturnFocusRef.current = null;
    const focusLost = !document.activeElement || document.activeElement === document.body;
    if (focusLost && el && el !== document.body && document.contains(el) && typeof el.focus === "function") el.focus();
  }, [paletteOpen]);

  return { paletteOpen, setPaletteOpen, rememberFocusForPalette };
}
