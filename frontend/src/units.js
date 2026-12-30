import { $own } from "./words";

/*
 * How the engineer view writes a length of time, a size and a large count.
 * One of each, so the same run does not read "850ms" on one page and "850 ms" on another.
 */

const NO_VALUE = "–";

/** "850 ms", "2.4 s", "1m 48s", "2h 5m". Nothing measured is `none`. */
export function duration(ms, none = NO_VALUE) {
  if (ms == null) return none;
  const v = Number(ms);
  if (v < 0) return `-${duration(-v)}`;
  if (Math.round(v) < 1000) return `${Math.round(v)} ms`;
  if (v < 59950) return `${(v / 1000).toFixed(1)} s`;
  const seconds = Math.round(v / 1000);
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  const minutes = Math.round(seconds / 60);
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

const UNITS = ["B", "KB", "MB", "GB", "TB"];

/** A size as its number and its unit, for where the two are drawn apart. */
export function sizeParts(bytes) {
  let v = Number(bytes);
  let i = 0;
  while (v >= 1024 && i < UNITS.length - 1) {
    v /= 1024;
    i++;
  }
  return { value: v.toFixed(v >= 10 || i === 0 ? 0 : 1), unit: UNITS[i] };
}

/** "512 B", "1.8 GB". Nothing measured is `none`. */
export function size(bytes, none = NO_VALUE) {
  if (bytes == null) return none;
  const { value, unit } = sizeParts(bytes);
  return `${value} ${unit}`;
}

/** Every digit, grouped as the reader's language does it: "1,234". */
export const whole = (n, none = NO_VALUE) => (n == null ? none : Number(n).toLocaleString($own()));

/** A large count shortened for a narrow place: "950", "1.2K", "41.2M". */
export function short(n, none = NO_VALUE) {
  if (n == null) return none;
  const v = Number(n);
  for (const [least, letter] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]]) {
    if (Math.abs(v) >= least) return `${(v / least).toFixed(1)}${letter}`;
  }
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}

/** A time from the server as a day and a clock: "28 Dec 2026, 17:12". What is no time is given back as it is. */
export function dateAndTime(iso, none = "", { year = true } = {}) {
  if (!iso) return none;
  const at = new Date(iso);
  return isNaN(at) ? iso : at.toLocaleString($own(), { year: year ? "numeric" : undefined, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

/** The day alone: "28 Dec 2026". */
export function dateOnly(iso, none = "") {
  if (!iso) return none;
  const at = new Date(iso);
  return isNaN(at) ? iso : at.toLocaleDateString($own(), { year: "numeric", month: "short", day: "numeric" });
}
