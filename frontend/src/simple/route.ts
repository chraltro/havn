import { useSyncExternalStore } from "react";

export type Route =
  | { page: "home" }
  | { page: "wizard"; id: string }
  | { page: "answer"; slug: string }
  | { page: "sources"; source: string | null }
  | { page: "dashboards" }
  | { page: "dashboard"; id: string }
  | { page: "present"; id: string }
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
  if (parts.length === 1 && parts[0] === "d") return { page: "dashboards" };
  if (parts.length === 3 && parts[0] === "d" && parts[2] === "present") {
    const id = decode(parts[1]);
    return id ? { page: "present", id } : { page: "missing" };
  }
  const value = parts.length === 2 ? decode(parts[1]) : null;
  if (value && parts[0] === "new") return { page: "wizard", id: value };
  if (value && parts[0] === "d") return { page: "dashboard", id: value };
  if (value && parts[0] === "a") return { page: "answer", slug: value };
  return { page: "missing" };
}

const listeners = new Set<() => void>();
const tell = () => listeners.forEach((f) => f());

function subscribe(f: () => void) {
  listeners.add(f);
  window.addEventListener("popstate", f);
  return () => {
    listeners.delete(f);
    window.removeEventListener("popstate", f);
  };
}

export function navigate(path: string, { replace = false } = {}) {
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  tell();
}

export function useRoute(): Route {
  const url = useSyncExternalStore(subscribe, () => window.location.pathname + window.location.search);
  const at = url.indexOf("?");
  return at < 0 ? matchRoute(url) : matchRoute(url.slice(0, at), url.slice(at));
}
