import React, { useEffect, useRef, useState } from "react";
import { sheetName } from "./session";
import "./sheetTabs.css";

/** The open queries. A name is changed by pressing it twice, or with F2. */
export function SheetTabs({ list, at, onPick, onNew, onClose, onRename }) {
  const [naming, setNaming] = useState(null);
  const box = useRef(null);
  useEffect(() => { box.current?.children[at]?.scrollIntoView?.({ block: "nearest", inline: "nearest" }); }, [at, list.length]);

  function move(e, i) {
    const to = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: list.length - 1 }[e.key];
    if (to !== undefined && list[to]) {
      e.preventDefault();
      onPick(to);
      box.current?.children[to]?.querySelector("[role=tab]")?.focus();
    }
    if (e.key === "F2") { e.preventDefault(); setNaming(list[i].id); }
  }

  return (
    <div className="havn-sheets">
      <div ref={box} className="havn-sheets-row" role="tablist" aria-label="Open queries">
        {list.map((sheet, i) => {
          const name = sheetName(sheet, i);
          return (
            <div key={sheet.id} role="presentation" className={i === at ? "havn-sheet open" : "havn-sheet"}>
              {naming === sheet.id ? (
                <input
                  autoFocus defaultValue={name} maxLength={60} aria-label="Name of this query"
                  onFocus={(e) => e.target.select()}
                  onBlur={(e) => { const next = e.target.value.trim(); setNaming(null); if (next !== name) onRename(sheet, next); }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") e.currentTarget.blur();
                    if (e.key === "Escape") { e.currentTarget.value = name; e.currentTarget.blur(); }
                  }}
                />
              ) : (
                <button
                  type="button" role="tab" aria-selected={i === at} tabIndex={i === at ? 0 : -1}
                  onClick={() => onPick(i)} onDoubleClick={() => setNaming(sheet.id)} onKeyDown={(e) => move(e, i)}
                  title={`${name}. Press twice to give it another name.`}
                >
                  <span>{name}</span>
                  {sheet.running && <i role="img" aria-label="running" title="Running" />}
                </button>
              )}
              {(list.length > 1 || sheet.sql.trim()) && (
                <button type="button" className="havn-sheet-close" onClick={() => onClose(sheet.id)} aria-label={`Close ${name}`} title="Close. The text is kept in History.">{"\u00D7"}</button>
              )}
            </div>
          );
        })}
      </div>
      <button type="button" className="havn-sheet-new" onClick={onNew} aria-label="New query" title="New query">+</button>
    </div>
  );
}
