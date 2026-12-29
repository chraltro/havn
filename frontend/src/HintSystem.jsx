import React, { createContext, useContext, useState, useCallback, useEffect, useMemo, useRef } from "react";
import { HINTS } from "./hints";

const STORAGE_KEY = "havn_dismissed_hints";
const STALE_STORAGE_KEY = "havn_hint_stale_timestamps";
const OFF_KEY = "havn_tips_off";

function loadDismissed() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveDismissed(ids) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(ids));
}

function loadStaleTimestamps() {
  try {
    return JSON.parse(localStorage.getItem(STALE_STORAGE_KEY) || "{}");
  } catch {
    return {};
  }
}

function saveStaleTimestamps(ts) {
  localStorage.setItem(STALE_STORAGE_KEY, JSON.stringify(ts));
}

const HintContext = createContext(null);

export function HintProvider({ children }) {
  const [dismissed, setDismissed] = useState(loadDismissed);
  const [hintState, setHintState] = useState({});
  const [activeHintId, setActiveHintId] = useState(null);
  const [tips, setTipsOn] = useState(() => localStorage.getItem(OFF_KEY) !== "true");
  // The tip has not been shown yet, so its time does not run.
  const [waiting, setWaiting] = useState(false);
  const autoTimerRef = useRef(null);

  // Evaluate which hint should be active based on current state
  const evaluateHints = useCallback(() => {
    const now = Date.now();
    const staleTs = loadStaleTimestamps();

    // Find all eligible hints sorted by priority (lower = higher priority)
    const eligible = HINTS
      .filter((hint) => {
        // Check if dismissed (non-repeatable)
        if (!hint.repeatable && dismissed.includes(hint.id)) return false;

        // Check repeatable hints (stale connector) — 7-day cooldown
        if (hint.repeatable && staleTs[hint.id]) {
          const cooldownMs = 7 * 24 * 60 * 60 * 1000;
          if (now - staleTs[hint.id] < cooldownMs) return false;
        }

        // Check condition
        if (!hint.condition) return false;
        return hint.condition(hintState);
      })
      .sort((a, b) => a.priority - b.priority);

    const next = tips && eligible.length > 0 ? eligible[0].id : null;
    setActiveHintId((prev) => {
      if (prev === next) return prev;
      return next;
    });
  }, [hintState, dismissed, tips]);

  useEffect(() => {
    evaluateHints();
  }, [evaluateHints]);

  // Auto-dismiss timer
  useEffect(() => {
    if (autoTimerRef.current) {
      clearTimeout(autoTimerRef.current);
      autoTimerRef.current = null;
    }
    if (!activeHintId || waiting) return;

    const hint = HINTS.find((h) => h.id === activeHintId);
    const timeout = hint?.autoDismissMs ?? 15000;

    autoTimerRef.current = setTimeout(() => {
      dismiss(activeHintId);
    }, timeout);

    return () => {
      if (autoTimerRef.current) {
        clearTimeout(autoTimerRef.current);
        autoTimerRef.current = null;
      }
    };
  }, [activeHintId, waiting]);

  const dismiss = useCallback((id) => {
    const hint = HINTS.find((h) => h.id === id);
    if (hint?.repeatable) {
      // Store timestamp instead of permanent dismiss
      const ts = loadStaleTimestamps();
      ts[id] = Date.now();
      saveStaleTimestamps(ts);
    } else {
      setDismissed((prev) => {
        const next = prev.includes(id) ? prev : [...prev, id];
        saveDismissed(next);
        return next;
      });
    }
    setActiveHintId((prev) => (prev === id ? null : prev));
  }, []);

  const setTrigger = useCallback((key, value) => {
    setHintState((prev) => {
      if (prev[key] === value) return prev;
      return { ...prev, [key]: value };
    });
  }, []);

  // Listen for "new run started" so we can clear the "Pipeline complete"
  // hint left over from the previous run. PipelineContext dispatches this
  // when startAndConnect fires.
  useEffect(() => {
    const handler = () => {
      setHintState((prev) => {
        if (!prev.pipelineJustCompleted) return prev;
        return { ...prev, pipelineJustCompleted: false };
      });
      setActiveHintId((prev) =>
        prev === 'first-pipeline-complete' ? null : prev
      );
    };
    window.addEventListener('havn_dismiss_completion_hints', handler);
    return () => window.removeEventListener('havn_dismiss_completion_hints', handler);
  }, []);

  const resetHints = useCallback(() => {
    localStorage.removeItem(STORAGE_KEY);
    localStorage.removeItem(STALE_STORAGE_KEY);
    setDismissed([]);
    setActiveHintId(null);
  }, []);

  const setTips = useCallback((on) => {
    if (on) localStorage.removeItem(OFF_KEY);
    else localStorage.setItem(OFF_KEY, "true");
    setTipsOn(on);
  }, []);

  const totalHints = HINTS.length;
  const dismissedCount = dismissed.length;

  const ctx = {
    activeHintId,
    dismissed,
    hintState,
    setTrigger,
    dismiss,
    resetHints,
    totalHints,
    dismissedCount,
    tips,
    setTips,
    setWaiting,
  };

  return (
    <HintContext.Provider value={ctx}>
      {children}
    </HintContext.Provider>
  );
}

/**
 * Hook: returns { visible, dismiss, hint } for a given hint ID.
 * Components use this to check if their hint should be shown.
 */
export function useHint(id) {
  const ctx = useContext(HintContext);
  if (!ctx) return { visible: false, dismiss: () => {}, hint: null };

  const visible = ctx.activeHintId === id;
  const hint = HINTS.find((h) => h.id === id);

  return {
    visible,
    dismiss: () => ctx.dismiss(id),
    hint,
  };
}

/**
 * Hook: returns the setTrigger function for imperative use.
 */
export function useHintTriggerFn() {
  const ctx = useContext(HintContext);
  return ctx ? ctx.setTrigger : () => {};
}

/**
 * Hook: whether tips are on, setTips, resetHints and hint counts, for Settings.
 */
export function useHintSettings() {
  const ctx = useContext(HintContext);
  if (!ctx) return { resetHints: () => {}, totalHints: 0, dismissedCount: 0, tips: true, setTips: () => {}, setWaiting: () => {} };
  return {
    resetHints: ctx.resetHints,
    totalHints: ctx.totalHints,
    dismissedCount: ctx.dismissedCount,
    tips: ctx.tips,
    setTips: ctx.setTips,
    setWaiting: ctx.setWaiting,
  };
}

/**
 * Hook: returns the active hint for rendering in the Hint component.
 */
export function useActiveHint() {
  const ctx = useContext(HintContext);
  const id = ctx?.activeHintId;
  const dismiss = ctx?.dismiss;
  return useMemo(() => {
    const hint = id && HINTS.find((h) => h.id === id);
    return hint ? { ...hint, dismiss: () => dismiss(hint.id) } : null;
  }, [id, dismiss]);
}
