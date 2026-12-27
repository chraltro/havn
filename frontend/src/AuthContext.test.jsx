import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, act } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    getToken: vi.fn(() => "t"),
    setToken: vi.fn(),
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
  if (authRequired) return <button onClick={() => handleLogin({ username: "ola", role: "viewer" })}>Sign in</button>;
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
