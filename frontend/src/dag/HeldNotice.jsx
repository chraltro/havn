import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useCan } from "../AuthContext";
import { btn } from "../buttonStyle";
import { clockText } from "../timeAgo";

/** The tables that were restored and are left alone by builds, by name. */
export function useHolds() {
  const [holds, setHolds] = useState({});
  const load = useCallback(() => {
    Promise.resolve(api.getHolds?.()).then((h) => setHolds(h || {})).catch(() => setHolds({}));
  }, []);
  useEffect(() => { load(); }, [load]);
  return [holds, load];
}

export function HeldNotice({ model, held, onReleased }) {
  const can = useCan();
  const [error, setError] = useState(null);
  if (!held) return null;
  async function release() {
    setError(null);
    try { await api.releaseModel(model); onReleased(); } catch (e) { setError(e.message); }
  }
  return (
    <div style={s.box} role="status">
      Held since {clockText(held.held_at)}{held.held_by ? ` by ${held.held_by}` : ""}. Builds leave this table as it is.
      {can("execute") && <div><button type="button" style={{ ...btn, padding: "3px 10px", fontSize: 12, marginTop: 8 }} onClick={release}>Release</button></div>}
      {error && <div role="alert" style={{ color: "var(--havn-red)", marginTop: 6 }}>{error}</div>}
    </div>
  );
}

const s = {
  box: { margin: "10px 12px", padding: "8px 10px", fontSize: 12, lineHeight: 1.45, border: "1px solid var(--havn-yellow)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)" },
};
