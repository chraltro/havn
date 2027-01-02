import { useSyncExternalStore } from "react";
import { topInPlace } from "./topInPlace";

export type Route =
  | { page: "home" }
  | { page: "wizard"; id: string }
  /** Every saved answer, by name. */
  | { page: "answers" }
  | { page: "answer"; slug: string }
  | { page: "sources"; source: string | null }
  | { page: "settings" }
  | { page: "new-password" }
  /** A figure put together by hand; `to` is the dashboard it goes on when it is saved. */
  | { page: "figure"; to: string | null }
  | { page: "dashboards" }
  | { page: "dashboard"; id: string }
  | { page: "present"; id: string }
  | { page: "reports" }
  /** Without an id it is a new report. */
  | { page: "report_setup"; id: string | null; board?: string | null; period?: string | null }
  /** `version` is one of the times it was prepared, when it is not the last. */
  | { page: "report"; id: string; version?: number }
  | { page: "exports" }
  | { page: "export"; name: string }
  | { page: "connect" }
  | { page: "data_use" }
  /** What somebody without a login gets to see of an answer, a dashboard or a report, and the link to it. */
  | { page: "share"; kind: "answer" | "dashboard" | "report"; about: string }
  | { page: "links" }
  | { page: "person"; username: string }
  /** What the company has decided for all its numbers. */
  | { page: "rules" }
  /** What havn is to remember, with the one to open. */
  | { page: "notes"; note: string | null }
  | { page: "judge"; model: string | null }
  /** Two lists of the same money held against each other. */
  | { page: "cash" }
  | { page: "matching"; left: string; right: string; month: string }
  /** The mail account e-mail is sent from. */
  | { page: "mail" }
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
  if (parts.length === 1 && parts[0] === "answers") return { page: "answers" };
  if (parts.length === 1 && parts[0] === "settings") return { page: "settings" };
  if (parts.length === 1 && parts[0] === "new-password") return { page: "new-password" };
  if (parts.length === 1 && parts[0] === "figure") return { page: "figure", to: new URLSearchParams(search).get("to") };
  if (parts.length === 1 && parts[0] === "d") return { page: "dashboards" };
  if (parts.length === 3 && parts[0] === "d" && parts[2] === "present") {
    const id = decode(parts[1]);
    return id ? { page: "present", id } : { page: "missing" };
  }
  if (parts[0] === "reports") {
    if (parts.length === 1) return { page: "reports" };
    const asked = new URLSearchParams(search);
    if (parts.length === 2 && parts[1] === "new")
      return { page: "report_setup", id: null, ...(asked.get("board") ? { board: asked.get("board"), period: asked.get("period") } : {}) };
    const id = decode(parts[1]);
    const version = Number(asked.get("version")) || 0;
    if (id && parts.length === 2) return { page: "report", id, ...(version > 0 ? { version } : {}) };
    if (id && parts.length === 3 && parts[2] === "edit") return { page: "report_setup", id };
    return { page: "missing" };
  }
  if (parts.length === 1 && parts[0] === "exports") return { page: "exports" };
  if (parts.length === 1 && parts[0] === "data") return { page: "data_use" };
  if (parts.length === 1 && parts[0] === "links") return { page: "links" };
  if (parts.length === 1 && parts[0] === "rules") return { page: "rules" };
  if (parts.length === 1 && parts[0] === "notes")
    return { page: "notes", note: new URLSearchParams(search).get("note") };
  if (parts[0] === "judge" && parts.length < 3) return { page: "judge", model: parts[1] ? decode(parts[1]) : null };
  if (parts.length === 1 && parts[0] === "matching") {
    const asked = new URLSearchParams(search);
    const [left, right, month] = ["left", "right", "month"].map((k) => asked.get(k) ?? "");
    return { page: "matching", left, right, month };
  }
  if (parts.length === 1 && parts[0] === "cash") return { page: "cash" };
  if (parts.length === 1 && parts[0] === "mail") return { page: "mail" };
  if (parts.length === 1 && parts[0] === "share") {
    const asked = new URLSearchParams(search);
    const kind = (["answer", "dashboard", "report"] as const).find((k) => asked.get(k));
    return kind ? { page: "share", kind, about: asked.get(kind)! } : { page: "missing" };
  }
  if (parts.length === 1 && parts[0] === "connect") return { page: "connect" };
  const value = parts.length === 2 ? decode(parts[1]) : null;
  if (value && parts[0] === "people") return { page: "person", username: value };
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
function change(from: string, { top = false, then }: { top?: boolean; then?: () => void } = {}) {
  const mine = ++going;
  const show = (late = false) => {
    if (mine !== going) return;
    held = null;
    const { dataset } = document.documentElement;
    delete dataset.going;
    // It has been waited for already: the outline is there at once, and not an empty page first.
    if (late) dataset.waited = "";
    else delete dataset.waited;
    // While the page that is left still has somewhere to scroll: afterwards the phone takes no notice of it.
    if (top) window.scrollTo?.(0, 0);
    listeners.forEach((f) => f());
    then?.();
  };
  const reading = read?.(here());
  if (!reading) return show();
  held = from;
  document.documentElement.dataset.going = "";
  Promise.race([reading.then(() => false), new Promise<boolean>((r) => setTimeout(() => r(true), HOLD_MS))]).then(show, () => show());
}
const showing = () => held ?? here();

const left = new Map<string, number>();

/** Going back lands where the page was left, once it is tall enough again: its numbers arrive after the page does. */
function comeBack() {
  const y = left.get(here());
  if (!y) return topInPlace();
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
    change(from, { then: comeBack });
  });

/** `state` stays with the page in the browser's history, and is there again after a reload. */
export function navigate(path: string, { replace = false, top = false, state = null }: { replace?: boolean; top?: boolean; state?: unknown } = {}) {
  const from = showing();
  left.set(from, window.scrollY);
  // Another page is read from its top, however it was come to.
  top ||= !replace && path.split("?")[0] !== window.location.pathname;
  if (replace) window.history.replaceState(state, "", path);
  else window.history.pushState(state, "", path);
  at = here();
  change(from, { top, then: top ? topInPlace : undefined });
}

export function useRoute(): Route {
  const url = useSyncExternalStore(subscribe, showing);
  const query = url.indexOf("?");
  return query < 0 ? matchRoute(url) : matchRoute(url.slice(0, query), url.slice(query));
}
