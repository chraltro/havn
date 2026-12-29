import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, act } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    getToken: vi.fn(() => "t"),
    setToken: vi.fn(),
    sessionOpened: vi.fn(),
    sessionClosed: vi.fn(),
    getMe: vi.fn(),
    getAuthStatus: vi.fn(() => Promise.resolve({ auth_enabled: true, needs_setup: false })),
  },
}));

import { api } from "./api";
import { AuthProvider, useAuth } from "./AuthContext";

const locked = { username: "ola", role: "viewer", attributes: { simple_only: "true" } };
const free = { username: "kari", role: "admin", attributes: {} };

function Shell() {
  const { isAuthenticated, authRequired, handleLogin } = useAuth();
  if (authRequired) return <button onClick={() => handleLogin(locked)}>Sign in</button>;
  return isAuthenticated ? <p>engineer view</p> : <p>loading</p>;
}

describe("an account locked to the simple view, on an engineer address", () => {
  const replace = vi.fn();
  const real = window.location;

  beforeEach(() => {
    replace.mockClear();
    localStorage.clear();
    Object.defineProperty(window, "location", { configurable: true, value: { pathname: "/build", replace } });
  });
  afterEach(() => {
    Object.defineProperty(window, "location", { configurable: true, value: real });
  });

  it("is sent to the simple view before the engineer view is drawn", async () => {
    api.getMe.mockResolvedValue(locked);
    render(<AuthProvider><Shell /></AuthProvider>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/simple"));
    expect(screen.queryByText("engineer view")).toBeNull();
    expect(localStorage.getItem("havn_view")).toBe("simple");
  });

  it("is sent there after signing in on that address too", async () => {
    api.getToken.mockReturnValueOnce(null);
    api.getMe.mockResolvedValue(locked);
    render(<AuthProvider><Shell /></AuthProvider>);
    const button = await screen.findByText("Sign in");
    await act(async () => button.click());
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/simple"));
  });

  it("stays where it is inside the simple view", async () => {
    window.location.pathname = "/simple/d/x";
    api.getMe.mockResolvedValue(locked);
    render(<AuthProvider><Shell /></AuthProvider>);
    await screen.findByText("engineer view");
    expect(replace).not.toHaveBeenCalled();
  });

  it("leaves everyone else in the engineer view", async () => {
    api.getMe.mockResolvedValue(free);
    render(<AuthProvider><Shell /></AuthProvider>);
    await screen.findByText("engineer view");
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("somebody else signing in on the same tab", () => {
  const reload = vi.fn();
  const real = window.location;
  const LEFT = ["havn_query_draft", "havn_query_sheets", "havn_query_params", "havn_query_history"];

  beforeEach(() => {
    reload.mockClear();
    localStorage.clear();
    sessionStorage.clear();
    Object.defineProperty(window, "location", {
      configurable: true, value: { pathname: "/", replace: vi.fn(), reload },
    });
    api.getMe.mockResolvedValue(free);
  });
  afterEach(() => {
    Object.defineProperty(window, "location", { configurable: true, value: real });
  });

  function Tab({ next }) {
    const { authRequired, isAuthenticated, handleLogin } = useAuth();
    if (authRequired) return <button onClick={() => handleLogin({ username: next, role: "viewer" })}>Sign in</button>;
    return isAuthenticated ? <p>engineer view</p> : null;
  }

  async function kariLeavesAnd(next) {
    render(<AuthProvider><Tab next={next} /></AuthProvider>);
    await screen.findByText("engineer view");
    LEFT.forEach((key) => localStorage.setItem(key, "select * from hr.pay"));
    sessionStorage.setItem("havn_agent_messages", "{}");
    act(() => { window.dispatchEvent(new Event("havn_auth_required")); });
    const button = await screen.findByText("Sign in");
    await act(async () => button.click());
  }

  it("gets a page loaded anew, without the queries and results of the one before", async () => {
    await kariLeavesAnd("ola");
    expect(reload).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("engineer view")).toBeNull();
    expect(LEFT.map((key) => localStorage.getItem(key))).toEqual(LEFT.map(() => null));
    expect(sessionStorage.length).toBe(0);
  });

  it("does not cost the same person their work", async () => {
    await kariLeavesAnd("kari");
    await screen.findByText("engineer view");
    expect(reload).not.toHaveBeenCalled();
    expect(localStorage.getItem("havn_query_draft")).toBe("select * from hr.pay");
  });
});

describe("signing out", () => {
  function Out() {
    const { authRequired, isAuthenticated, handleLogout } = useAuth();
    if (authRequired) return <p>sign in</p>;
    return isAuthenticated ? <button onClick={handleLogout}>Sign out</button> : null;
  }

  it("leaves nothing of the last person's work in the tab", async () => {
    api.getMe.mockResolvedValue(free);
    sessionStorage.setItem("havn_run_summary", "{}");
    sessionStorage.setItem("havn_agent_messages", "{}");
    sessionStorage.setItem("havn_open_file", "transform/gold/pay.sql");
    render(<AuthProvider><Out /></AuthProvider>);
    const button = await screen.findByText("Sign out");
    await act(async () => button.click());
    await screen.findByText("sign in");
    expect(sessionStorage.length).toBe(0);
  });

  it("leaves the next one at Home, and not on the page of the last one", async () => {
    api.getMe.mockResolvedValue(free);
    window.history.replaceState(null, "", "/settings/masking");
    render(<AuthProvider><Out /></AuthProvider>);
    const button = await screen.findByText("Sign out");
    await act(async () => button.click());
    expect(window.location.pathname).toBe("/");
  });
});

describe("a server that does not answer", () => {
  function Page() {
    const { authChecked, unreachable, currentUser, retry } = useAuth();
    if (!authChecked) return unreachable ? <button onClick={retry}>Try now</button> : <p>loading</p>;
    return <p>{currentUser.username}</p>;
  }

  it("makes nobody an administrator, and lets them in when it is back", async () => {
    api.getAuthStatus.mockRejectedValueOnce(new Error("Network error"));
    api.getMe.mockResolvedValue(free);
    render(<AuthProvider><Page /></AuthProvider>);
    const button = await screen.findByText("Try now");
    await act(async () => button.click());
    expect(await screen.findByText("kari")).toBeInTheDocument();
  });
});
