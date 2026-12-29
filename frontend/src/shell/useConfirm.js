import { useState, useRef } from "react";

/** The app's confirm dialog: `await showConfirm(...)` resolves to the user's answer. With `onlyOne` it only tells of something done, and has one button. */
export function useConfirm() {
  // Generic confirm dialog state (replaces browser confirm())
  const [confirmDialog, setConfirmDialog] = useState(null);
  const confirmResolveRef = useRef(null);
  function showConfirm(title, body, confirmLabel = "Confirm", danger = false, onlyOne = false) {
    return new Promise((resolve) => {
      confirmResolveRef.current = resolve;
      setConfirmDialog({ title, body, confirmLabel, danger, onlyOne });
    });
  }
  function resolveConfirm(result) {
    setConfirmDialog(null);
    if (confirmResolveRef.current) {
      confirmResolveRef.current(result);
      confirmResolveRef.current = null;
    }
  }

  // The same for a file that is not on disk as the editor last saw it: "keep", "load" or "overwrite".
  const [fileConflict, setFileConflict] = useState(null);
  const conflictResolveRef = useRef(null);
  function askConflict(conflict) {
    conflictResolveRef.current?.("keep");
    return new Promise((resolve) => {
      conflictResolveRef.current = resolve;
      setFileConflict(conflict);
    });
  }
  function resolveFileConflict(choice) {
    setFileConflict(null);
    conflictResolveRef.current?.(choice);
    conflictResolveRef.current = null;
  }

  return { confirmDialog, showConfirm, resolveConfirm, fileConflict, askConflict, resolveFileConflict };
}
