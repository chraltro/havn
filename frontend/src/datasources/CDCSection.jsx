import React, { useState, useEffect } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import WideTable from "../WideTable";
import { clockText } from "../timeAgo";

const thStyle = { textAlign: 'left', padding: '8px 12px', borderBottom: '1px solid var(--havn-border)', color: 'var(--havn-text-secondary)', fontSize: 11, textTransform: 'uppercase' };
const tdStyle = { padding: '8px 12px', borderBottom: '1px solid var(--havn-border)' };

export function CDCSection({ addOutput }) {
  const [cdcStatus, setCdcStatus] = useState([]);
  const [loading, setLoading] = useState(true);
  const [resetting, setResetting] = useState(null);
  const [confirmReset, setConfirmReset] = useState(null);

  useEffect(() => { loadCDC(); }, []);

  const loadCDC = async () => {
    setLoading(true);
    try {
      const data = await api.getCDCStatus();
      setCdcStatus(data || []);
    } catch (e) {
      console.error('Failed to load CDC status:', e);
    }
    setLoading(false);
  };

  const handleReset = async (name) => {
    setResetting(name);
    try {
      await api.resetCDCWatermark(name);
      setConfirmReset(null);
      await loadCDC();
    } catch (e) {
      addOutput?.('error', `Failed to reset watermark for "${name}": ${e.message}`);
    }
    setResetting(null);
  };

  if (loading) return <p style={{ color: 'var(--havn-text-secondary)', padding: 16 }}><Waiting label="Loading CDC status" /></p>;
  if (cdcStatus.length === 0) return null;

  return (
    <div style={{ marginTop: 24 }}>
      <h3 style={{ fontSize: 15, fontWeight: 600, color: 'var(--havn-text)', marginBottom: 12 }}>Change Data Capture</h3>
      <p style={{ fontSize: 13, color: 'var(--havn-text-secondary)', marginBottom: 12 }}>Track incremental data changes from connected sources.</p>
      <WideTable style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
        <thead>
          <tr>
            <th style={thStyle}>Connector</th>
            <th style={thStyle}>Table</th>
            <th style={thStyle}>CDC Mode</th>
            <th style={thStyle}>Watermark</th>
            <th style={thStyle}>Last Sync</th>
            <th style={thStyle}>Rows Synced</th>
            <th style={thStyle}>Actions</th>
          </tr>
        </thead>
        <tbody>
          {cdcStatus.map((c, i) => (
            <tr key={i}>
              <td style={tdStyle}>{c.connector || c.name || '–'}</td>
              <td style={tdStyle}>{c.table || c.table_name || '–'}</td>
              <td style={tdStyle}>
                <span style={{
                  padding: '2px 8px', borderRadius: 4, fontSize: 11,
                  background: 'var(--havn-bg-tertiary)', color: 'var(--havn-accent)'
                }}>{c.cdc_mode || c.mode || '–'}</span>
              </td>
              <td style={tdStyle}><code style={{ fontSize: 12 }}>{c.watermark || c.high_watermark || '–'}</code></td>
              <td style={tdStyle}>{clockText(c.last_sync_at || c.last_sync || c.synced_at) || '–'}</td>
              <td style={tdStyle}>{c.rows_synced != null ? c.rows_synced.toLocaleString() : '–'}</td>
              <td style={tdStyle}>
                {confirmReset === (c.connector || c.name) ? (
                  <span style={{ display: 'flex', gap: 4 }}>
                    <button onClick={() => handleReset(c.connector || c.name)} disabled={resetting === (c.connector || c.name)}
                      style={{ padding: '4px 12px', background: 'color-mix(in srgb, var(--havn-red) 12%, transparent)', color: 'var(--havn-red)', border: '1px solid color-mix(in srgb, var(--havn-red) 40%, transparent)', borderRadius: 'var(--havn-radius-lg)', cursor: 'pointer', fontSize: 11, fontWeight: 500 }}>
                      {resetting === (c.connector || c.name) ? 'Resetting...' : 'Confirm'}
                    </button>
                    <button onClick={() => setConfirmReset(null)}
                      style={{ padding: '4px 12px', background: 'var(--havn-btn-bg)', color: 'var(--havn-text)', border: '1px solid var(--havn-btn-border)', borderRadius: 'var(--havn-radius-lg)', cursor: 'pointer', fontSize: 11, fontWeight: 500 }}>
                      Cancel
                    </button>
                  </span>
                ) : (
                  <button onClick={() => setConfirmReset(c.connector || c.name)}
                    style={{ padding: '4px 12px', background: 'var(--havn-btn-bg)', color: 'var(--havn-text)', border: '1px solid var(--havn-btn-border)', borderRadius: 'var(--havn-radius-lg)', cursor: 'pointer', fontSize: 11, fontWeight: 500 }}>
                    Reset watermark
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </WideTable>
    </div>
  );
}
