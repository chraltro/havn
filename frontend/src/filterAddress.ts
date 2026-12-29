/* The filters of a dashboard in the address, the same in both views, so that a link between them opens with the same choices. */

const OF_FILTER = "f_";

/** The filters in the address, as both views write them there. */
export function filtersInAddress(): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of new URLSearchParams(window.location.search)) {
    if (!key.startsWith(OF_FILTER)) continue;
    let read: unknown = value;
    // A date or a name is written as it is; several of them, a range, or yes and no, as JSON.
    if (/^([[{]|(true|false)$)/.test(value)) {
      try {
        read = JSON.parse(value);
      } catch {
        // A name that begins with a bracket.
      }
    }
    out[key.slice(OF_FILTER.length)] = read;
  }
  return out;
}

/** `filters` for an address: one that starts with a value and has been emptied is there as empty. */
export const asChosen = (filters: Record<string, unknown> = {}, starts: Record<string, unknown> = {}): Record<string, unknown> => ({
  ...Object.fromEntries(Object.keys(starts).map((k) => [k, ""])),
  ...filters,
});

/** What the page opens with: what the address says, and what the dashboard starts with where it says nothing. */
export const openedWith = (starts: Record<string, unknown> = {}, said: Record<string, unknown> = filtersInAddress()): Record<string, unknown> =>
  Object.fromEntries(Object.entries({ ...starts, ...said }).filter(([, v]) => v !== "" && v !== null && v !== undefined));

/** `path` with `filters` in it, for a link that opens the same dashboard with the same choices. */
export function withFilters(path: string, filters: Record<string, unknown>): string {
  const url = new URL(path, window.location.origin);
  for (const key of [...url.searchParams.keys()]) if (key.startsWith(OF_FILTER)) url.searchParams.delete(key);
  for (const [k, v] of Object.entries(filters)) url.searchParams.set(OF_FILTER + k, typeof v === "object" ? JSON.stringify(v) : String(v));
  return url.pathname + url.search;
}
