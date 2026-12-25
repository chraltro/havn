import React from "react";
import FocusTrap from "../FocusTrap";
import { styles } from "./styles";
import { blockerLines, targetPrompt } from "./references";

/**
 * What the rename could not see through, shown before anything is written.
 *
 * Renaming past a blocker is allowed but never the default: the index has
 * already said it cannot account for these places, so the person has to say
 * they know.
 *
 * The rename waits on the answer with focus still in Monaco, so the trap
 * takes focus (Cancel first, Tab reaches the confirm) and Escape cancels.
 */
export function BlockerDialog({ blocked, onAnswer }) {
  return (
    <FocusTrap style={styles.dialogBackdrop} labelledBy="havn-rename-blockers-title" onEscape={() => onAnswer(false)}>
      <div style={styles.dialog}>
        <div id="havn-rename-blockers-title" style={styles.dialogTitle}>
          {blocked.length} place{blocked.length === 1 ? "" : "s"} this rename cannot see through
        </div>
        <div style={styles.dialogBody}>
          {blockerLines(blocked).map((line, i) => (
            <div key={i} style={styles.dialogLine}>{line}</div>
          ))}
        </div>
        <div style={styles.dialogHint}>
          Renaming anyway leaves these untouched. They may need editing by hand.
        </div>
        <div style={styles.dialogButtons}>
          <button style={styles.dialogCancel} onClick={() => onAnswer(false)}>Cancel</button>
          <button style={styles.dialogConfirm} onClick={() => onAnswer(true)}>Rename anyway</button>
        </div>
      </div>
    </FocusTrap>
  );
}

/**
 * Confirm a rename that leaves the model on screen.
 *
 * `alias.column` and an unqualified column of a single upstream both resolve
 * to another model's column, and renaming it edits files the cursor was never
 * in. The rename still happens, but never without being named first.
 */
export function TargetDialog({ target, onAnswer }) {
  return (
    <FocusTrap style={styles.dialogBackdrop} labelledBy="havn-rename-target-title" onEscape={() => onAnswer(false)}>
      <div style={styles.dialog}>
        <div id="havn-rename-target-title" style={styles.dialogTitle}>{targetPrompt(target)}</div>
        <div style={styles.dialogHint}>
          This column belongs to another model. Every model that reads it is rewritten too.
        </div>
        <div style={styles.dialogButtons}>
          <button style={styles.dialogCancel} onClick={() => onAnswer(false)}>Cancel</button>
          <button style={styles.dialogConfirm} onClick={() => onAnswer(true)}>Rename</button>
        </div>
      </div>
    </FocusTrap>
  );
}
