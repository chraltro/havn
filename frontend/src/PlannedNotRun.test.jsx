import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen } from "@testing-library/react";

const getPlannedNotRun = vi.fn();
vi.mock("./api", () => ({ api: { getPlannedNotRun: (...args) => getPlannedNotRun(...args) } }));

const { default: PlannedNotRun, gathered } = await import("./PlannedNotRun");

const fire = (over) => ({
  id: "f", kind: "job", name: "nightly", scheduled_for: new Date().toISOString(),
  status: "skipped_overlap", error: "The previous run was still running", ...over,
});

describe("PlannedNotRun", () => {
  it("says what waits, first, and for what, and counts the same skip once", async () => {
    getPlannedNotRun.mockResolvedValue({ history: [
      fire({ id: "1" }), fire({ id: "2" }),
      fire({ id: "3", name: "hourly", status: "queued", error: "Waits for transform 'gold.sales'" }),
    ] });
    render(<PlannedNotRun />);
    const box = await screen.findByRole("region", { name: "Planned, not run" });
    expect(box.textContent).toContain("Waits for transform 'gold.sales'");
    expect(box.textContent).toContain("2 times, last planned");
    expect(box.textContent.indexOf("hourly")).toBeLessThan(box.textContent.indexOf("nightly"));
  });

  it("is not there when every planned run ran", async () => {
    getPlannedNotRun.mockResolvedValue({ history: [] });
    const { container } = render(<PlannedNotRun />);
    await vi.waitFor(() => expect(getPlannedNotRun).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("forgets what is older than two days", () => {
    expect(gathered([fire({ scheduled_for: "2020-01-01T00:00:00Z" })])).toEqual([]);
  });
});
