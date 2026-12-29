import React, { useEffect } from "react";
import { clockText } from "../timeAgo";
import { useWentBack } from "../useWentBack";

/** One line on every page after somebody put a backup back: the numbers are older than they were. `onNews` reads the tables again. */
export default function WentBackNotice({ onNews }) {
  const [last, putAway] = useWentBack();
  const at = last?.at;
  useEffect(() => { if (at) onNews?.(); }, [at]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!last) return null;
  return (
    <div role="status" style={st.line}>
      <span>
        {last.by || "Somebody"} went back to a backup {clockText(last.at)}. Every table is as it was {last.taken ? clockText(last.taken) : "when the backup was taken"}, until it is built again.
      </span>
      <button type="button" style={st.ok} onClick={putAway}>OK</button>
    </div>
  );
}

const st = {
  line: {
    display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", padding: "6px 16px", fontSize: 13,
    color: "var(--havn-text)", background: "color-mix(in srgb, var(--havn-yellow) 14%, var(--havn-bg))",
    borderBottom: "1px solid var(--havn-border)",
  },
  ok: {
    padding: "2px 10px", fontSize: 12, cursor: "pointer", color: "var(--havn-text)", background: "var(--havn-btn-bg)",
    border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius)",
  },
};
