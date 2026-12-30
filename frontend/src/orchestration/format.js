import { $tag } from "../words";

export const MID_DOT = "\u00B7";

/** `iso` on the clock of `zone`, so that it reads like the schedule does. */
export function onItsClock(iso, zone) {
  if (!iso) return null;
  const look = { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };
  try {
    return new Date(iso).toLocaleString($tag(), zone && !zone.startsWith("server") ? { ...look, timeZone: zone } : look);
  } catch {
    return new Date(iso).toLocaleString($tag(), look);
  }
}

export function formatIn(dateStr) {
  if (!dateStr) return "";
  const then = new Date(dateStr).getTime();
  if (isNaN(then)) return "";
  const diff = then - Date.now();
  if (diff < 0) return "now";
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return "< 1m";
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `in ${hours}h ${minutes % 60}m`;
  const days = Math.floor(hours / 24);
  return `in ${days}d ${hours % 24}h`;
}
