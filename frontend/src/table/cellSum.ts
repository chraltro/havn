import { useEffect } from "react";
import { number } from "../charts/format";
import { placesOf } from "../charts/rounding";
import { totalOf } from "./totals";
import "./cellSum.css";

/**
 * Dragging over the numbers of a table says what they add up to, as a spreadsheet does. One listener for the whole
 * page: a table takes part by marking its cells with `counted`. A finger scrolls, and drags nothing.
 */

const WORDS = {
  nb: { sum: "Sum", average: "Snitt", count: "Antall" },
  en: { sum: "Sum", average: "Average", count: "Count" },
};

/** What marks a cell as a number that can be counted: nothing for codes and years, and no sum for shares. `size` is what one stands for: a thousand in a column written in thousands. */
export function counted(name: string, numeric: boolean, value: unknown, code: boolean, size = 1): { "data-n"?: string; "data-share"?: ""; "data-size"?: string } {
  if (!numeric || code || value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return {};
  return { "data-n": String(value), ...((size < 1 || totalOf(name, [1]) === null) && { "data-share": "" }), ...(size !== 1 && { "data-size": String(size) }) };
}

export interface Counted {
  count: number;
  /** Null for shares, which do not add up to anything. */
  sum: number | null;
  average: number;
  /** What one stands for in all of the cells, and in what is said about them. */
  size: number;
}

export function count(cells: Element[]): Counted | null {
  const numbers = cells.filter((c) => c.hasAttribute("data-n"));
  if (!numbers.length) return null;
  const sizes = new Set(numbers.map((c) => c.getAttribute("data-size") ?? "1"));
  const size = sizes.size === 1 ? Number([...sizes][0]) : 1;
  const all = totalOf("", numbers.map((c) => c.getAttribute("data-n")))!;
  return { count: numbers.length, sum: numbers.some((c) => c.hasAttribute("data-share")) ? null : all, average: all / numbers.length, size };
}

const cellAt = (at: EventTarget | null) => (at instanceof Element ? at.closest<HTMLTableCellElement>("tbody td") : null);

/** The cells of the rectangle with `a` and `b` in its corners, line by line. */
export function between(a: HTMLTableCellElement, b: HTMLTableCellElement): HTMLTableCellElement[][] {
  const body = a.closest("tbody")!;
  const rows = [...body.rows];
  const [top, bottom] = [rows.indexOf(a.parentElement as HTMLTableRowElement), rows.indexOf(b.parentElement as HTMLTableRowElement)].sort((x, y) => x - y);
  const [from, to] = [a.cellIndex, b.cellIndex].sort((x, y) => x - y);
  return rows.slice(top, bottom + 1).map((r) => [...r.cells].slice(from, to + 1)).filter((r) => r.length);
}

function follow(): () => void {
  let start: HTMLTableCellElement | null = null;
  let chosen: HTMLTableCellElement[][] = [];
  let dragged = false;
  let box: HTMLElement | null = null;

  const clear = () => {
    chosen.flat().forEach((c) => c.removeAttribute("data-chosen"));
    chosen = [];
    box?.remove();
    box = null;
  };
  const say = () => {
    const found = count(chosen.flat());
    if (!found) return void box?.replaceChildren();
    const locale = document.documentElement.lang.startsWith("en") ? "en" : "nb";
    const write = (v: number) => `${number(locale, v / found.size, { maximumFractionDigits: placesOf(v, found.size) })}${found.size < 1 ? (locale === "nb" ? "\u00a0%" : "%") : ""}`;
    const words = WORDS[locale];
    if (!box) {
      box = document.createElement("div");
      box.className = "havn-cell-sum";
      box.setAttribute("role", "status");
      document.body.append(box);
    }
    const parts: [string, string][] = [
      ...(found.sum === null ? [] : [[words.sum, write(found.sum)] as [string, string]]),
      [words.average, write(found.average)],
      [words.count, String(found.count)],
    ];
    // Over whatever stands at the bottom of the page.
    const bar = document.querySelector(".sv-bar")?.getBoundingClientRect();
    if (bar?.height && bar.top < window.innerHeight) box.style.bottom = `${window.innerHeight - bar.top + 12}px`;
    box.replaceChildren(
      ...parts.map(([name, value]) => {
        const one = document.createElement("span");
        const amount = document.createElement("b");
        amount.textContent = value;
        one.append(`${name} `, amount);
        return one;
      }),
    );
  };
  const choose = (to: HTMLTableCellElement) => {
    chosen.flat().forEach((c) => c.removeAttribute("data-chosen"));
    chosen = between(start!, to);
    chosen.flat().forEach((c) => c.setAttribute("data-chosen", ""));
    document.getSelection()?.removeAllRanges();
    say();
  };

  const down = (e: PointerEvent) => {
    if (e.button !== 0 || (box && e.target instanceof Node && box.contains(e.target))) return;
    const at = cellAt(e.target);
    if (e.shiftKey && start?.isConnected && at && at.closest("tbody") === start.closest("tbody")) {
      e.preventDefault();
      dragged = true;
      return choose(at);
    }
    clear();
    dragged = false;
    start = at && e.pointerType !== "touch" && at.closest("tbody")!.querySelector("[data-n]") ? at : null;
  };
  const move = (e: PointerEvent) => {
    if (!start || !(e.buttons & 1)) return;
    const at = cellAt(e.target);
    if (!at || at.closest("tbody") !== start.closest("tbody") || (at === start && !dragged)) return;
    dragged = true;
    choose(at);
  };
  // The one who let go over another cell than they pressed has not pressed anything.
  const click = (e: MouseEvent) => {
    if (!dragged) return;
    dragged = false;
    e.stopPropagation();
    e.preventDefault();
  };
  const select = (e: Event) => dragged && e.preventDefault();
  const key = (e: KeyboardEvent) => e.key === "Escape" && clear();
  const copy = (e: ClipboardEvent) => {
    const taken = document.getSelection();
    if (!chosen.length || !e.clipboardData || (taken && !taken.isCollapsed)) return;
    e.clipboardData.setData("text/plain", chosen.map((r) => r.map((c) => c.textContent?.trim().replace(/(\d)[\u00a0\u202f](?=\d)/g, "$1").replace(/^−/, "-") ?? "").join("\t")).join("\n"));
    e.preventDefault();
    e.stopImmediatePropagation();
  };
  const on: [string, (e: any) => void, boolean][] = [
    ["pointerdown", down, true], ["pointermove", move, false], ["click", click, true], ["selectstart", select, false], ["keydown", key, false], ["copy", copy, true],
  ];
  on.forEach(([name, does, first]) => document.addEventListener(name, does, first));
  return () => {
    clear();
    on.forEach(([name, does, first]) => document.removeEventListener(name, does, first));
  };
}

export const useCellSum = (): void => useEffect(follow, []);
