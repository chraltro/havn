const KEY = "havn.simple.sessions";
const KEEP = 50;
const memory = new Set<string>();

function read(): string[] {
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) || "[]");
    return Array.isArray(kept) ? kept.filter((id) => typeof id === "string") : [];
  } catch {
    return [];
  }
}

/** Remember that this tab started or opened a session. The browser keeps it for the tab, across reloads. */
export function markMine(id: string) {
  memory.add(id);
  try {
    sessionStorage.setItem(KEY, JSON.stringify([...read().filter((kept) => kept !== id), id].slice(-KEEP)));
  } catch {
    // Storage switched off: this page load still remembers.
  }
}

/** Whether this tab started or opened the session. One it did not may be open in another tab. */
export function isMine(id: string): boolean {
  return memory.has(id) || read().includes(id);
}
