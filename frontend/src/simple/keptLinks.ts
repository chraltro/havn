/**
 * The links somebody has made in this browser, so that they can be copied or sent again. The server keeps no key of a
 * link, only what it takes to know one. They go when the person signs out, and when a link stops working.
 */
const KEY = "havn_links";

interface Kept {
  id: string;
  /** "answer:slug", and the stretch of time it is shown for when that is not its own. */
  of: string;
  url: string;
  names: boolean;
  until: string;
}

export const linkOf = (kind: string, about: string, time?: string | null) => `${kind}:${about}${time ? `?${time}` : ""}`;

function all(): Kept[] {
  try {
    const got = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(got) ? got.filter((k) => k?.id && k.url && Date.parse(k.until) > Date.now()) : [];
  } catch {
    return [];
  }
}

function write(links: Kept[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(links));
  } catch {
    /* a new link can always be made */
  }
}

export const keepLink = (link: Kept) => write([...all().filter((k) => k.id !== link.id), link]);
export const dropLink = (id: string) => write(all().filter((k) => k.id !== id));
export const keptLink = (id: string): Kept | undefined => all().find((k) => k.id === id);
/** The link to use again: the newest one of the page, with or without names as asked. */
export const linkFor = (of: string, names = false): Kept | undefined => all().reverse().find((k) => k.of === of && k.names === names);
