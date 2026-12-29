import { afterEach, describe, expect, it, vi } from "vitest";

const at = async (path) => {
  window.history.replaceState(null, "", path);
  vi.resetModules();
  return import("./viewAs");
};

afterEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("a tab that looks as somebody else", () => {
  it("takes whom from the address, and keeps it when the page is loaded again", async () => {
    expect((await at("/simple/d/1?period=2026&as=user%3Akari")).viewAs()).toBe("user:kari");
    expect(window.location.search).toBe("?period=2026");
    expect((await at("/simple/d/1")).viewAs()).toBe("user:kari");
  });

  it("is oneself in the engineer view, whatever the address says", async () => {
    expect((await at("/engineer?as=user%3Akari")).viewAs()).toBeNull();
    const tab = await at("/simple?as=role%3Aviewer");
    expect(tab.viewAs()).toBe("role:viewer");
    window.history.replaceState(null, "", "/engineer");
    expect(tab.viewAs()).toBeNull();
  });

  it("says so in every request", async () => {
    await at("/simple?as=user%3Ak%C3%A5re");
    const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response("{}", { headers: { "content-type": "application/json" } }));
    const { api, signedFetch, readAhead } = await import("./api");
    api.setToken("t");
    await api.getMe();
    await signedFetch("/x");
    readAhead(["/y"]);
    expect(fetch.mock.calls.map(([, init]) => init.headers["X-Havn-View-As"])).toEqual(Array(3).fill("user%3Ak%C3%A5re"));
    fetch.mockRestore();
    api.setToken(null);
  });
});
