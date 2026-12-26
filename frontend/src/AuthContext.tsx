import React, { createContext, useContext, useState, useEffect, useCallback } from "react";
import { api, type AuthStatus, type UserInfo } from "./api";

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
}

const AuthContext = createContext<AuthState | null>(null);

type Asked = { status: Promise<AuthStatus>; me: Promise<UserInfo> | null };
let asked: Asked | null = null;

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
    setAuthRequired(false);
    setNeedsSetup(false);
    setCurrentUser({ username: result.username, role: result.role || "admin" });
  }, []);

  const handleLogout = useCallback(() => {
    api.setToken(null);
    setCurrentUser(null);
    setAuthRequired(true);
  }, []);

  const isAuthenticated = authChecked && !authRequired;

  return (
    <AuthContext.Provider
      value={{ authChecked, authRequired, authEnabled, needsSetup, setupCodeRequired, currentUser, handleLogin, handleLogout, isAuthenticated }}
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
