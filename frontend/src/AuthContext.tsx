import React, { createContext, useContext, useState, useEffect, useLayoutEffect, useCallback, useRef } from "react";
import { api, type AuthStatus, type UserInfo } from "./api";
import { viewAs } from "./viewAs";
import { isSimplePath, lockedToSimple, rememberView } from "./simple/entry";

interface AuthState {
  authChecked: boolean;
  /** A login is due. With a ``currentUser`` too, their session ended while they were at work. */
  authRequired: boolean;
  /** The server has authentication on (authRequired only says a login is due now). */
  authEnabled: boolean;
  needsSetup: boolean;
  setupCodeRequired: boolean;
  /** Whoever makes the first account also names the workspace. */
  namesWorkspace: boolean;
  currentUser: UserInfo | null;
  /** The server did not say whether anyone must sign in. It is asked again until it does. */
  unreachable: boolean;
  retry: () => void;
  handleLogin: (user: UserInfo) => void;
  handleLogout: () => void;
  /** The person has just signed out by themselves. */
  left: boolean;
  isAuthenticated: boolean;
  /** Whether the role signed in may do this. The server decides; this keeps buttons it would refuse off the page. */
  can: (permission: Permission) => boolean;
}

export type Permission = "read" | "write" | "execute" | "manage_users" | "manage_secrets";

const ROLE_PERMISSIONS: Record<string, Permission[]> = {
  admin: ["read", "write", "execute", "manage_users", "manage_secrets"],
  editor: ["read", "write", "execute"],
  viewer: ["read"],
};

const AuthContext = createContext<AuthState | null>(null);

type Asked = { status: Promise<AuthStatus>; me: Promise<UserInfo> | null };
let asked: Asked | null = null;

/**
 * Send an account that is locked to the simple view there, from any other address.
 * The server refuses it everything else, so the engineer view would be an empty screen.
 */
function leavesForSimple(user: UserInfo): boolean {
  if (!lockedToSimple(user) || isSimplePath(window.location.pathname)) return false;
  rememberView("simple");
  window.location.replace("/simple");
  return true;
}

function ask(): Asked {
  const me = api.getToken() ? api.getMe() : null;
  // Read below, after the status has said whether anyone needs to sign in.
  me?.catch(() => {});
  return { status: api.getAuthStatus(), me };
}

/** Ask who is signed in before the page's code has loaded. The provider takes the answers over. */
export function askEarly() {
  asked ??= ask();
  asked.status.catch(() => {});
}

const RETRY_MS = 5000;

const LAST_PERSON = "havn_last_person";
const OF_ONE_PERSON = ["havn_query_draft", "havn_query_sheets", "havn_query_params", "havn_query_history"];

function remember(username: string) {
  try {
    localStorage.setItem(LAST_PERSON, username);
  } catch {
    /* storage unavailable */
  }
}

/**
 * Whether somebody else was signed in here before ``username``, and if so, forget what they left in storage.
 * Query results, answers and drafts are also kept in memory, and only loading the page again clears those.
 */
function tookOver(username: string): boolean {
  try {
    const last = localStorage.getItem(LAST_PERSON);
    if (!last || last === username) return false;
    sessionStorage.clear();
    OF_ONE_PERSON.forEach((key) => localStorage.removeItem(key));
    return true;
  } catch {
    return false;
  }
}

/** Home, for the one who signs in next: the page that is open is where the last one stood. A link opened signed out is kept. */
function toHome() {
  if (!isSimplePath(window.location.pathname)) window.history.replaceState(null, "", "/");
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [authChecked, setAuthChecked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [setupCodeRequired, setSetupCodeRequired] = useState(false);
  const [namesWorkspace, setNamesWorkspace] = useState(false);
  const [currentUser, setCurrentUser] = useState<UserInfo | null>(null);
  const [unreachable, setUnreachable] = useState(false);

  const checkAuth = useCallback(async () => {
    const { status: asking, me: who } = asked ?? ask();
    asked = null;
    try {
      const status = await asking;
      setUnreachable(false);
      setAuthEnabled(!!status.auth_enabled);
      if (!status.auth_enabled) {
        setAuthChecked(true);
        setCurrentUser({ username: "local", role: "admin", display_name: "Local User" });
        return;
      }
      if (status.needs_setup) {
        setNeedsSetup(true);
        setSetupCodeRequired(!!status.setup_code_required);
        setNamesWorkspace(!!status.names_workspace);
        setAuthRequired(true);
        setAuthChecked(true);
        return;
      }
      // Try existing token
      if (who) {
        try {
          const me = await who;
          // Nothing is drawn first: the page stays as it is until the simple view has loaded.
          if (leavesForSimple(me)) return;
          setCurrentUser(me);
          setAuthChecked(true);
          return;
        } catch {
          api.setToken(null);
        }
      }
      setAuthRequired(true);
      setAuthChecked(true);
    } catch {
      setUnreachable(true);
    }
  }, []);

  useEffect(() => {
    if (!unreachable) return undefined;
    const timer = setInterval(checkAuth, RETRY_MS);
    return () => clearInterval(timer);
  }, [unreachable, checkAuth]);

  useEffect(() => {
    checkAuth();
    const handler = () => setAuthRequired(true);
    window.addEventListener("havn_auth_required", handler);
    return () => window.removeEventListener("havn_auth_required", handler);
  }, [checkAuth]);

  // Somebody has been signed in since the page was loaded.
  const stoodHere = useRef(false);
  const handleLogin = useCallback((user: UserInfo) => {
    const other = tookOver(user.username);
    remember(user.username);
    if (other) {
      if (stoodHere.current) toHome();
      window.location.reload();
      return;
    }
    if (leavesForSimple(user)) return;
    setAuthRequired(false);
    setNeedsSetup(false);
    setCurrentUser(user);
  }, []);

  const signedInAs = currentUser?.username;
  if (signedInAs) stoodHere.current = true;
  // Before the pages below ask for anything: what they ask for waits when this session ends.
  useLayoutEffect(() => {
    if (authEnabled && signedInAs && !authRequired) api.sessionOpened();
  }, [authEnabled, signedInAs, authRequired]);
  useEffect(() => {
    if (authEnabled && signedInAs && !viewAs()) remember(signedInAs);
  }, [authEnabled, signedInAs]);
  const [left, setLeft] = useState(false);
  const handleLogout = useCallback(() => {
    api.sessionClosed();
    api.setToken(null);
    // The tab remembers run output, the assistant's conversation and the open file, for a reload.
    // They belong to the person who leaves, and the next one may read less.
    try {
      sessionStorage.clear();
    } catch {
      /* storage unavailable */
    }
    toHome();
    setCurrentUser(null);
    setAuthRequired(true);
    setLeft(true);
  }, []);

  const isAuthenticated = authChecked && !authRequired;
  const role = currentUser?.role;
  const can = useCallback(
    (permission: Permission) => !role || (ROLE_PERMISSIONS[role] ?? []).includes(permission),
    [role],
  );

  return (
    <AuthContext.Provider
      value={{ authChecked, authRequired, authEnabled, needsSetup, setupCodeRequired, namesWorkspace, currentUser, unreachable, retry: checkAuth, handleLogin, handleLogout, left, isAuthenticated, can }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

const everything = () => true;

/** Who is signed in, or null where nobody signs in (no provider around it). */
export function useMe(): AuthState["currentUser"] {
  return useContext(AuthContext)?.currentUser ?? null;
}

/** Whether people sign in here. */
export function useSignInOn(): boolean {
  return useContext(AuthContext)?.authEnabled ?? false;
}

/** ``can`` of whoever is signed in. Where nobody signs in (no provider around it), everything goes. */
export function useCan(): AuthState["can"] {
  return useContext(AuthContext)?.can ?? everything;
}

/** Whether the person here can see pages as somebody else: an administrator, where people sign in. */
export function useMayViewAs(): boolean {
  const signIn = useSignInOn();
  return useMe()?.role === "admin" && signIn;
}
