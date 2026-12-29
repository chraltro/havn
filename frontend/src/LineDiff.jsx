import React, { useMemo, useState } from "react";
import { changedPart, diffRows, sideBySide } from "./lineDiff";

const MOST_ROWS = 800;

/** Text with the part that differs from its other version marked. */
function Text({ text, other, kind }) {
  const part = other != null ? changedPart(text, other) : null;
  if (!part) return text || " ";
  const [start, end] = part;
  return (
    <>
      {text.slice(0, start)}
      <mark style={{ ...st.mark, background: kind === "add" ? tint("green", 34) : tint("red", 34) }}>{text.slice(start, text.length - end)}</mark>
      {text.slice(text.length - end)}
    </>
  );
}

function LineNumber({ n, onComment }) {
  if (n == null || !onComment) return <td style={st.num}>{n}</td>;
  return (
    <td style={st.num}>
      <button type="button" style={st.numBtn} onClick={() => onComment(n)} title="Comment on this line" aria-label={`Comment on line ${n}`}>{n}</button>
    </td>
  );
}

const SIGN = { add: "+", del: "-", same: " " };

/**
 * The changed lines of one file, side by side or in one column.
 *
 * `file` is one of git_changes.py's. `under(line)` gives what is to be shown
 * under a line of the new version, and `onComment(line)` makes the line numbers buttons.
 */
export default function LineDiff({ file, split, under, onComment }) {
  const rows = useMemo(() => diffRows(file.patch), [file.patch]);
  const [all, setAll] = useState(false);
  const pairs = useMemo(() => sideBySide(rows), [rows]);

  if (file.withheld) return <p style={st.note}>This file holds values that are masked for you, so its lines are not shown.</p>;
  if (file.binary) return <p style={st.note}>Not a text file, so there are no lines to show.</p>;
  if (rows.length === 0) {
    return (
      <p style={st.note}>
        {file.cut ? "Too long to show here. Read it in the editor." : file.status === "R" ? `Moved from ${file.old_path}, with the same content.` : "No lines differ."}
      </p>
    );
  }
  const drawn = split ? pairs : rows;
  const shown = all ? drawn : drawn.slice(0, MOST_ROWS);
  const width = split ? 4 : 3;
  const below = (row) => {
    const what = row?.now != null ? under?.(row.now) : null;
    return what ? <tr><td colSpan={width} style={st.under}>{what}</td></tr> : null;
  };

  return (
    <div style={st.box}>
      <table style={st.table}>
        <colgroup>
          {split ? <><col style={{ width: 44 }} /><col /><col style={{ width: 44 }} /><col /></> : <><col style={{ width: 44 }} /><col style={{ width: 44 }} /><col /></>}
        </colgroup>
        <tbody>
          {shown.map((row, i) => {
            const hunk = split ? row.hunk : row.kind === "hunk" ? row : null;
            if (hunk) return <tr key={i}><td colSpan={width} style={st.hunk}>{hunk.now > 1 || hunk.old > 1 ? `Line ${hunk.now || hunk.old}` : ""}{hunk.text ? ` ${hunk.text}` : ""}</td></tr>;
            if (split) {
              const { left, right } = row;
              return (
                <React.Fragment key={i}>
                  <tr>
                    <td style={st.num}>{left?.old}</td>
                    <td style={cell(left)}><Text text={left?.text ?? ""} kind="del" other={left !== right && left && right ? right.text : null} /></td>
                    <LineNumber n={right?.now} onComment={onComment} />
                    <td style={cell(right)}><Text text={right?.text ?? ""} kind="add" other={left !== right && left && right ? left.text : null} /></td>
                  </tr>
                  {below(right)}
                </React.Fragment>
              );
            }
            return (
              <React.Fragment key={i}>
                <tr>
                  <td style={st.num}>{row.old}</td>
                  <LineNumber n={row.now} onComment={onComment} />
                  <td style={cell(row)}><span aria-hidden="true">{SIGN[row.kind]} </span><Text text={row.text} /></td>
                </tr>
                {below(row)}
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
      {shown.length < drawn.length && (
        <button type="button" style={st.more} onClick={() => setAll(true)}>Show {(drawn.length - shown.length).toLocaleString()} more lines</button>
      )}
      {file.cut && <p style={st.note}>The rest is too long to show here. Read it in the editor.</p>}
    </div>
  );
}

const tint = (colour, share) => `color-mix(in srgb, var(--havn-${colour}) ${share}%, transparent)`;

function cell(row) {
  if (!row) return st.none;
  return row.kind === "add" ? st.add : row.kind === "del" ? st.del : st.text;
}

const text = {
  padding: "0 8px", whiteSpace: "pre-wrap", overflowWrap: "anywhere", verticalAlign: "top", color: "var(--havn-text)",
};
const st = {
  box: { overflowX: "auto", background: "var(--havn-bg)" },
  table: { width: "100%", minWidth: 320, tableLayout: "fixed", borderCollapse: "collapse", fontFamily: "var(--havn-font-mono)", fontSize: 12, lineHeight: "19px" },
  num: { padding: "0 6px", textAlign: "right", verticalAlign: "top", color: "var(--havn-text-secondary)", userSelect: "none", fontVariantNumeric: "tabular-nums" },
  numBtn: { all: "unset", cursor: "pointer", color: "var(--havn-accent)", outlineOffset: 2, outline: "revert" },
  text,
  add: { ...text, background: tint("green", 13) },
  del: { ...text, background: tint("red", 13) },
  none: { ...text, background: "var(--havn-bg-tertiary)" },
  mark: { color: "inherit", borderRadius: 2 },
  hunk: { padding: "3px 8px", color: "var(--havn-text-secondary)", background: "var(--havn-bg-tertiary)", overflowWrap: "anywhere" },
  under: { padding: "6px 10px 8px", fontFamily: "var(--havn-font)", background: "var(--havn-bg-secondary)", borderTop: "1px solid var(--havn-border)", borderBottom: "1px solid var(--havn-border)" },
  note: { margin: 0, padding: "10px 14px", fontSize: 13, color: "var(--havn-text-secondary)" },
  more: { all: "unset", cursor: "pointer", padding: "8px 14px", fontSize: 13, color: "var(--havn-accent)" },
};
