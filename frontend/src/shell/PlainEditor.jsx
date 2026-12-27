import React, { Suspense } from "react";
import ResizeHandle from "../ResizeHandle";
import { SortableTable } from "./pages";
import { shownFile } from "./useEditorPreview";
import ExportFileView from "../ExportFileView";
import { api } from "../api";
import usePhone from "../usePhone";

const VIEW_WORDS = { loading: "Loading the file\u2026", failed: "The file is no longer kept. Run the preview again.", open: "Open the PDF in a tab of its own" };

const fileTab = (on) => ({
  background: on ? "var(--havn-bg-tertiary)" : "none", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)",
  color: on ? "var(--havn-text)" : "var(--havn-text-secondary)", cursor: "pointer", fontSize: "11px", padding: "1px 8px",
});

/** What the preview pane's header says about the rows under it. */
function summary(preview) {
  const count = (n, word) => `${n} ${word}${n !== 1 ? "s" : ""}`;
  if (!preview.files) return `${count(preview.rows.length, "row")}, ${count(preview.columns.length, "col")}`;
  if (!preview.files.length) return "No file was written";
  if (preview.view) return `${preview.view.kind === "pdf" ? (preview.pages ? `${count(preview.pages, "page")}` : "PDF") : preview.view.kind === "page" ? "Web page" : "Picture"}. Nothing was written, sent or changed.${preview.stopped ? ` The script stopped: ${preview.stopped}` : ""}`;
  const rows = preview.of > preview.rows.length ? `first ${preview.rows.length} of ${preview.of} rows` : count(preview.of ?? preview.rows.length, "row");
  return `${rows}. Nothing was written, sent or changed.${preview.stopped ? ` The script stopped: ${preview.stopped}` : ""}`;
}

/** The editor for a file that is not a model, with the preview under it. */
export function PlainEditor({
  previewHeight, onPreviewResize, onPreviewResizeStart, preview, setPreview, previewError,
  setPreviewError, previewRunning, editorElement,
}) {
  // A phone has room for the code or for what the preview made, not both:
  // while a preview is open it has the pane, and closing it brings the code back.
  const phone = usePhone();
  const previewing = Boolean(preview || previewError || previewRunning);
  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div style={{ flex: 1, overflow: "hidden", minHeight: 0, display: phone && previewing ? "none" : undefined }}>
        {editorElement}
      </div>
      {previewing && (
        <>
          {!phone && <ResizeHandle direction="vertical" label="Resize preview" onResize={(d) => onPreviewResize(-d)} onResizeStart={onPreviewResizeStart} />}
          <div style={{ ...(phone ? { flex: 1, minHeight: 0 } : { height: previewHeight, flexShrink: 0 }), borderTop: "1px solid var(--havn-border)", display: "flex", flexDirection: "column", overflow: "hidden" }}>
            <div style={{ padding: "4px 12px", fontSize: "11px", color: "var(--havn-text-secondary)", borderBottom: "1px solid var(--havn-border)", display: "flex", alignItems: "center", justifyContent: "space-between", flexShrink: 0 }}>
              <span style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", minWidth: 0 }}>
                {!previewRunning && !previewError && (preview.files || []).map((f) => (
                  <button
                    key={f.name} type="button" style={fileTab(f.name === (preview.shown ?? preview.files[0].name))}
                    aria-pressed={f.name === (preview.shown ?? preview.files[0].name)}
                    onClick={() => setPreview({ ...preview, ...shownFile(f), shown: f.name })}
                  >
                    {f.name.replace(/^output\//, "")}
                  </button>
                ))}
                <span style={preview?.stopped ? { color: "var(--havn-red)" } : undefined}>
                  {previewRunning ? "Running\u2026" : previewError ? "Error" : summary(preview)}
                </span>
              </span>
              <button onClick={() => { setPreview(null); setPreviewError(null); }} style={{ background: "none", border: "none", color: phone ? "var(--havn-accent)" : "var(--havn-text-secondary)", cursor: "pointer", fontSize: phone ? "12px" : "14px", lineHeight: 1, whiteSpace: "nowrap", flexShrink: 0 }} aria-label="Close preview">{phone ? "Show code" : "\u00D7"}</button>
            </div>
            {/* The table (fill mode) is the only scroller here, so its
                header stays pinned; an error message scrolls itself. */}
            <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column", overflow: previewError ? "auto" : "hidden" }}>
              {previewError
                ? <div style={{ padding: "8px 12px", color: "var(--havn-red)", fontFamily: "var(--havn-font-mono)", fontSize: "12px", whiteSpace: "pre-wrap" }}>{previewError}</div>
                : preview?.view
                  ? (
                    <div style={{ overflow: "auto", padding: "8px 12px", flex: 1, minHeight: 0 }}>
                      <ExportFileView
                        key={`${preview.view.token}/${preview.view.file}`}
                        kind={preview.view.kind} name={preview.view.file} words={VIEW_WORDS}
                        load={() => api.exportKeptFile(preview.view.token, preview.view.file)}
                        pages={(preview.view.pages || []).map((page) => () => api.exportKeptFile(preview.view.token, page))}
                      />
                    </div>
                  )
                  : preview && <Suspense fallback={null}><SortableTable fill columns={preview.columns} rows={preview.rows} /></Suspense>
              }
            </div>
          </div>
        </>
      )}
    </div>
  );
}
