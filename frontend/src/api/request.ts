import { viewAs } from "../viewAs";
import type { AuthStatus, LoginResult, UserInfo } from "./types/people";

const BASE = "/api";

const REQUEST_TIMEOUT_MS = 30000;

const MAX_RETRIES = 3;

const RETRY_BACKOFF = [1000, 2000, 4000];

let authToken: string | null = localStorage.getItem("havn_token") || null;

const SIGNED_OUT = "Authentication required";

/** ``ended``: somebody was signed in, and the server no longer knows them. */
let session: "none" | "open" | "ended" = "none";

let back: { again: Promise<void>; signedIn: () => void } | null = null;

/** Resolves when the person whose session ended has signed in again. Rejects when the caller gives up first. */
function signedInAgain(signal?: AbortSignal | null): Promise<void> {
  if (!back) {
    let signedIn = () => {};
    back = { again: new Promise<void>((resolve) => (signedIn = resolve)), signedIn };
  }
  const { again } = back;
  if (!signal) return again;
  return new Promise((resolve, reject) => {
    const stop = () => reject(new DOMException("Aborted", "AbortError"));
    if (signal.aborted) return stop();
    signal.addEventListener("abort", stop, { once: true });
    again.then(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    });
  });
}

/** What every request carries: who is signed in, and whom they look as. */
const credentials = (token: string | null): Record<string, string> => ({
  ...(token && { Authorization: `Bearer ${token}` }),
  ...(viewAs() && { "X-Havn-View-As": encodeURIComponent(viewAs()!) }),
});

/** The server refused ``sent``. Whoever signed in after it was sent keeps their session. */
function refused(sent: string | null) {
  if (authToken !== sent) return;
  authToken = null;
  localStorage.removeItem("havn_token");
  if (session === "open") session = "ended";
  window.dispatchEvent(new Event("havn_auth_required"));
}

/** ``fetch`` of a path under /api as whoever is signed in. A session that ends holds it until they are back. */
export async function signedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  for (;;) {
    if (session === "ended") await signedInAgain(init.signal);
    const sent = authToken;
    const res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { ...(init.headers as Record<string, string>), ...credentials(sent) },
    });
    if (res.status !== 401) return res;
    refused(sent);
    if (session === "none") throw new Error(SIGNED_OUT);
  }
}

/** Parse an error response into a human-readable message */
export async function parseErrorResponse(res: Response, path: string): Promise<string> {
  const status = res.status;
  let text = "";
  try {
    text = await res.text();
  } catch {
    // ignore read errors
  }

  // Try JSON first
  if (text) {
    try {
      const json = JSON.parse(text);
      // FastAPI/Pydantic validation errors (422)
      if (status === 422 && json.detail) {
        if (Array.isArray(json.detail)) {
          const msgs = json.detail.map((d: { loc?: string[]; msg?: string }) => {
            const loc = d.loc ? d.loc.join(" > ") : "";
            return loc ? `${loc}: ${d.msg}` : d.msg || "Validation error";
          });
          return `Validation error (422): ${msgs.join("; ")}`;
        }
        return `Validation error (422): ${typeof json.detail === "string" ? json.detail : JSON.stringify(json.detail)}`;
      }
      // Standard error/detail fields
      const said = json.error || (typeof json.detail === "string" ? json.detail : json.detail && JSON.stringify(json.detail)) || json.message;
      // A refusal in words needs no number in front of it. One without any, like a missing address, is told below.
      if (said && status < 500 && !(status === 404 && said === "Not Found")) return `${said}`;
      if (said && status >= 500) return `Error (${status}): ${said}`;
    } catch {
      // Not JSON — check if HTML
    }
  }

  // HTML response — don't show raw HTML to users
  if (text && (text.includes("<html") || text.includes("<!DOCTYPE") || text.includes("<!doctype"))) {
    if (status >= 500) return `Server error (${status}). The server may be restarting.`;
    return `Server error (${status})`;
  }

  // Specific status code messages
  if (status === 404) return `Not found: ${path}`;
  if (status === 429) return "Rate limited. Please wait and try again.";
  if (status >= 500) return `Server error (${status}). The server may be restarting.`;

  // Fallback
  return text ? `Error (${status}): ${text}` : `Error (${status}): ${res.statusText}`;
}

/** Determine if a request is safe to retry (GET, or explicitly marked retryable) */
function isRetryable(method: string | undefined, retryable: boolean | undefined): boolean {
  if (retryable !== undefined) return retryable;
  const m = (method || "GET").toUpperCase();
  return m === "GET" || m === "HEAD" || m === "OPTIONS";
}

/** A 4xx a caller asked to handle itself (see `RequestOptions.accept`), with its parsed body. */
export class StatusError extends Error {
  constructor(public status: number, public body: any) {
    super(typeof body?.detail === "string" ? body.detail : `Error (${status})`);
  }
}

/** One thing somebody else has saved since the page read it. */
export interface Clash {
  changes: { what: string; of?: string | null; theirs: unknown; yours: unknown }[];
  who: string | null;
  at: string | null;
  /** Sent back to write over the version that was shown, and no later one. */
  token: string;
}

/** What was not saved, because the person chose the version that stood there. */
export class Kept extends StatusError {
  constructor(public clash: Clash) {
    super(409, { detail: "The other version was kept" });
  }
}

/** What stands there instead, by its name: what the page is to show now. */
export const theirsIn = (e: Kept): Record<string, unknown> => Object.fromEntries(e.clash.changes.map((c) => [c.what, c.theirs]));

let askAboutClash: ((clash: Clash) => Promise<boolean>) | null = null;

/** Who shows the two versions, and answers whether the person's own is to be used. Returns how to stop. */
export function onClash(ask: (clash: Clash) => Promise<boolean>): () => void {
  askAboutClash = ask;
  return () => void (askAboutClash === ask && (askAboutClash = null));
}

/** This page, to tell what was saved here from what was saved from another one. */
export const PAGE = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");

/** How much of each dashboard's history the page shows. Anything newer that somebody else did is not on it yet. */
const seenOf = new Map<string, number>();

export interface Steps {
  rev?: number;
  /** What somebody else did last that this page does not show. */
  others?: { who: string; what: string; undone: boolean };
}

export function sawDashboard(id: string, steps?: Steps | null) {
  if (steps?.rev !== undefined) seenOf.set(id, steps.rev);
}

const dashboardIn = (path: string) => {
  const id = /^\/(?:simple\/)?dashboards\/([^/?]+)/.exec(path)?.[1];
  return id ? decodeURIComponent(id) : null;
};

interface RequestOptions extends RequestInit {
  /** 4xx statuses to throw as a StatusError carrying the body, instead of a plain message. */
  accept?: number[];
  /** Whether this request can be retried on transient failure. Default: true for GET, false for POST/PUT/DELETE. */
  retryable?: boolean;
  /** For a request that takes longer than most, such as sending a file. */
  timeoutMs?: number;
}

/** Endpoints that need a longer timeout (e.g. diff can scan many models). */
const LONG_TIMEOUT_PATHS = ["/diff", "/transform", "/stream/", "/query", "/contracts", "/docs/", "/unit-tests", "/ask", "/changesets"];

export const LONG_TIMEOUT_MS = 300000; // 5 minutes

/**
 * How long to wait for an answer. What changes something is waited for: the
 * server goes on with an import or a sync whether or not anyone listens, and
 * "timed out" would be told of work that then succeeds.
 */
function timeoutFor(method: string | undefined, path: string): number {
  if (!isRetryable(method, undefined) && !path.startsWith("/auth/")) return LONG_TIMEOUT_MS;
  if (LONG_TIMEOUT_PATHS.some((p) => path.startsWith(p) || path === p)) {
    return LONG_TIMEOUT_MS;
  }
  return REQUEST_TIMEOUT_MS;
}

/** How long an answer read ahead of its page may wait for it. */
const READ_AHEAD_MS = 8000;

const ahead = new Map<string, { at: number; got: Promise<unknown> }>();

/**
 * Ask for what a page will ask for, before it is opened. The page's own
 * request for the same path takes the answer over; one that failed is asked
 * again there, so nothing goes wrong here.
 */
export function readAhead(paths: string[]) {
  for (const path of paths) {
    const waiting = ahead.get(path);
    if (waiting && Date.now() - waiting.at < READ_AHEAD_MS) continue;
    const got = fetch(`${BASE}${path}`, { headers: credentials(authToken) }).then((res) => {
      if (!res.ok) throw new Error(`Error (${res.status})`);
      return res.json();
    });
    got.catch(() => {});
    ahead.set(path, { at: Date.now(), got });
  }
}

/** The answer read ahead for ``path``, once. */
function takeAhead(path: string): Promise<unknown> | undefined {
  const waiting = ahead.get(path);
  ahead.delete(path);
  return waiting && Date.now() - waiting.at < READ_AHEAD_MS ? waiting.got : undefined;
}

/** Called around every request that may change something: what was read before it may no longer be so. */
export const onWrite = new Set<() => void>([() => ahead.clear()]);

export async function request<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  if (!options.method || options.method.toUpperCase() === "GET") return asked<T>(path, options);
  const tell = () => onWrite.forEach((f) => f());
  tell();
  return written<T>(path, options).finally(tell);
}

async function written<T>(path: string, options: RequestOptions): Promise<T> {
  const id = dashboardIn(path);
  const headers: Record<string, string> = { ...(options.headers as Record<string, string>), "X-Havn-Page": PAGE };
  for (;;) {
    if (id && seenOf.has(id)) headers["X-Havn-Seen"] = String(seenOf.get(id));
    try {
      const got = await asked<T>(path, { ...options, headers });
      const steps = (got as { steps?: Steps } | null)?.steps;
      // With something of somebody else's in between, the page has not seen it all before it is read again.
      if (id && steps && !steps.others) sawDashboard(id, steps);
      return got;
    } catch (e) {
      if (!(e instanceof Kept)) throw e;
      if (!askAboutClash || !(await askAboutClash(e.clash))) throw e;
      headers["X-Havn-Over"] = e.clash.token;
    }
  }
}

/* Reads asked for while nobody is signed in. A page that asks every few seconds is to ask once when they are back. */
const held = new Map<string, Promise<unknown>>();

function asked<T>(path: string, options: RequestOptions): Promise<T> {
  const own = path.startsWith("/auth/") || path === "/simple/config";
  const reads = !options.method || options.method.toUpperCase() === "GET";
  if (session !== "ended" || own || !reads || options.signal) return whileSignedIn<T>(path, options, own);
  let waiting = held.get(path);
  if (!waiting) {
    waiting = whileSignedIn<T>(path, options, own);
    held.set(path, waiting);
    const done = () => held.delete(path);
    waiting.then(done, done);
  }
  return waiting as Promise<T>;
}

/** Ask, and where the session ends meanwhile, ask again when the same person is back. ``own`` is for what the sign-in itself asks. */
async function whileSignedIn<T>(path: string, options: RequestOptions, own: boolean): Promise<T> {
  for (;;) {
    if (session === "ended" && !own) await signedInAgain(options.signal);
    try {
      return await askedOnce<T>(path, options);
    } catch (e) {
      if (own || session === "none" || (e as Error).message !== SIGNED_OUT) throw e;
    }
  }
}

async function askedOnce<T>(path: string, options: RequestOptions): Promise<T> {
  if (!options.signal && !options.accept && (!options.method || options.method.toUpperCase() === "GET")) {
    const early = takeAhead(path);
    if (early) {
      try {
        return (await early) as T;
      } catch {
        /* asked again below, where a refusal is handled */
      }
    }
  }
  const { retryable, accept, timeoutMs: ownTimeout, ...fetchOptions } = options;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(fetchOptions.headers as Record<string, string> || {}),
  };
  const sentToken = authToken;
  Object.assign(headers, credentials(authToken));

  const canRetry = isRetryable(fetchOptions.method, retryable);
  let lastError: Error | null = null;
  const timeoutMs = ownTimeout ?? timeoutFor(fetchOptions.method, path);

  for (let attempt = 0; attempt <= (canRetry ? MAX_RETRIES : 0); attempt++) {
    // Wait before retry (skip first attempt)
    if (attempt > 0) {
      await new Promise((resolve) => setTimeout(resolve, RETRY_BACKOFF[attempt - 1] || 4000));
    }

    // Set up timeout via AbortController
    const timeoutController = new AbortController();
    const existingSignal = fetchOptions.signal;
    const timeoutId = setTimeout(() => timeoutController.abort(), timeoutMs);
    let detachCallerAbort: (() => void) | null = null;

    try {
      // Combine existing signal (if any) with our timeout signal
      let signal = timeoutController.signal;
      if (existingSignal) {
        const combined = new AbortController();
        const onAbort = () => combined.abort();
        if (existingSignal.aborted) combined.abort();
        existingSignal.addEventListener("abort", onAbort);
        timeoutController.signal.addEventListener("abort", onAbort);
        detachCallerAbort = () => {
          existingSignal.removeEventListener("abort", onAbort);
          timeoutController.signal.removeEventListener("abort", onAbort);
        };
        signal = combined.signal;
      }

      const res = await fetch(`${BASE}${path}`, { ...fetchOptions, headers, signal });
      clearTimeout(timeoutId);

      // 401 — auth required, don't retry
      if (res.status === 401) {
        // A wrong password ends no session.
        if (path === "/auth/login") throw new Error(await parseErrorResponse(res, path));
        refused(sentToken);
        throw new Error(SIGNED_OUT);
      }

      if (res.status === 409) {
        const clash = (await res.clone?.().json().catch(() => null))?.clash;
        if (clash) throw new Kept(clash);
      }

      if (accept?.includes(res.status)) {
        throw new StatusError(res.status, await res.json().catch(() => null));
      }

      // 4xx — client error, don't retry
      if (res.status >= 400 && res.status < 500) {
        const msg = await parseErrorResponse(res, path);
        throw Object.assign(new Error(msg), { status: res.status });
      }

      // 5xx — server error, retry if allowed
      if (res.status >= 500) {
        const told = (res.headers.get("content-type") || "").includes("json");
        const msg = await parseErrorResponse(res, path);
        lastError = Object.assign(new Error(msg), { status: res.status });
        // A server that says what is wrong says the same again in a second.
        if (canRetry && attempt < MAX_RETRIES && !(told && res.status === 500)) continue;
        throw lastError;
      }

      // Success
      return res.json() as Promise<T>;
    } catch (err: unknown) {
      clearTimeout(timeoutId);
      const error = err as Error;

      // The caller cancelled: not a timeout, and a retry would undo the cancel.
      if (existingSignal?.aborted) throw error;

      // Don't retry auth errors or client errors
      if (error.message === SIGNED_OUT || error.message === "Invalid credentials" ||
          (error.message && error.message.startsWith("Validation error")) ||
          (error.message && error.message.startsWith("Not found:")) ||
          (error.message && error.message.startsWith("Rate limited"))) {
        throw error;
      }

      // Timeout
      if (error.name === "AbortError") {
        lastError = new Error(`Request timed out after ${Math.round(timeoutMs / 1000)} seconds`);
        if (canRetry && attempt < MAX_RETRIES) continue;
        throw lastError;
      }

      // Network error (TypeError from fetch) — retry if allowed
      if (error instanceof TypeError) {
        lastError = new Error(`Network error: Unable to reach the server. Check that havn is running.`);
        if (canRetry && attempt < MAX_RETRIES) continue;
        throw lastError;
      }

      // Other errors — don't retry
      throw error;
    } finally {
      // A long-lived caller signal would otherwise collect a listener per request.
      detachCallerAbort?.();
    }
  }

  // Should not reach here, but just in case
  throw lastError || new Error("Request failed");
}

export const signIn = {
  setToken: (token: string | null) => {
    authToken = token;
    ahead.clear();
    if (token) localStorage.setItem("havn_token", token);
    else {
      localStorage.removeItem("havn_token");
      // Links the person made are theirs, and not of whoever signs in next.
      localStorage.removeItem("havn_links");
      localStorage.removeItem("havn_question");
    }
  },
  getToken: () => authToken,
  /** Somebody is signed in: what waited for them goes on. */
  sessionOpened: () => {
    session = "open";
    back?.signedIn();
    back = null;
  },
  sessionClosed: () => {
    session = "none";
  },
  getAuthStatus: () => request<AuthStatus>("/auth/status"),
  login: (username: string, password: string) =>
    request<LoginResult>("/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  setup: (username: string, password: string, display_name?: string, setup_code?: string) =>
    request<LoginResult>("/auth/setup", {
      method: "POST",
      body: JSON.stringify({ username, password, display_name, setup_code }),
    }),
  /** With a link from an administrator. Without a password it only says who the link is for. */
  newPassword: (key: string, password?: string) =>
    request<{ username: string; token?: string }>("/auth/new-password", { method: "POST", body: JSON.stringify({ key, password }) }),
  getMe: () => request<UserInfo>("/auth/me"),
};

/** One `id:`/`event:`/`data:` SSE frame, or null for a comment / keepalive. */
export function parseSSEFrame(frame: string): { id?: string; event: string; data: any } | null {
  let id: string | undefined;
  let event = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith(":")) continue;
    if (line.startsWith("id: ")) id = line.slice(4);
    else if (line.startsWith("event: ")) event = line.slice(7);
    else if (line.startsWith("data: ")) data.push(line.slice(6));
  }
  if (!data.length) return null;
  try {
    return { id, event, data: JSON.parse(data.join("\n")) };
  } catch {
    return null;
  }
}
