/**
 * Bring the open file or table into view in its list, unless somebody is
 * working in that list: a row that moves under the pointer is not the row
 * that gets the click.
 */
export function revealRow(row) {
  const list = row?.closest("[data-havn-list]");
  if (!row || list?.matches(":hover") || list?.contains(document.activeElement)) return;
  row.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
}
