import { useSyncExternalStore } from "react";

export type Route =
  | { page: "home" }
  | { page: "wizard"; id: string }
  | { page: "answer"; slug: string }
  | { page: "sources"; source: string | null }
  | { page: "settings" }
  /** A figure put together by hand; `to` is the dashboard it goes on when it is saved. */
  | { page: "figure"; to: string | null }
  | { page: "dashboards" }
  | { page: "dashboard"; id: string }
  | { page: "present"; id: string }
  | { page: "reports" }
  /** Without an id it is a new report. */
  | { page: "report_setup"; id: string | null }
  | { page: "report"; id: string }
  | { page: "exports" }
  | { page: "export"; name: string }
  | { page: "connect" }
  | { page: "missing" };

function decode(part: string): string | null {
  try {
    return decodeURIComponent(part);
  } catch {
    return null;
  }
}

export function matchRoute(pathname: string, search = ""): Route {
  const parts = pathname.replace(/\/+$/, "").split("/").slice(2);
  if (parts.length === 0) return { page: "home" };
  if (parts.length === 1 && parts[0] === "sources") {
    return { page: "sources", source: new URLSearchParams(search).get("columns") };
  }
  if (parts.length === 1 && parts[0] === "settings") return { page: "settings" };
  if (parts.length === 1 && parts[0] === "figure") return { page: "figure", to: new URLSearchParams(search).get("to") };
  if (parts.length === 1 && parts[0] === "d") return { page: "dashboards" };
  if (parts.length === 3 && parts[0] === "d" && parts[2] === "present") {
    const id = decode(parts[1]);
    return id ? { page: "present", id } : { page: "missing" };
  }
  if (parts[0] === "reports") {
    if (parts.length === 1) return { page: "reports" };
    if (parts.length === 2 && parts[1] === "new") return { page: "report_setup", id: null };
    const id = decode(parts[1]);
    if (id && parts.length === 2) return { page: "report", id };
    if (id && parts.length === 3 && parts[2] === "edit") return { page: "report_setup", id };
    return { page: "missing" };
  }
  if (parts.length === 1 && parts[0] === "exports") return { page: "exports" };
  if (parts.length === 1 && parts[0] === "connect") return { page: "connect" };
  const value = parts.length === 2 ? decode(parts[1]) : null;
  if (value && parts[0] === "exports") return { page: "export", name: value };
  if (value && parts[0] === "new") return { page: "wizard", id: value };
  if (value && parts[0] === "d") return { page: "dashboard", id: value };
  if (value && parts[0] === "a") return { page: "answer", slug: value };
  return { page: "missing" };
}

const listeners = new Set<() => void>();

function subscribe(f: () => void) {
  listeners.add(f);
  return () => void listeners.delete(f);
}

const here = () => window.location.pathname + window.location.search;

/** How long the page someone leaves stays, at most, while the next one's data is on its way. */
export const HOLD_MS = 600;
let read: ((url: string) => Promise<unknown> | null) | null = null;
/** The address still shown while the one in the address bar is being read. */
let held: string | null = null;
let going = 0;

/** `f` reads what the page at an address needs, or says with null that all of it is there. */
export function readBefore(f: typeof read): () => void {
  read = f;
  return () => {
    if (read === f) read = null;
  };
}

/** Read what the page at `path` needs, for somebody who seems to be on the way there. */
export const readAhead = (path: string) => read?.(path);

/** Show the page the address bar names, once there is something to show on it. */
function change(from: string, then?: () => void) {
  const mine = ++going;
  const show = () => {
    if (mine !== going) return;
    held = null;
    delete document.documentElement.dataset.going;
    listeners.forEach((f) => f());
    then?.();
  };
  const reading = read?.(here());
  if (!reading) return show();
  held = from;
  document.documentElement.dataset.going = "";
  Promise.race([reading, new Promise((r) => setTimeout(r, HOLD_MS))]).then(show, show);
}
const showing = () => held ?? here();

const left = new Map<string, number>();

/** Going back lands where the page was left, once it is tall enough again: its numbers arrive after the page does. */
function comeBack() {
  const y = left.get(here());
  if (!y) return;
  const until = performance.now() + 2000;
  const step = () => {
    if (document.documentElement.scrollHeight - window.innerHeight >= y) window.scrollTo(0, y);
    else if (performance.now() < until) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
// Where the page shown now is; by the time of a popstate the address bar has moved on.
let at = typeof window === "undefined" ? "" : here();
if (typeof window !== "undefined")
  window.addEventListener("popstate", () => {
    const from = held ?? at;
    at = here();
    change(from, comeBack);
  });

export function navigate(path: string, { replace = false, top = false } = {}) {
  const from = showing();
  left.set(from, window.scrollY);
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  at = here();
  change(from, top ? () => window.scrollTo?.(0, 0) : undefined);
}

export function useRoute(): Route {
  const url = useSyncExternalStore(subscribe, showing);
  const query = url.indexOf("?");
  return query < 0 ? matchRoute(url) : matchRoute(url.slice(0, query), url.slice(query));
}
