/*
 * What the page's entry point and the engineer view's rail need to know about
 * the simple view. Kept apart from SimpleApp so neither downloads it.
 */
import { request } from "../api";
import { safeGetItem, safeSetItem } from "../safeStorage";

export interface SimpleConfig {
  enabled: boolean;
  default_view: "simple" | "engineer";
  locale: "nb" | "en";
}

export const VIEW_KEY = "havn_view";

export function isSimplePath(pathname: string): boolean {
  return pathname === "/simple" || pathname.startsWith("/simple/");
}

let config: Promise<SimpleConfig> | null = null;

export function simpleConfig(): Promise<SimpleConfig> {
  config ??= request<SimpleConfig>("/simple/config", { retryable: false }).catch((e) => {
    config = null;
    throw e;
  });
  return config;
}

export function rememberView(view: "simple" | "engineer") {
  safeSetItem(VIEW_KEY, view);
}

// The engineer view must not wait on this answer for long: a server that is
// slow or down has its own screens for that.
const CONFIG_WAIT_MS = 1500;

/**
 * Whether a visit to `pathname` belongs in the simple view. Only the exact
 * path "/" can move; every other path of the engineer view is a bookmark.
 */
export async function opensSimple(pathname: string, load = simpleConfig): Promise<boolean> {
  if (pathname !== "/") return false;
  const stored = safeGetItem(VIEW_KEY);
  if (stored === "simple") return true;
  if (stored) return false;
  try {
    const got = await Promise.race([
      load(),
      new Promise<null>((resolve) => setTimeout(() => resolve(null), CONFIG_WAIT_MS)),
    ]);
    return !!got && got.enabled && got.default_view === "simple";
  } catch {
    return false;
  }
}
