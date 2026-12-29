import React, { useState } from "react";
import LineDiff from "./LineDiff";
import usePhone from "./usePhone";

const WORD = { A: "new", U: "new", D: "deleted", R: "moved", C: "copied", T: "changed kind" };
const LAYOUT = "havn_diff_layout";
const OPEN_FILES = 12;
const OPEN_LINES = 400;

function readLayout() {
  try { return localStorage.getItem(LAYOUT); } catch { return null; }
}

/** Side by side or one column, as last chosen. One column on a phone. */
export function useDiffLayout() {
  const phone = usePhone();
  const [chosen, setChosen] = useState(readLayout);
  const choose = (layout) => {
    setChosen(layout);
    try { localStorage.setItem(LAYOUT, layout); } catch { /* storage unavailable */ }
  };
  return { split: !phone && chosen !== "one", choose, phone };
}

export function LayoutChoice({ layout }) {
  if (layout.phone) return null;
  return (
    <span role="group" aria-label="How to show changed lines" style={st.choice}>
      {[["two", "Side by side"], ["one", "One column"]].map(([id, label]) => {
        const on = layout.split === (id === "two");
        return <button key={id} type="button" aria-pressed={on} style={{ ...st.choiceBtn, ...(on ? st.choiceOn : null) }} onClick={() => layout.choose(id)}>{label}</button>;
      })}
    </span>
  );
}

export function LineCount({ file }) {
  if (file.added == null) return null;
  return (
    <span style={st.count}>
      <span style={{ color: "var(--havn-green)" }}>+{file.added}</span>{" "}
      <span style={{ color: "var(--havn-red)" }}>{"\u2212"}{file.removed}</span>
    </span>
  );
}

/** Files with their changed lines, each to fold. `under(file, line)` and `onComment(file, line)` as in LineDiff. */
export default function ChangedFiles({ files, layout, under, onComment, above }) {
  const [turned, setTurned] = useState({});
  return (
    <div style={st.files}>
      {files.map((f, i) => {
        // The records of the reviews themselves are part of the branch, and not of what is to be read.
        const first = i < OPEN_FILES && (f.added || 0) + (f.removed || 0) <= OPEN_LINES && !f.path.includes(".havn/prs/");
        const open = turned[f.path] ?? first;
        return (
          <section key={f.path} style={st.file} aria-label={f.path}>
            <button type="button" style={st.head} aria-expanded={open} onClick={() => setTurned((t) => ({ ...t, [f.path]: !open }))}>
              <span aria-hidden="true" style={{ ...st.arrow, transform: open ? "none" : "rotate(-90deg)" }}>{"\u25BE"}</span>
              <span style={st.path}>{f.old_path && f.old_path !== f.path ? `${f.old_path} \u2192 ${f.path}` : f.path}</span>
              {WORD[f.status] && <span style={st.word}>{WORD[f.status]}</span>}
              <LineCount file={f} />
            </button>
            {open && above?.(f)}
            {open && <LineDiff file={f} split={layout.split && f.status !== "A" && f.status !== "U" && f.status !== "D"}
                               under={under && ((line) => under(f, line))} onComment={onComment && ((line) => onComment(f, line))} />}
          </section>
        );
      })}
    </div>
  );
}

const st = {
  files: { display: "flex", flexDirection: "column", gap: 10 },
  file: { border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", overflow: "hidden" },
  head: {
    display: "flex", alignItems: "center", gap: 8, width: "100%", padding: "7px 12px", border: "none", cursor: "pointer", textAlign: "left",
    background: "var(--havn-bg-secondary)", color: "var(--havn-text)", font: "inherit", fontSize: 12.5,
  },
  arrow: { fontSize: 10, color: "var(--havn-text-secondary)" },
  path: { fontFamily: "var(--havn-font-mono)", overflowWrap: "anywhere", minWidth: 0 },
  word: { fontSize: 11.5, color: "var(--havn-text-secondary)", flexShrink: 0 },
  count: { marginLeft: "auto", fontFamily: "var(--havn-font-mono)", fontSize: 12, whiteSpace: "nowrap" },
  choice: { display: "inline-flex", border: "1px solid var(--havn-btn-border)", borderRadius: "var(--havn-radius)", overflow: "hidden" },
  choiceBtn: { padding: "3px 10px", border: "none", background: "none", color: "var(--havn-text-secondary)", font: "inherit", fontSize: 12, cursor: "pointer" },
  choiceOn: { background: "var(--havn-btn-bg)", color: "var(--havn-text)" },
};
