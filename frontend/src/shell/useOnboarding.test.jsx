import { beforeEach, describe, it, expect, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

const listModels = vi.fn();
const simpleConfig = vi.fn();
vi.mock("../api", () => ({
  api: {
    getOverview: () => Promise.resolve({ project_name: "demo", is_sample: false }),
    listModels: (...a) => listModels(...a),
  },
}));
vi.mock("../simple/entry", () => ({ simpleConfig: (...a) => simpleConfig(...a) }));

const { useOnboarding } = await import("./useOnboarding");
const start = () => renderHook(() => useOnboarding({ addOutput: vi.fn(), showConfirm: vi.fn(), setActiveTab: vi.fn() }));
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

describe("the welcome tour", () => {
  beforeEach(() => {
    localStorage.clear();
    listModels.mockReset().mockResolvedValue([]);
    simpleConfig.mockReset().mockResolvedValue({ enabled: false });
  });

  it("opens by itself in an empty workspace", async () => {
    const { result } = start();
    await waitFor(() => expect(result.current.onboardingOpen).toBe(true));
  });

  it.each([
    ["the simple view is on", () => simpleConfig.mockResolvedValue({ enabled: true })],
    ["the workspace has models", () => listModels.mockResolvedValue([{ full_name: "gold.orders" }])],
    ["the server does not say", () => listModels.mockRejectedValue(new Error("down"))],
    ["it has been seen", () => localStorage.setItem("havn_onboarding_completed:demo", "true")],
  ])("stays closed when %s, until it is asked for", async (_, given) => {
    given();
    const { result } = start();
    await settle();
    expect(result.current.onboardingOpen).toBe(false);
    act(() => result.current.showGuide());
    expect(result.current.onboardingOpen).toBe(true);
  });
});
