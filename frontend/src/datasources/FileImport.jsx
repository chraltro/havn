import { many } from "../plural";
import React, { useRef, useState } from "react";
import { st } from "./styles";

export function FileImportForm({
  filePath, setFilePath, targetSchema, setTargetSchema, targetTable, setTargetTable, importing,
  uploading, uploadedFile, handleUpload, doPreview, doFileImport, sheets, sheet, setSheet,
}) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  return (
    <div style={st.wizard}>
      <div style={st.formGroup}>
        <label style={st.label} htmlFor="havn-import-file">Upload an Excel, CSV, Parquet, or JSON file</label>
        <div
          style={{ ...st.drop, ...(over ? st.dropOver : {}) }}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            if (!uploading) handleUpload({ target: { files: e.dataTransfer.files } });
          }}
        >
          <button type="button" style={st.btn} disabled={uploading} onClick={() => input.current.click()}>Choose file</button>
          <span>or drop it here</span>
          <input ref={input} id="havn-import-file" type="file" hidden onChange={handleUpload} accept=".xlsx,.csv,.parquet,.pq,.json,.jsonl,.ndjson" disabled={uploading} />
        </div>
        {uploading ? (
          <div style={st.uploadInfo} role="status">Uploading…</div>
        ) : uploadedFile && <div style={st.uploadInfo}>Uploaded: {uploadedFile.name}</div>}
      </div>
      <div style={st.formGroup}>
        <label style={st.label}>Or enter the path of a file in the project</label>
        <input value={filePath} onChange={(e) => setFilePath(e.target.value)} style={st.input} placeholder="data/customers.csv" />
        <span style={st.hint}>From the project's folder on the machine havn runs on</span>
      </div>
      <div style={st.formRow}>
        <div style={st.formGroup}>
          <label style={st.label}>Target Schema</label>
          <input value={targetSchema} onChange={(e) => setTargetSchema(e.target.value)} style={st.input} />
        </div>
        <div style={st.formGroup}>
          <label style={st.label}>Table Name (auto-detect if empty)</label>
          <input value={targetTable} onChange={(e) => setTargetTable(e.target.value)} style={st.input} placeholder="auto" />
        </div>
      </div>
      {sheets?.length > 1 && (
        <div style={st.formGroup}>
          <label style={st.label} htmlFor="havn-import-sheet">Sheet</label>
          <select id="havn-import-sheet" value={sheet} onChange={(e) => setSheet(e.target.value)} style={st.input}>
            {sheets.map((name) => <option key={name}>{name}</option>)}
          </select>
        </div>
      )}
      <div style={st.actions}>
        <button onClick={() => doPreview()} disabled={!filePath || uploading} style={st.btn}>Preview</button>
        <button onClick={doFileImport} disabled={!filePath || importing || uploading} style={st.btnPrimary}>
          {uploading ? "Uploading…" : importing ? "Importing..." : "Import"}
        </button>
      </div>
    </div>
  );
}

export function FilePreview({ preview }) {
  return (
    <div style={st.previewSection}>
      <div style={st.previewHeader}>
        Preview: {many(preview.total_preview, "row")}, {many(preview.columns.length, "column")}
      </div>
      <div style={st.tableWrap}>
        <table style={st.table}>
          <thead>
            <tr>
              {preview.columns.map((col, i) => (
                <th key={i} style={st.th}>
                  {col}
                  {preview.column_types?.[i] && (
                    <span style={st.colType}> {preview.column_types[i].type}</span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.rows.map((row, ri) => (
              <tr key={ri}>
                {row.map((v, ci) => (
                  <td key={ci} style={st.td}>
                    {v === null ? <span style={st.null}>NULL</span> : String(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
