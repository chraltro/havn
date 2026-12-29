import React, { useEffect, useState } from "react";
import { api } from "./api";
import { clockText } from "./timeAgo";
import WideTable from "./WideTable";

const WHAT = {
  user_create: "Added the user",
  user_update: "Changed the user",
  user_delete: "Deleted the user",
  masking_policy_create: "Masked a column",
  masking_policy_update: "Changed a mask",
  masking_policy_delete: "Removed a mask",
  row_policy_create: "Limited the rows",
  row_policy_update: "Changed a row rule",
  row_policy_delete: "Removed a row rule",
  ai_visibility_change: "Chose what the language model may see",
  dashboard_publish: "Shared a dashboard",
  dashboard_unpublish: "Ended a shared link",
  meeting_report_share: "Shared a report",
  meeting_report_unshare: "Ended a report link",
  token_created: "Made a token",
  token_withdrawn: "Withdrew a token",
  view_as: "Looked as somebody else",
  secret_change: "Changed a secret",
};

const STEP = 50;

/** Who changed what somebody may do or see, and when. Read from the audit log when it is opened, and again after each change (`version`). */
export default function AccessLog({ sec, version }) {
  const [open, setOpen] = useState(false);
  const [limit, setLimit] = useState(STEP);
  const [entries, setEntries] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return undefined;
    let current = true;
    api.getAccessLog(limit)
      .then((found) => { if (current) { setEntries(found); setError(null); } })
      .catch((e) => { if (current) setError(e.message || "Could not read the access log"); });
    return () => { current = false; };
  }, [open, limit, version]);

  return (
    <details style={{ marginTop: 16 }} open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary style={{ cursor: "pointer", fontSize: 13 }}>Access log</summary>
      <p style={sec.desc}>Who gave or took away access, and when: users, masks, row rules, shared links, tokens and secrets. Nothing is deleted from it.</p>
      {error && <p role="alert" style={{ color: "var(--havn-red)", fontSize: 12 }}>{error}</p>}
      {entries?.length === 0 && <p style={sec.desc}>Nothing yet.</p>}
      {entries?.length > 0 && (
        <WideTable style={sec.table} aria-label="Access log">
          <thead>
            <tr>{["When", "Who", "What", "About", "Details"].map((h) => <th key={h} style={sec.th}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {entries.map((e) => (
              <tr key={e.id}>
                <td style={{ ...sec.td, whiteSpace: "nowrap" }}>{clockText(e.timestamp)}</td>
                <td style={sec.td}>{e.user}</td>
                <td style={sec.td}>{WHAT[e.action] || e.action}</td>
                <td style={{ ...sec.td, overflowWrap: "anywhere" }}>{e.resource}</td>
                <td style={{ ...sec.td, overflowWrap: "anywhere", color: "var(--havn-text-secondary)" }}>{e.detail}</td>
              </tr>
            ))}
          </tbody>
        </WideTable>
      )}
      {entries?.length === limit && <button type="button" style={{ ...sec.delBtn, color: "var(--havn-text)", marginTop: 8 }} onClick={() => setLimit(limit + STEP)}>Show older</button>}
    </details>
  );
}
