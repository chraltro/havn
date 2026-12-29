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

const READ = "havn.simple.read";

const readOnes = (): string[] => {
  try {
    const kept = JSON.parse(localStorage.getItem(READ) || "[]");
    return Array.isArray(kept) ? kept.filter((id) => typeof id === "string") : [];
  } catch {
    return [];
  }
};

/** Remember that the answer of a session has been on the screen. */
export function markRead(id: string) {
  try {
    localStorage.setItem(READ, JSON.stringify([...readOnes().filter((kept) => kept !== id), id].slice(-KEEP)));
  } catch {
    // The front page then goes on saying that it is there.
  }
}

/** It is being worked out again, and what comes has not been read. */
export function markUnread(id: string) {
  try {
    localStorage.setItem(READ, JSON.stringify(readOnes().filter((kept) => kept !== id)));
  } catch {
    // As above.
  }
}

export const wasRead = (id: string): boolean => readOnes().includes(id);

/** Whether this tab started or opened the session. One it did not may be open in another tab. */
export function isMine(id: string): boolean {
  return memory.has(id) || read().includes(id);
}

const cancelled = new Set<string>();

/** Remember that the person cancelled a session here, before the server has been told. */
export function markCancelled(id: string, on: boolean) {
  if (on) cancelled.add(id);
  else cancelled.delete(id);
}

export const wasCancelled = (id: string): boolean => cancelled.has(id);
