import React, { useState, useEffect, useRef } from "react";
import { useActiveHint, useHintSettings } from "./HintSystem";
import { PHONE_QUERY } from "./usePhone";
import { $t } from "./words";

/** Whether what the tip explains (its `target`, a data-havn-hint attribute) is on this page, with something in it. */
const isThere = (hint) => !!hint.target && !!document.querySelector(hint.target)?.getBoundingClientRect().height;

/**
 * The tip for what is being done now, in the line over the output, which is
 * there already: nothing moves when it comes. It is not there on a phone,
 * whose page has no line to spare. One without an action only explains its target, so it
 * stays away where that is not shown.
 *
 * Nothing moves under the hand of who is working: a tip comes when a page has just been opened, and goes when it is
 * pressed away or the page is left.
 */
export default function Hint({ onNavigate, page }) {
  const activeHint = useActiveHint();
  const { setTips, setWaiting, tips } = useHintSettings();
  const [shown, setShown] = useState(null);
  const used = useRef(false);
  const id = activeHint?.id;

  useEffect(() => {
    used.current = false;
    setShown(null);
    const use = () => { used.current = true; };
    window.addEventListener("pointerdown", use, true);
    window.addEventListener("keydown", use, true);
    return () => {
      window.removeEventListener("pointerdown", use, true);
      window.removeEventListener("keydown", use, true);
    };
  }, [page]);

  useEffect(() => {
    if (!activeHint) return undefined;
    const look = () => {
      const fits = !used.current && !window.matchMedia?.(PHONE_QUERY)?.matches && (!!activeHint.action || isThere(activeHint));
      setWaiting(!fits);
      if (fits) setShown(activeHint);
    };
    look();
    // Once more when what it explains has been drawn.
    const soon = requestAnimationFrame(look);
    return () => { cancelAnimationFrame(soon); setWaiting(false); };
  }, [id, page]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!shown || !tips) return null;

  const away = () => { shown.dismiss(); setShown(null); };
  const handleAction = () => {
    if (shown.action?.navigate && onNavigate) {
      onNavigate(shown.action.navigate);
    }
    if (shown.action?.callback) {
      shown.action.callback();
    }
    away();
  };

  return (
    <div role="status" style={styles.line}>
      <p style={styles.text} title={$t(shown.text)}><strong style={styles.lead}>Tip</strong> {$t(shown.text)}</p>
      {shown.action?.label && (
        <button onClick={handleAction} style={styles.primaryBtn}>
          {$t(shown.action.label)}
        </button>
      )}
      <button onClick={away} style={styles.dismissBtn}>Got it</button>
      <button onClick={() => setTips(false)} style={styles.dismissBtn} title="They can be turned on again under Settings, Experience">Turn off tips</button>
    </div>
  );
}

const button = { flexShrink: 0, padding: "1px 8px", borderRadius: "var(--havn-radius, 4px)", cursor: "pointer", fontSize: "11px", whiteSpace: "nowrap" };
const styles = {
  line: { flex: "1 1 auto", minWidth: 0, display: "flex", alignItems: "center", gap: 8, margin: "-4px 0", fontWeight: 400 },
  lead: { color: "var(--havn-accent)", marginRight: 4 },
  text: {
    flex: 1,
    minWidth: 0,
    margin: 0,
    fontSize: "12px",
    lineHeight: "18px",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
    color: "var(--havn-text-secondary)",
  },
  primaryBtn: { ...button, background: "var(--havn-accent)", border: "none", color: "var(--havn-bg)", fontWeight: 600 },
  // text-dim on this background was too faint to read as a button.
  dismissBtn: { ...button, background: "none", border: "1px solid var(--havn-border-light)", color: "var(--havn-text-secondary)" },
};
