import React from "react";
import { inWindow } from "../a11y";
import { S } from "./styles";

export function PinMenu({ columns, contextMenuRef, handlePin, x, y, colIndex, isPinned }) {
  return (
    <div
      ref={(el) => {
        contextMenuRef.current = el;
        inWindow(el);
      }}
      role="menu"
      aria-label={`Pin column ${columns[colIndex]}`}
      style={{ ...S.contextMenu, left: x, top: y }}
      onKeyDown={(e) => {
        // Up/Down move between the items, like any menu.
        if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
        e.preventDefault();
        const items = [...e.currentTarget.querySelectorAll("button")];
        const i = items.indexOf(document.activeElement);
        const next = e.key === "ArrowDown" ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
        items[next]?.focus();
      }}
    >
      <button type="button" role="menuitem" className="havn-st-ctx-item" style={S.contextMenuItem} onClick={() => handlePin(colIndex, "left")}>Pin left</button>
      <button type="button" role="menuitem" className="havn-st-ctx-item" style={S.contextMenuItem} onClick={() => handlePin(colIndex, "right")}>Pin right</button>
      {isPinned && <button type="button" role="menuitem" className="havn-st-ctx-item" style={S.contextMenuItem} onClick={() => handlePin(colIndex, "unpin")}>Unpin</button>}
    </div>
  );
}
