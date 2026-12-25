import React from "react";
import { st } from "./styles";

export function FileImportForm({
  filePath, setFilePath, targetSchema, setTargetSchema, targetTable, setTargetTable, importing,
  uploading, uploadedFile, handleUpload, doPreview, doFileImport,
}) {
  return (
    <div style={st.wizard}>
      <div style={st.formGroup}>
        <label style={st.label}>Upload a CSV, Parquet, or JSON file</label>
        <input type="file" onChange={handleUpload} accept=".csv,.parquet,.pq,.json,.jsonl,.ndjson" style={st.fileInput} disabled={uploading} />
        {uploading ? (
          <div style={st.uploadInfo} role="status">Uploading…</div>
        ) : uploadedFile && <div style={st.uploadInfo}>Uploaded: {uploadedFile.name}</div>}
      </div>
      <div style={st.formGroup}>
        <label style={st.label}>Or enter file path</label>
        <input value={filePath} onChange={(e) => setFilePath(e.target.value)} style={st.input} placeholder="/path/to/data.csv" />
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
      <div style={st.actions}>
        <button onClick={doPreview} disabled={!filePath || uploading} style={st.btn}>Preview</button>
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
        Preview: {preview.total_preview} rows, {preview.columns.length} columns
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
