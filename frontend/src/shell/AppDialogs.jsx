import React from "react";
import FocusTrap from "../FocusTrap";
import { dcStyles } from "./styles";

/**
 * Dialog priority system: only one dialog visible at a time.
 * Priority: delete > agent > confirm (highest to lowest)
 */
export function AppDialogs({ deleteConfirm, resolveDeleteConfirm, agentConflict, resolveAgentConflict, confirmDialog, resolveConfirm }) {
  return deleteConfirm && !agentConflict ? (
    <FocusTrap labelledBy="havn-delete-dialog-title" style={dcStyles.overlay} onClick={() => resolveDeleteConfirm("cancel")}>
      <div style={dcStyles.dialog} onClick={(e) => e.stopPropagation()}>
        <div id="havn-delete-dialog-title" style={dcStyles.title}>Delete {deleteConfirm.path}?</div>
        {deleteConfirm.hasObject ? (
          <>
            <div style={dcStyles.body}>
              Also drop <strong>{deleteConfirm.schema}.{deleteConfirm.name}</strong> table/view from the warehouse?
            </div>
            <div style={dcStyles.footer}>
              <button onClick={() => resolveDeleteConfirm("cancel")} style={dcStyles.btnCancel}>Cancel</button>
              <button onClick={() => resolveDeleteConfirm("keep")} style={dcStyles.btnSecondary}>Delete file only</button>
              <button onClick={() => resolveDeleteConfirm("drop")} style={dcStyles.btnDanger}>Delete & Drop</button>
            </div>
          </>
        ) : (
          <>
            <div style={dcStyles.body}>This file will be permanently deleted.</div>
            <div style={dcStyles.footer}>
              <button onClick={() => resolveDeleteConfirm("cancel")} style={dcStyles.btnCancel}>Cancel</button>
              <button onClick={() => resolveDeleteConfirm("keep")} style={dcStyles.btnDanger}>Delete</button>
            </div>
          </>
        )}
      </div>
    </FocusTrap>
  ) : agentConflict ? (
    <FocusTrap labelledBy="havn-agent-conflict-dialog-title" style={dcStyles.overlay} onClick={() => resolveAgentConflict("keep")}>
      <div style={dcStyles.dialog} onClick={(e) => e.stopPropagation()}>
        <div id="havn-agent-conflict-dialog-title" style={dcStyles.title}>Agent edited {agentConflict.path}</div>
        <div style={dcStyles.body}>
          You have unsaved changes to this file. Load the agent's version? Your unsaved changes will be lost.
        </div>
        <div style={dcStyles.footer}>
          <button onClick={() => resolveAgentConflict("keep")} style={dcStyles.btnCancel}>Keep my changes</button>
          <button onClick={() => resolveAgentConflict("load")} style={dcStyles.btnDanger}>Load agent version</button>
        </div>
      </div>
    </FocusTrap>
  ) : confirmDialog ? (
    <FocusTrap labelledBy="havn-confirm-dialog-title" style={dcStyles.overlay} onClick={() => resolveConfirm(false)}>
      <div style={dcStyles.dialog} onClick={(e) => e.stopPropagation()}>
        <div id="havn-confirm-dialog-title" style={dcStyles.title}>{confirmDialog.title}</div>
        <div style={dcStyles.body}>{confirmDialog.body}</div>
        <div style={dcStyles.footer}>
          <button onClick={() => resolveConfirm(false)} style={dcStyles.btnCancel}>Cancel</button>
          <button onClick={() => resolveConfirm(true)} style={confirmDialog.danger ? dcStyles.btnDanger : dcStyles.btnSecondary}>{confirmDialog.confirmLabel}</button>
        </div>
      </div>
    </FocusTrap>
  ) : null;
}
