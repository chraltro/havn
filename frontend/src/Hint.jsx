import React, { useState, useEffect, useRef, useCallback } from "react";
import { useActiveHint } from "./HintSystem";
import { PHONE_QUERY } from "./usePhone";

/**
 * Contextual hint card — renders the currently active hint near its target element.
 * Positioned via a `target` CSS selector (data-havn-hint attribute).
 * If the target is not on this page, a hint with an action falls back to the
 * bottom-right corner; one without an action only explains the target, so it
 * stays hidden instead of covering the controls of another page.
 */
export default function Hint({ onNavigate, page }) {
  const activeHint = useActiveHint();
  const [pos, setPos] = useState(null);
  const [visible, setVisible] = useState(false);
  const cardRef = useRef(null);

  const computePosition = useCallback(() => {
    if (!activeHint) {
      setVisible(false);
      return;
    }

    let target = activeHint.target
      ? document.querySelector(activeHint.target)
      : null;
    // A target with nothing in it (a result card that has gone away) is no place
    // to point at: the card would sit over whatever is next to it.
    if (target && target.getBoundingClientRect().height === 0) target = null;

    if (!target && !activeHint.action) {
      setPos(null);
      setVisible(false);
      return;
    }

    // A phone has no free corner: wherever the card goes it covers the
    // controls of the page for as long as it shows.
    if (window.matchMedia?.(PHONE_QUERY)?.matches) {
      setPos(null);
      setVisible(false);
      return;
    }

    if (!target) {
      // Fall back to bottom-right corner
      setPos({
        position: "fixed",
        bottom: 72,
        right: 16,
        top: "auto",
        left: "auto",
      });
      setVisible(true);
      return;
    }

    const rect = target.getBoundingClientRect();
    // The card's real size once it is on screen: a fixed 120px guess put a
    // hint with longer text over the very control it points at.
    const cardW = cardRef.current?.offsetWidth || 300;
    const cardH = cardRef.current?.offsetHeight || 120;
    const gap = 10;
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    // Try placing below the target
    let top = rect.bottom + gap;
    let left = rect.left + rect.width / 2 - cardW / 2;

    // If it would go below viewport, place above
    if (top + cardH > vh - 60) {
      top = rect.top - cardH - gap;
      // A target as tall as the page has no room above either: stay inside it,
      // not on the tabs and toolbar over it.
      if (top < 8) top = rect.bottom - cardH - gap;
    }

    // Clamp horizontal
    left = Math.max(8, Math.min(vw - cardW - 8, left));
    // Clamp vertical
    top = Math.max(8, Math.min(vh - cardH - 60, top));

    setPos({
      position: "fixed",
      top,
      left,
      bottom: "auto",
      right: "auto",
    });
    setVisible(true);
  }, [activeHint, page]);

  useEffect(() => {
    computePosition();
    // Once more after the card has rendered and can be measured.
    const raf = requestAnimationFrame(() => computePosition());
    return () => cancelAnimationFrame(raf);
  }, [computePosition]);

  useEffect(() => {
    if (!activeHint) return;
    window.addEventListener("resize", computePosition);
    window.addEventListener("scroll", computePosition, true);
    return () => {
      window.removeEventListener("resize", computePosition);
      window.removeEventListener("scroll", computePosition, true);
    };
  }, [activeHint, computePosition]);

  if (!activeHint || !pos) return null;

  const handleAction = () => {
    if (activeHint.action?.navigate && onNavigate) {
      onNavigate(activeHint.action.navigate);
    }
    if (activeHint.action?.callback) {
      activeHint.action.callback();
    }
    activeHint.dismiss();
  };

  return (
    <div
      ref={cardRef}
      role="status"
      style={{
        ...styles.card,
        ...pos,
        opacity: visible ? 1 : 0,
        transform: visible ? "translateY(0)" : "translateY(6px)",
      }}
    >
      <div style={styles.content}>
        <span style={styles.icon}>*</span>
        <p style={styles.text}>{activeHint.text}</p>
      </div>
      <div style={styles.buttons}>
        {activeHint.action?.label && (
          <button onClick={handleAction} style={styles.primaryBtn}>
            {activeHint.action.label}
          </button>
        )}
        <button onClick={() => activeHint.dismiss()} style={styles.dismissBtn}>
          Got it
        </button>
      </div>
    </div>
  );
}

const styles = {
  card: {
    maxWidth: 300,
    background: "var(--havn-bg-secondary)",
    border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius-lg, 8px)",
    padding: "12px 14px",
    boxShadow: "0 4px 16px rgba(0,0,0,0.15)",
    zIndex: 9000,
    transition: "opacity 0.2s ease, transform 0.2s ease",
    pointerEvents: "auto",
  },
  content: {
    display: "flex",
    gap: "8px",
    alignItems: "flex-start",
    marginBottom: "10px",
  },
  icon: {
    flexShrink: 0,
    width: "18px",
    height: "18px",
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    borderRadius: "50%",
    background: "var(--havn-bg-tertiary)",
    color: "var(--havn-accent)",
    fontSize: "12px",
    fontWeight: 700,
    marginTop: "1px",
  },
  text: {
    margin: 0,
    fontSize: "12px",
    lineHeight: 1.5,
    color: "var(--havn-text-secondary)",
  },
  buttons: {
    display: "flex",
    gap: "6px",
    justifyContent: "flex-end",
  },
  primaryBtn: {
    padding: "4px 12px",
    background: "var(--havn-accent)",
    border: "none",
    borderRadius: "var(--havn-radius, 4px)",
    color: "var(--havn-bg)",
    cursor: "pointer",
    fontSize: "11px",
    fontWeight: 600,
  },
  dismissBtn: {
    padding: "4px 12px",
    background: "none",
    border: "1px solid var(--havn-border-light)",
    borderRadius: "var(--havn-radius, 4px)",
    // text-dim on the card background was too faint to read as a button.
    color: "var(--havn-text-secondary)",
    cursor: "pointer",
    fontSize: "11px",
  },
};
