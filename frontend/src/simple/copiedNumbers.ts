import { useEffect } from "react";

/** A number as a page writes it, with the unit a cell may have: "−68 698,16", "20,3 %". */
const NUMBER = /^[−+-]?\d[\d\u00a0\u202f .,]*(\s?%)?$/;

/** The number as a spreadsheet reads it, with an ordinary minus and no spaces in it; other text as it is. */
export function plainNumber(text: string): string {
  const at = text.trim();
  return NUMBER.test(at) ? at.replace("−", "-").replace(/(\d)[\u00a0\u202f](?=\d)/g, "$1") : text;
}

/** What is copied from a table goes into a spreadsheet: a long minus sign there makes a loss into text, and the sum leaves it out. */
export function copyPlain(e: ClipboardEvent): void {
  const chosen = document.getSelection();
  if (!e.clipboardData || !chosen?.rangeCount || chosen.isCollapsed) return;
  const range = chosen.getRangeAt(0);
  const within = range.commonAncestorContainer;
  const at = within instanceof Element ? within : within.parentElement;
  if (at?.closest("input, textarea, [contenteditable]")) return;
  const box = document.createElement("div");
  if (at?.closest("td")) {
    const text = chosen.toString();
    if (plainNumber(text) === text) return;
    e.clipboardData.setData("text/plain", plainNumber(text));
    e.preventDefault();
    return;
  }
  box.append(range.cloneContents());
  const cells = box.querySelectorAll("td");
  if (!cells.length) return;
  for (const cell of cells) {
    const text = cell.textContent ?? "";
    if (plainNumber(text) !== text) cell.textContent = plainNumber(text);
  }
  // Rows without the table round them are not read as one.
  const whole = box.querySelector("table") ? box.innerHTML : `<table>${box.innerHTML}</table>`;
  const lines = chosen.toString().split("\n");
  e.clipboardData.setData("text/plain", lines.map((line) => line.split("\t").map(plainNumber).join("\t")).join("\n"));
  e.clipboardData.setData("text/html", whole);
  e.preventDefault();
}

export function useCopiedNumbers(): void {
  useEffect(() => {
    document.addEventListener("copy", copyPlain);
    return () => document.removeEventListener("copy", copyPlain);
  }, []);
}
