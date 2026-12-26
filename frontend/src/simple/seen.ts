/*
 * What the pages last read, kept while the tab is open. A page someone comes
 * back to is there at once, and is read again behind it every time, so what is
 * kept is never the last word. Emptied when someone signs in or out.
 */

const kept = new Map<string, unknown>();
const MOST = 200;

export const seen = {
  get<T>(key: string): T | undefined {
    return kept.get(key) as T | undefined;
  },
  has: (key: string) => kept.has(key),
  put(key: string, value: unknown) {
    kept.delete(key);
    kept.set(key, value);
    if (kept.size > MOST) kept.delete(kept.keys().next().value as string);
  },
  forget() {
    kept.clear();
    early.clear();
  },
};

/** Whether two things read from the server say the same. */
export const same = (a: unknown, b: unknown) => a === b || JSON.stringify(a) === JSON.stringify(b);

export const homeKey = (locale: string) => `home\n${locale}`;
export const answerKey = (slug: string, locale: string) => `answer\n${slug}\n${locale}`;

/* Reads started before the page that wants them is on the screen. Each is handed over once. */
const early = new Map<string, Promise<unknown>>();

export function readEarly(key: string, load: () => Promise<unknown>) {
  if (early.has(key) || kept.has(key)) return;
  const reading = load();
  // Whoever takes it over hears of a failure; nobody else needs to.
  reading.catch(() => {});
  early.set(key, reading);
}

export function takeEarly<T>(key: string): Promise<T> | undefined {
  const reading = early.get(key) as Promise<T> | undefined;
  early.delete(key);
  return reading;
}
