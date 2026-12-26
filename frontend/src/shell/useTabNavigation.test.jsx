import { afterEach, describe, it, expect, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

vi.mock("./pages", () => ({ preloadTab: () => Promise.resolve() }));

const { useTabNavigation } = await import("./useTabNavigation");
const start = () => renderHook(() => useTabNavigation({ setHintTrigger: vi.fn() }));
const at = () => window.location.pathname + window.location.search;

afterEach(() => window.history.replaceState(null, "", "/"));

describe("the tab in the address", () => {
  it("opens the Dashboards tab on a dashboard's path and leaves the path alone", () => {
    window.history.replaceState(null, "", "/data/dashboards/d1?widget=w1");
    const { result } = start();
    expect(result.current.activeTab).toBe("Dashboards");
    expect(at()).toBe("/data/dashboards/d1?widget=w1");
  });

  it("rewrites an old path and keeps the dashboard it names", () => {
    window.history.replaceState(null, "", "/explore/dashboards/d1");
    start();
    expect(at()).toBe("/data/dashboards/d1");
  });

  it("keeps an open dashboard's path when its own tab is chosen again, and leaves it for another tab", () => {
    window.history.replaceState(null, "", "/data/dashboards/d1");
    const { result } = start();
    act(() => result.current.setActiveTab("Dashboards"));
    expect(at()).toBe("/data/dashboards/d1");
    act(() => result.current.setActiveTab("Query"));
    expect(at()).toBe("/data");
    act(() => result.current.setActiveTab("Dashboards"));
    expect(at()).toBe("/data/dashboards");
  });
});
