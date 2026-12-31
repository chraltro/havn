import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useCopy } from "../context";

/** The least a column of names is made on a tile, for the number beside it to be seen. */
const LEAST_NAME = 96;

/** The smallest a table on a big screen is written, as a part of its usual size. */
const LEAST = 0.7;

/**
 * On a tile the columns there is room for share the whole width, and the next one begins past the edge: no hole at the
 * right, and no word cut through. The others come as the table is dragged.
 */
function fillWith(el: HTMLElement): void {
  const heads = [...el.querySelectorAll<HTMLElement>("thead > tr > *")];
  for (const h of heads) [h.style.minWidth, h.style.width] = ["", ""];
  el.removeAttribute("data-narrow");
  const width = heads.map((h) => h.getBoundingClientRect().width);
  const room = el.clientWidth;
  if (width.reduce((sum, w) => sum + w, 0) <= room + 1) return;
  // The first number is there with the names before it, which then break over two lines.
  const main = heads.findIndex((h) => "main" in h.dataset);
  const before = width.slice(0, main + 1).reduce((sum, w) => sum + w, 0);
  if (main > 0 && before > room) {
    const longest = width.slice(0, main).reduce((most, w, i) => (!heads[i].classList.contains("sv-num") && w > (width[most] ?? 0) ? i : most), -1);
    const left = longest < 0 ? 0 : width[longest] - (before - room);
    if (left >= LEAST_NAME) {
      el.setAttribute("data-narrow", "");
      heads.forEach((h, i) => (h.style.minWidth = `${i === longest ? left : width[i]}px`));
      heads[longest].style.width = `${left}px`;
      return;
    }
  }
  let count = 0;
  let used = 0;
  // The space after the last one may lie past the edge.
  const after = parseFloat(getComputedStyle(heads[0]).paddingRight) || 0;
  while (count < width.length && used + width[count] - after <= room + 1) used += width[count++];
  if (count < 2) return;
  for (let i = 0; i < count; i++) heads[i].style.minWidth = `${width[i] + Math.max(0, room - used) / count}px`;
}

/**
 * A number whose last digits are past the edge looks like a smaller number, so a column of numbers is there with all
 * of itself or not at all. The cells keep their place, and come back as the table is dragged.
 * Returns how many columns are past the right edge, in whole or in part.
 */
function hideCut(el: HTMLElement): number {
  const { left, right } = el.getBoundingClientRect();
  const heads = [...el.querySelectorAll<HTMLElement>("thead > tr > *")];
  const box = heads.map((h) => ({ at: h.getBoundingClientRect(), style: getComputedStyle(h) }));
  // The column that stays in view covers the ones that pass under it.
  const over = box.filter((b) => b.style.position === "sticky").map((b) => b.at);
  let past = 0;
  const cut = box.map(({ at, style }, i) => {
    const [from, to] = [at.left, at.right - (parseFloat(style.paddingRight) || 0)];
    if (to > right + 1) past += 1;
    if (!heads[i].classList.contains("sv-num") || style.position === "sticky") return false;
    return to > right + 1 || from < left - 1 || over.some((o) => from < o.right - 1 && to > o.left + 1);
  });
  for (const row of el.querySelectorAll("tr")) {
    let i = 0;
    for (const cell of row.cells) {
      cell.toggleAttribute("data-cut", cut[i + cell.colSpan - 1] ?? false);
      i += cell.colSpan;
    }
  }
  // A row of sums with none of its sums in sight says nothing.
  for (const row of el.querySelectorAll("tfoot tr")) row.toggleAttribute("data-bare", ![...row.querySelectorAll(".sv-num")].some((cell) => cell.textContent && !cell.hasAttribute("data-cut") && !cell.hasAttribute("data-said")));
  return past;
}

interface Props {
  label: string;
  /** How many there are, for the line that says some are out of sight. */
  columns: number;
  /** On a tile: that line is short, and stands under the table. */
  small?: boolean;
  /** On a big screen, where nobody drags anything: the letters are made smaller. */
  fit?: boolean;
  /** What is to be said of its rows, on a tile: it shares the line under the table. */
  note?: string | false;
  /** So many rows that the headings would be out of sight before the last of them. */
  tall?: boolean;
  children: ReactNode;
}

/** A table that can be dragged sideways where it is wider than its place, and says so. */
export default function TableScroll({ label, columns, small, fit, note, tall, children }: Props) {
  const { t } = useCopy();
  const at = useRef<HTMLDivElement>(null);
  const [past, setPast] = useState(0);
  const look = useRef(() => {});
  look.current = () => {
    const el = at.current;
    if (!el) return;
    el.style.removeProperty("--fit");
    const wide = () => el.scrollWidth > el.clientWidth + 1;
    el.classList.remove("sv-tight", "sv-folded");
    if (!fit && wide()) el.classList.add("sv-tight");
    if (!fit && wide()) {
      el.classList.add("sv-folded");
      if (wide()) el.classList.remove("sv-folded");
    }
    if (fit && wide()) el.style.setProperty("--fit", String(Math.max(LEAST, (el.clientWidth / el.scrollWidth) * 0.98)));
    if (small && !fit) fillWith(el);
    const out = hideCut(el);
    if (!el.scrollLeft) setPast(out);
  };
  // The rows may be others than last time.
  useLayoutEffect(() => look.current());
  useEffect(() => {
    const el = at.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const seen = new ResizeObserver(() => look.current());
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  return (
    <>
      {past > 0 && !small && <p className="sv-small sv-wider sv-noprint">{t("table.wider", { count: columns })}</p>}
      <div ref={at} className="sv-table-scroll" role="region" aria-label={label} data-tall={tall ? "" : undefined} tabIndex={0} onScroll={(e) => hideCut(e.currentTarget)}>
        {children}
      </div>
      {small && (past > 0 || !!note) && (
        <p className="sv-small sv-tile-note">
          {note}
          {past > 0 && <span className="sv-noprint"> {fit ? t("table.columns", { shown: columns - past, count: columns }) : t("table.drag", { count: columns })}</span>}
        </p>
      )}
    </>
  );
}
