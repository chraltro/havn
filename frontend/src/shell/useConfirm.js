import { useState, useRef } from "react";

/** The app's confirm dialog: `await showConfirm(...)` resolves to the user's answer. */
export function useConfirm() {
  // Generic confirm dialog state (replaces browser confirm())
  const [confirmDialog, setConfirmDialog] = useState(null);
  const confirmResolveRef = useRef(null);
  function showConfirm(title, body, confirmLabel = "Confirm", danger = false) {
    return new Promise((resolve) => {
      confirmResolveRef.current = resolve;
      setConfirmDialog({ title, body, confirmLabel, danger });
    });
  }
  function resolveConfirm(result) {
    setConfirmDialog(null);
    if (confirmResolveRef.current) {
      confirmResolveRef.current(result);
      confirmResolveRef.current = null;
    }
  }

  return { confirmDialog, showConfirm, resolveConfirm };
}
