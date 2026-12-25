import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { isSimplePath, opensSimple, VIEW_KEY, type SimpleConfig } from "../entry";
import { matchRoute, navigate, useRoute } from "../route";

afterEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("matchRoute", () => {
  it.each([
    ["/simple", "", { page: "home" }],
    ["/simple/", "", { page: "home" }],
    ["/simple/new/ws_1", "", { page: "wizard", id: "ws_1" }],
    ["/simple/a/revenue-per-month", "", { page: "answer", slug: "revenue-per-month" }],
    ["/simple/a/p%C3%A5", "", { page: "answer", slug: "på" }],
    ["/simple/sources", "", { page: "sources", source: null }],
    ["/simple/sources", "?columns=demo_accounting", { page: "sources", source: "demo_accounting" }],
    ["/simple/d", "", { page: "dashboards" }],
    ["/simple/d/7f", "", { page: "dashboard", id: "7f" }],
    ["/simple/a", "", { page: "missing" }],
    ["/simple/a/x/y", "", { page: "missing" }],
    ["/simple/a/%", "", { page: "missing" }],
    ["/simple/nothing", "", { page: "missing" }],
  ])("%s%s", (path, search, route) => {
    expect(matchRoute(path, search)).toEqual(route);
  });

  it("knows its own paths from the engineer view's", () => {
    expect(["/simple", "/simple/a/x"].every(isSimplePath)).toBe(true);
    expect(["/", "/simplex", "/p/simple"].some(isSimplePath)).toBe(false);
  });

  it("follows navigate and the browser's back button", () => {
    window.history.replaceState(null, "", "/simple");
    const { result } = renderHook(useRoute);
    act(() => navigate("/simple/a/x"));
    expect(result.current).toEqual({ page: "answer", slug: "x" });
    act(() => {
      window.history.replaceState(null, "", "/simple/sources");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(result.current).toEqual({ page: "sources", source: null });
  });
});

describe("opensSimple", () => {
  const says = (over: Partial<SimpleConfig>) => async () =>
    ({ enabled: true, default_view: "engineer", locale: "nb", ...over }) as SimpleConfig;

  it("moves / when the project's default is the simple view", async () => {
    expect(await opensSimple("/", says({ default_view: "simple" }))).toBe(true);
    expect(await opensSimple("/", says({}))).toBe(false);
    expect(await opensSimple("/", says({ default_view: "simple", enabled: false }))).toBe(false);
  });

  it("lets the person's own choice win, unless the simple view is off", async () => {
    const load = vi.fn(says({ default_view: "simple" }));
    localStorage.setItem(VIEW_KEY, "engineer");
    expect(await opensSimple("/", load)).toBe(false);
    expect(load).not.toHaveBeenCalled();
    localStorage.setItem(VIEW_KEY, "simple");
    expect(await opensSimple("/", says({}))).toBe(true);
    expect(await opensSimple("/", says({ enabled: false }))).toBe(false);
    expect(await opensSimple("/", () => Promise.reject(new Error("down")))).toBe(true);
  });

  it("leaves every other path alone", async () => {
    localStorage.setItem(VIEW_KEY, "simple");
    for (const path of ["/models", "/p/key", "/index.html"]) expect(await opensSimple(path)).toBe(false);
  });

  it("opens the engineer view when the server does not answer", async () => {
    expect(await opensSimple("/", () => Promise.reject(new Error("down")))).toBe(false);
    vi.useFakeTimers();
    const slow = opensSimple("/", () => new Promise(() => {}));
    await vi.advanceTimersByTimeAsync(1500);
    expect(await slow).toBe(false);
    vi.useRealTimers();
  });
});
