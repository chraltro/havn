import React, { memo, useCallback, useImperativeHandle, useLayoutEffect, useMemo, useRef } from "react";
import { linesOf } from "./sqlColours";
import "./sqlBox.css";

// Past this the box is plain text: drawing every line again on every key would make typing slow.
const MOST_LINES = 3000;

const Line = memo(function Line({ parts, number, mark }) {
  return (
    <div className={mark ? "havn-sql-line marked" : "havn-sql-line"}>
      <span className="havn-sql-number" title={mark || undefined}>{number}</span>
      {parts.length ? parts.map(([kind, text], i) => (kind ? <span key={i} className={`havn-sql-${kind}`}>{text}</span> : text)) : "\n"}
    </div>
  );
}, (a, b) => a.number === b.number && a.mark === b.mark && a.parts.length === b.parts.length
  && a.parts.every(([kind, text], i) => kind === b.parts[i][0] && text === b.parts[i][1]));

/** A place in `text`: the character where line `line` (from 1), column `col` (from 1) starts. */
export function placeOf(text, line, col = 1) {
  const lines = text.split("\n");
  const at = Math.min(Math.max(line, 1), lines.length) - 1;
  const before = lines.slice(0, at).reduce((n, l) => n + l.length + 1, 0);
  return before + Math.min(Math.max(col, 1) - 1, lines[at].length);
}

/**
 * A textarea for SQL with line numbers and colours. The textarea is an ordinary one, with its undo, selection and
 * spell of keys; the colours are drawn behind it, in the same type and wrapped at the same width.
 * `marks` is {line number: what is wrong there}. `goTo` on the ref puts the cursor at a line and brings it into view.
 */
export default function SqlBox({ text, marks = {}, boxRef, goRef, style, onScroll, ...rest }) {
  const own = useRef(null);
  const behind = useRef(null);
  const setBox = useCallback((el) => {
    own.current = el;
    if (typeof boxRef === "function") boxRef(el);
    else if (boxRef) boxRef.current = el;
  }, [boxRef]);
  const lines = useMemo(() => {
    const count = (text || "").split("\n").length;
    return count > MOST_LINES ? null : linesOf(text || "");
  }, [text]);

  const follow = useCallback(() => {
    const box = own.current, back = behind.current;
    if (!box || !back) return;
    // A scrollbar takes from the width the text is wrapped at.
    if (box.clientWidth) back.style.width = `${box.clientWidth}px`;
    back.style.transform = `translateY(${-box.scrollTop}px)`;
  }, []);
  useLayoutEffect(follow);
  useLayoutEffect(() => {
    if (!own.current || typeof ResizeObserver === "undefined") return undefined;
    const seen = new ResizeObserver(follow);
    seen.observe(own.current);
    return () => seen.disconnect();
  }, [follow]);

  const show = useCallback((line) => {
    const box = own.current, row = behind.current?.children[line - 1];
    if (!box || !row) return;
    const top = row.offsetTop, end = top + row.offsetHeight;
    if (top < box.scrollTop || end > box.scrollTop + box.clientHeight) box.scrollTop = Math.max(0, top - box.clientHeight / 2);
  }, []);
  useImperativeHandle(goRef, () => ({
    show,
    goTo(line, col) {
      const box = own.current;
      if (!box) return;
      const at = placeOf(box.value, line, col);
      box.focus();
      box.setSelectionRange(at, at);
      show(line);
    },
  }), [show]);

  return (
    <div className={lines ? "havn-sql-box" : "havn-sql-box plain"} style={style}>
      {lines && (
        <div ref={behind} className="havn-sql-behind" aria-hidden="true">
          {lines.map((parts, i) => <Line key={i} parts={parts} number={i + 1} mark={marks[i + 1]} />)}
        </div>
      )}
      <textarea
        ref={setBox} spellCheck={false} {...rest}
        onScroll={(e) => { follow(); onScroll?.(e); }}
      />
    </div>
  );
}
