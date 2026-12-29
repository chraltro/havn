import React from "react";
import FocusTrap from "../FocusTrap";
import { FileConflictDialog } from "./FileConflictDialog";
import { dcStyles } from "./styles";
import { UseList, useUsedBy } from "../UsedBy";

/** Who loses their numbers when the table goes. */
function StopsWorking({ table }) {
  const used = useUsedBy([table]);
  if (!used) return null;
  if (used.failed) return <div role="alert" style={dcStyles.body}>What uses {table} could not be read: {used.failed}</div>;
  if (!used.uses.length && !used.downstream.length) return null;
  return (
    <div style={{ ...dcStyles.body, maxHeight: 260, overflowY: "auto" }}>
      <p style={{ margin: "0 0 8px" }}><strong>These use it and stop working without the table:</strong></p>
      {used.downstream.length > 0 && <p style={{ margin: "0 0 8px" }}>Models: {used.downstream.join(", ")}</p>}
      <UseList uses={used.uses} plain />
    </div>
  );
}

/**
 * Dialog priority system: only one dialog visible at a time.
 * Priority: file conflict > delete > confirm (highest to lowest)
 */
export function AppDialogs({ deleteConfirm, resolveDeleteConfirm, fileConflict, resolveFileConflict, confirmDialog, resolveConfirm }) {
  return deleteConfirm && !fileConflict ? (
    <FocusTrap labelledBy="havn-delete-dialog-title" style={dcStyles.overlay} onClick={() => resolveDeleteConfirm("cancel")}>
      <div style={dcStyles.dialog} onClick={(e) => e.stopPropagation()}>
        <div id="havn-delete-dialog-title" style={dcStyles.title}>Delete {deleteConfirm.path}?</div>
        {deleteConfirm.hasObject ? (
          <>
            <div style={dcStyles.body}>
              <StopsWorking table={`${deleteConfirm.schema}.${deleteConfirm.name}`} />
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
  ) : fileConflict ? (
    <FileConflictDialog conflict={fileConflict} onChoose={resolveFileConflict} />
  ) : confirmDialog ? (
    <FocusTrap labelledBy="havn-confirm-dialog-title" style={dcStyles.overlay} onClick={() => resolveConfirm(false)}>
      <div style={dcStyles.dialog} onClick={(e) => e.stopPropagation()}>
        <div id="havn-confirm-dialog-title" style={dcStyles.title}>{confirmDialog.title}</div>
        <div style={dcStyles.body}>{confirmDialog.body}</div>
        <div style={dcStyles.footer}>
          {!confirmDialog.onlyOne && <button onClick={() => resolveConfirm(false)} style={dcStyles.btnCancel}>Cancel</button>}
          <button onClick={() => resolveConfirm(true)} style={confirmDialog.danger ? dcStyles.btnDanger : dcStyles.btnSecondary}>{confirmDialog.confirmLabel}</button>
        </div>
      </div>
    </FocusTrap>
  ) : null;
}
