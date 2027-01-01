/*
 * What the page's entry point and the engineer view's rail need to know about
 * the simple view. Kept apart from SimpleApp so neither downloads it.
 */
import { request } from "../api";
import { safeGetItem, safeSetItem, tabGetItem, tabSetItem } from "../safeStorage";

export interface SimpleConfig {
  enabled: boolean;
  default_view: "simple" | "engineer";
  locale: "nb" | "en";
}

export const VIEW_KEY = "havn_view";

export function isSimplePath(pathname: string): boolean {
  return pathname === "/simple" || pathname.startsWith("/simple/");
}

/** Where the simple view shows one dashboard. */
export const simpleDashboardPath = (id: string): string => `/simple/d/${encodeURIComponent(id)}`;

let config: Promise<SimpleConfig> | null = null;

export function simpleConfig(): Promise<SimpleConfig> {
  config ??= request<SimpleConfig>("/simple/config", { retryable: false }).catch((e) => {
    config = null;
    throw e;
  });
  return config;
}

/**
 * Keeps which view somebody went to. The simple view is kept in the browser.
 * The engineer view lasts as long as the tab: a look into it does not change
 * what the project opens with the next time.
 */
export function rememberView(view: "simple" | "engineer") {
  tabSetItem(VIEW_KEY, view === "engineer" ? view : null);
  safeSetItem(VIEW_KEY, view === "simple" ? view : null);
}

/** Whether the account is locked to the simple view. "true" typed as text counts, as it does on the server. */
export function lockedToSimple(user: { attributes?: Record<string, unknown> } | null | undefined): boolean {
  return /^(true|1)$/i.test(String(user?.attributes?.simple_only).trim());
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
  if (tabGetItem(VIEW_KEY) === "engineer") return false;
  const stored = safeGetItem(VIEW_KEY);
  const got = await Promise.race([
    load().catch(() => null),
    new Promise<null>((resolve) => setTimeout(() => resolve(null), CONFIG_WAIT_MS)),
  ]);
  // Someone who chose the simple view gets it unless the server says it is
  // off; a server that does not answer is told on its own screen.
  if (!got) return stored === "simple";
  return got.enabled && (stored === "simple" || got.default_view === "simple");
}
