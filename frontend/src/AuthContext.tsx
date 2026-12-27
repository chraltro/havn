import React, { createContext, useContext, useState, useEffect, useCallback } from "react";
import { api, type AuthStatus, type UserInfo } from "./api";
import { isSimplePath, lockedToSimple, rememberView } from "./simple/entry";

interface AuthState {
  authChecked: boolean;
  authRequired: boolean;
  /** The server has authentication on (authRequired only says a login is due now). */
  authEnabled: boolean;
  needsSetup: boolean;
  setupCodeRequired: boolean;
  currentUser: UserInfo | null;
  handleLogin: (result: { username: string; role?: string }) => void;
  handleLogout: () => void;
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

const LAST_PERSON = "havn_last_person";
const OF_ONE_PERSON = ["havn_query_draft", "havn_query_params", "havn_query_history"];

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

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [authChecked, setAuthChecked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [authEnabled, setAuthEnabled] = useState(false);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [setupCodeRequired, setSetupCodeRequired] = useState(false);
  const [currentUser, setCurrentUser] = useState<UserInfo | null>(null);

  const checkAuth = useCallback(async () => {
    const { status: asking, me: who } = asked ?? ask();
    asked = null;
    try {
      const status = await asking;
      setAuthEnabled(!!status.auth_enabled);
      if (!status.auth_enabled) {
        setAuthChecked(true);
        setCurrentUser({ username: "local", role: "admin", display_name: "Local User" });
        return;
      }
      if (status.needs_setup) {
        setNeedsSetup(true);
        setSetupCodeRequired(!!status.setup_code_required);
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
      // Server not requiring auth
      setAuthChecked(true);
      setCurrentUser({ username: "local", role: "admin", display_name: "Local User" });
    }
  }, []);

  useEffect(() => {
    checkAuth();
    const handler = () => setAuthRequired(true);
    window.addEventListener("havn_auth_required", handler);
    return () => window.removeEventListener("havn_auth_required", handler);
  }, [checkAuth]);

  const handleLogin = useCallback((result: { username: string; role?: string }) => {
    const other = tookOver(result.username);
    remember(result.username);
    if (other) {
      window.location.reload();
      return;
    }
    setAuthRequired(false);
    setNeedsSetup(false);
    setCurrentUser({ username: result.username, role: result.role || "admin" });
  }, []);

  // Signing in does not say whether the account is locked to the simple view, so it is asked once.
  const signedInAs = currentUser?.username;
  const lockKnown = !!currentUser?.attributes;
  useEffect(() => {
    if (authEnabled && signedInAs) remember(signedInAs);
  }, [authEnabled, signedInAs]);
  useEffect(() => {
    if (!authEnabled || !signedInAs || lockKnown || isSimplePath(window.location.pathname)) return undefined;
    let stopped = false;
    api.getMe().then(
      (me) => {
        if (!stopped) leavesForSimple(me);
      },
      () => {},
    );
    return () => {
      stopped = true;
    };
  }, [authEnabled, signedInAs, lockKnown]);

  const handleLogout = useCallback(() => {
    api.setToken(null);
    // The tab remembers run output, the assistant's conversation and the open file, for a reload.
    // They belong to the person who leaves, and the next one may read less.
    try {
      sessionStorage.clear();
    } catch {
      /* storage unavailable */
    }
    setCurrentUser(null);
    setAuthRequired(true);
  }, []);

  const isAuthenticated = authChecked && !authRequired;
  const role = currentUser?.role;
  const can = useCallback(
    (permission: Permission) => !role || (ROLE_PERMISSIONS[role] ?? []).includes(permission),
    [role],
  );

  return (
    <AuthContext.Provider
      value={{ authChecked, authRequired, authEnabled, needsSetup, setupCodeRequired, currentUser, handleLogin, handleLogout, isAuthenticated, can }}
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

/** ``can`` of whoever is signed in. Where nobody signs in (no provider around it), everything goes. */
export function useCan(): AuthState["can"] {
  return useContext(AuthContext)?.can ?? everything;
}
