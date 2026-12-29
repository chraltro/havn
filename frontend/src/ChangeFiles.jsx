import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import ChangedFiles, { LayoutChoice, useDiffLayout } from "./ChangedFiles";
import LoadError from "./LoadError";
import Waiting from "./Waiting";
import { btn } from "./buttonStyle";
import { timeAgoSeconds } from "./timeAgo";

const codeStyle = { fontFamily: "var(--havn-font-mono)", fontSize: "0.92em", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: 4 };

/** The text of a comment, with what stands between backticks shown as code. */
export function WithCode({ text }) {
  return String(text || "").split(/(```[\s\S]*?```|`[^`\n]+`)/g).map((part, i) => {
    if (part.startsWith("```") && part.endsWith("```") && part.length > 6) {
      return <pre key={i} style={{ ...codeStyle, margin: "6px 0", padding: 8, overflowX: "auto", whiteSpace: "pre" }}><code>{part.slice(3, -3).replace(/^\w*\n/, "").replace(/\n$/, "")}</code></pre>;
    }
    if (/^`[^`\n]+`$/.test(part)) return <code key={i} style={{ ...codeStyle, padding: "0 4px" }}>{part.slice(1, -1)}</code>;
    return part;
  });
}

/** A comment on a change. One that a language model wrote says so. */
export function Comment({ c, at }) {
  return (
    <div style={st.comment}>
      <div style={st.by}>
        <b style={{ fontWeight: 500, color: "var(--havn-text)" }}>{c.author}</b>
        {c.comment_type === "ai_review" && <span style={st.ai}>AI</span>}
        <span>{timeAgoSeconds(c.created_at)}</span>
        {at && <span>{at}</span>}
      </div>
      <div style={st.body}><WithCode text={c.body} /></div>
    </div>
  );
}

/** A field to write a comment in. `onSend(text)` answers when it is saved. */
export function CommentForm({ onSend, onCancel, label = "Comment", autoFocus }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  async function send() {
    // A second press while the first is on its way would add it twice.
    if (!text.trim() || busy) return;
    setBusy(true);
    try {
      if (await onSend(text.trim()) !== false) setText("");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div style={st.form}>
      <textarea value={text} onChange={(e) => setText(e.target.value)} aria-label={label} placeholder="Leave a comment" style={st.textarea} autoFocus={autoFocus}
                onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") send(); if (e.key === "Escape") onCancel?.(); }} />
      <div style={{ display: "flex", gap: 8 }}>
        <button type="button" style={btn} disabled={!text.trim() || busy} onClick={send}>{busy ? "Posting" : "Post comment"}</button>
        {onCancel && <button type="button" style={{ ...btn, background: "none" }} onClick={onCancel}>Cancel</button>}
      </div>
    </div>
  );
}

/** The files of a change, line by line, with the comments at the lines they are about. */
export default function ChangeFiles({ pr, headSha, canWrite, onComment }) {
  const [files, setFiles] = useState(null);
  const [error, setError] = useState(null);
  const [writing, setWriting] = useState(null); // { path, line }
  const layout = useDiffLayout();

  const load = useCallback(async () => {
    setError(null);
    try {
      const d = await api.getPrDiff(pr.id);
      setFiles(d.changes || d.files.map((path) => ({ path, patch: "", status: "M", added: null, cut: true })));
    } catch (e) {
      setError(e.message || "Request failed");
    }
  }, [pr.id]);
  // The branch may have moved since: read its lines again.
  useEffect(() => { load(); }, [load, headSha, pr.status]);

  const all = (pr.comments || []).filter((c) => c.file);
  // A comment made on another version of the branch may be about another line now.
  const current = (c) => pr.status !== "open" || !c.commit || !headSha || c.commit === headSha;
  const drawn = (f, line) => lineIsShown(f.patch || "", line);
  const here = (f, line) => all.filter((c) => c.file === f.path && c.line === line && current(c));
  const above = (f) => {
    const rest = all.filter((c) => c.file === f.path && !(c.line && current(c) && drawn(f, c.line)));
    if (rest.length === 0) return null;
    return <div style={st.above}>{rest.map((c) => <Comment key={c.id} c={c} at={c.line ? `line ${c.line}${current(c) ? "" : ", in an earlier version"}` : null} />)}</div>;
  };
  const under = (f, line) => {
    const said = here(f, line);
    const open = writing?.path === f.path && writing.line === line;
    if (said.length === 0 && !open) return null;
    return (
      <>
        {said.map((c) => <Comment key={c.id} c={c} />)}
        {open && <CommentForm autoFocus label={`Comment on line ${line}`} onCancel={() => setWriting(null)}
                              onSend={async (body) => { if (await onComment({ body, file: f.path, line }) === false) return false; setWriting(null); return true; }} />}
      </>
    );
  };

  return (
    <>
      <div style={st.top}>
        <h2 style={st.h2}>Files{files ? ` (${files.length})` : ""}</h2>
        {files?.length > 0 && <LayoutChoice layout={layout} />}
      </div>
      {error && <LoadError what="changed files" error={error} onRetry={load} />}
      {!error && !files && <div style={st.dim}><Waiting label="Loading changed files" /></div>}
      {!error && files?.length === 0 && <div style={st.dim}>No file changes between the branches.</div>}
      {!error && files?.length > 0 && (
        <ChangedFiles files={files} layout={layout} under={under} above={above}
                      onComment={canWrite ? (f, line) => setWriting({ path: f.path, line }) : undefined} />
      )}
    </>
  );
}

/** Whether a line of the new version is among those the patch shows. */
function lineIsShown(patch, line) {
  for (const m of patch.matchAll(/^@@ -\S+ \+(\d+)(?:,(\d+))? @@/gm)) {
    const from = Number(m[1]);
    if (line >= from && line < from + Number(m[2] ?? 1)) return true;
  }
  return false;
}

const st = {
  top: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, margin: "20px 0 10px" },
  h2: { fontSize: 12, fontWeight: 500, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: ".06em", margin: 0 },
  dim: { color: "var(--havn-text-secondary)", fontSize: 13 },
  above: { padding: "8px 14px", borderTop: "1px solid var(--havn-border)" },
  comment: { padding: "6px 0", fontSize: 13 },
  by: { display: "flex", alignItems: "baseline", gap: 8, fontSize: 12, color: "var(--havn-text-secondary)" },
  ai: { fontSize: 10.5, padding: "0 5px", borderRadius: 4, border: "1px solid var(--havn-border-light)" },
  body: { whiteSpace: "pre-wrap", overflowWrap: "anywhere", marginTop: 3, lineHeight: 1.5, color: "var(--havn-text)" },
  form: { display: "flex", flexDirection: "column", gap: 6, margin: "6px 0", maxWidth: 640 },
  textarea: {
    width: "100%", boxSizing: "border-box", minHeight: 60, padding: 8, fontSize: 13, fontFamily: "inherit",
    background: "var(--havn-bg)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)",
  },
};
