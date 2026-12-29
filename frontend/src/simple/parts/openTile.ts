import type { MouseEvent } from "react";
import { navigate } from "../route";

/** A click anywhere on a tile follows its title's link, unless it was on a control or marked some text. */
export function openTile(href: string | null | undefined, state?: unknown) {
  return (e: MouseEvent<HTMLElement>) => {
    if (!href || e.defaultPrevented || e.metaKey || e.ctrlKey) return;
    if ((e.target as HTMLElement).closest("a, button, input, select, .sv-table-scroll")) return;
    if (window.getSelection?.()?.toString()) return;
    navigate(href, { top: true, state });
  };
}
