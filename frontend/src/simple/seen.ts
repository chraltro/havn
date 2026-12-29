/*
 * What the pages last read, kept while the tab is open. A page someone comes
 * back to is there at once, and is read again behind it every time, so what is
 * kept is never the last word. Emptied when someone signs in or out.
 */
import { onWrite } from "../api";

const kept = new Map<string, { value: unknown; turn: number; at: number }>();
const MOST = 200;
let turn = 0;

export const seen = {
  get<T>(key: string): T | undefined {
    return kept.get(key)?.value as T | undefined;
  },
  has: (key: string) => kept.has(key),
  /** When it was read. */
  at: (key: string) => kept.get(key)?.at ?? null,
  /** Whether nothing has been written since it was read. */
  current: (key: string) => kept.get(key)?.turn === turn,
  put(key: string, value: unknown) {
    kept.delete(key);
    kept.set(key, { value, turn, at: Date.now() });
    if (kept.size > MOST) kept.delete(kept.keys().next().value as string);
  },
  forget() {
    kept.clear();
    seen.written();
  },
  /** Drop what was read under a name that starts with `start`, but not under `but`. */
  drop(start: string, but?: string | null) {
    for (const key of [...kept.keys()]) if (key.startsWith(start) && key !== but) kept.delete(key);
  },
  /** Something has been changed on the server: what is on its way was asked for before that. */
  written() {
    turn += 1;
    early.clear();
  },
  /** Goes up at every change. */
  turn: () => turn,
};

/** Whether two things read from the server say the same. */
export const same = (a: unknown, b: unknown) => a === b || JSON.stringify(a) === JSON.stringify(b);

export const homeKey = (locale: string) => `home\n${locale}`;
export const pageKey = (page: string, locale: string, id: string | null = null) => `${page}\n${id ?? ""}\n${locale}`;
export const answerKey = (slug: string, locale: string) => `answer\n${slug}\n${locale}`;

/* Reads started before the page that wants them is on the screen. Each is handed over once, while it is new. */
const early = new Map<string, { at: number; reading: Promise<unknown>; value?: unknown }>();
const NEW_MS = 10_000;
const waiting = (key: string) => {
  const read = early.get(key);
  return read && Date.now() - read.at < NEW_MS ? read : undefined;
};

/** Start reading `key`, unless it is known. Resolves when it is; undefined when there is nothing to wait for. */
export function readEarly(key: string, load: () => Promise<unknown>): Promise<unknown> | undefined {
  if (seen.current(key)) return;
  const before = waiting(key);
  if (before) return before.value === undefined ? before.reading : undefined;
  const read: { at: number; reading: Promise<unknown>; value?: unknown } = { at: Date.now(), reading: load() };
  // Whoever takes it over hears of a failure; nobody else needs to.
  read.reading.then((value) => (read.value = value), () => {});
  early.set(key, read);
  return read.reading;
}

/** What was read early under `key`, when it has arrived. */
export const peekEarly = <T,>(key: string): T | undefined => waiting(key)?.value as T | undefined;

export function takeEarly<T>(key: string): Promise<T> | undefined {
  const read = waiting(key);
  early.delete(key);
  return read?.reading as Promise<T> | undefined;
}

onWrite.add(seen.written);
