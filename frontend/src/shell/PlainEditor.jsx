import React, { Suspense } from "react";
import ResizeHandle from "../ResizeHandle";
import { SortableTable } from "./pages";

/** The editor for a file that is not a model, with the preview under it. */
export function PlainEditor({
  previewHeight, onPreviewResize, onPreviewResizeStart, preview, setPreview, previewError,
  setPreviewError, previewRunning, editorElement,
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ flex: 1, overflow: "hidden", minHeight: 0 }}>
        {editorElement}
      </div>
      {(preview || previewError || previewRunning) && (
        <>
          <ResizeHandle direction="vertical" label="Resize preview" onResize={(d) => onPreviewResize(-d)} onResizeStart={onPreviewResizeStart} />
          <div style={{ height: previewHeight, flexShrink: 0, borderTop: "1px solid var(--havn-border)", display: "flex", flexDirection: "column", overflow: "hidden" }}>
            <div style={{ padding: "4px 12px", fontSize: "11px", color: "var(--havn-text-secondary)", borderBottom: "1px solid var(--havn-border)", display: "flex", alignItems: "center", justifyContent: "space-between", flexShrink: 0 }}>
              <span>
                {previewRunning ? "Running\u2026" : previewError ? "Error" : `${preview.rows.length} row${preview.rows.length !== 1 ? "s" : ""}, ${preview.columns.length} col${preview.columns.length !== 1 ? "s" : ""}`}
              </span>
              <button onClick={() => { setPreview(null); setPreviewError(null); }} style={{ background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px", lineHeight: 1 }} aria-label="Close preview">{"\u00D7"}</button>
            </div>
            {/* The table (fill mode) is the only scroller here, so its
                header stays pinned; an error message scrolls itself. */}
            <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: previewError ? "auto" : "hidden" }}>
              {previewError
                ? <div style={{ padding: "8px 12px", color: "var(--havn-red)", fontFamily: "var(--havn-font-mono)", fontSize: "12px", whiteSpace: "pre-wrap" }}>{previewError}</div>
                : preview && <Suspense fallback={null}><SortableTable fill columns={preview.columns} rows={preview.rows} /></Suspense>
              }
            </div>
          </div>
        </>
      )}
    </div>
  );
}
